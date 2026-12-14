"""Authenticated, read-only text evidence. No semantic/source-role approval.

Offsets refer to Python Unicode characters in the extraction text, never PDF
pages or original-byte offsets. Receipts must be reverified before later use.
"""
import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from sqlalchemy import select

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.description_facts import _Strict, _safe
from app.domain.drafts.text_extract import validate_structured_rows
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.order_document import OrderDocument
from app.models.document_ingest import DocumentIngest
from app.services.document_pipeline import verified_bytes

METHODS = frozenset({'pdf_text', 'pdf_text_and_local_ocr', 'tesseract_local',
                     'docx_xml', 'xlsx_cells', 'xls_cells', 'antiword_local', 'utf8_text'})


def artifact_digest(value):
    nodes = characters = 0
    def bounded(item, depth=0):
        nonlocal nodes, characters
        nodes += 1
        if depth > 32 or nodes > 50_000:
            raise ValueError('description_artifact_structure_limit')
        if type(item) is str:
            characters += len(item)
            if characters > 2_000_000:
                raise ValueError('description_artifact_size_limit')
        elif type(item) is dict:
            for key, child in item.items():
                if type(key) is not str:
                    raise ValueError('description_artifact_key_invalid')
                bounded(key, depth + 1)
                bounded(child, depth + 1)
        elif type(item) is list:
            for child in item:
                bounded(child, depth + 1)
        elif item is not None and type(item) not in {bool, int, float}:
            raise ValueError('description_artifact_value_invalid')
    bounded(value)
    digest = hashlib.sha256()
    size = 0
    encoder = json.JSONEncoder(sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    for chunk in encoder.iterencode(value):
        raw = chunk.encode('utf-8')
        size += len(raw)
        if size > 2_000_000:
            raise ValueError('description_artifact_size_limit')
        digest.update(raw)
    return digest.hexdigest()


class _EvidenceIn(_Strict):
    document_id: int = Field(strict=True, ge=1)
    expected_original_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    expected_extraction_sha256: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    quote: str = Field(strict=True, min_length=1, max_length=2048)
    literal: str = Field(strict=True, min_length=1, max_length=512)
    _text = field_validator('quote', 'literal')(_safe)


class TextEvidenceIn(_EvidenceIn):
    start: int = Field(strict=True, ge=0, le=100_000)
    end: int = Field(strict=True, ge=1, le=100_000)

    @model_validator(mode='after')
    def exact_span(self):
        if self.end - self.start != len(self.quote) or self.literal not in self.quote:
            raise ValueError('description_text_span_invalid')
        return self


class SpreadsheetCellSource(_Strict):
    kind: Literal['xlsx']
    sheet: str = Field(strict=True, min_length=1, max_length=255)
    row: int = Field(strict=True, ge=1, le=1_048_576)
    _text = field_validator('sheet')(_safe)


class WordCellSource(_Strict):
    kind: Literal['docx']
    part: str = Field(strict=True, max_length=256,
                      pattern=r'^word/(document|header[0-9]+|footer[0-9]+)\.xml$')
    table: int = Field(strict=True, ge=1, le=20_000)
    row: int = Field(strict=True, ge=1, le=20_000)


class CellEvidenceIn(_EvidenceIn):
    source: Annotated[SpreadsheetCellSource | WordCellSource, Field(discriminator='kind')]
    column: int = Field(strict=True, ge=1, le=40)

    @model_validator(mode='after')
    def literal_in_quote(self):
        if self.literal not in self.quote:
            raise ValueError('description_cell_literal_invalid')
        return self


def _text_location(request, artifact, doc):
    if request.end > len(artifact['text']) or artifact['text'][request.start:request.end] != request.quote:
        raise ValueError('quote_location_mismatch')
    return {'kind': 'extraction_text', 'start': request.start, 'end': request.end}


def _cell_location(request, artifact, doc):
    kind = request.source.kind
    method = {'xlsx': 'xlsx_cells', 'docx': 'docx_xml'}[kind]
    if artifact['method'] != method or Path(doc.filename or '').suffix.lower() != '.' + kind:
        raise ValueError('cell_format_mismatch')
    if kind == 'docx' and (type(artifact.get('structured_rows_field_detection_version')) is not int
                          or artifact['structured_rows_field_detection_version'] != 2):
        raise ValueError('word_field_detection_required')
    rows, limited = validate_structured_rows(artifact.get('structured_rows'),
                                             artifact.get('structured_rows_limited'))
    # No partial table, legacy cached value or uncertain merged Word structure.
    if limited or any(row['source']['kind'] != kind for row in rows):
        raise ValueError('cell_structure_unavailable')
    source = request.source.model_dump(mode='json')
    matches = [row for row in rows if row['source'] == source]
    if len(matches) != 1 or matches[0]['structure_uncertain']:
        raise ValueError('cell_location_ambiguous')
    cells = matches[0]['cells']
    if request.column > len(cells):
        raise ValueError('cell_not_found')
    cell = cells[request.column - 1]
    if cell['kind'] != 'literal' or cell['text'] != request.quote:
        raise ValueError('cell_literal_mismatch')
    location = {'kind': 'cell', 'source': source, 'column': request.column}
    if kind == 'xlsx':
        location['coordinate'] = cell['coordinate']
    return location


def verify_text_evidence_in_session(db, *, draft_id, actor_user_id, payload):
    return _verify_evidence(db, draft_id=draft_id, actor_user_id=actor_user_id,
                            payload=payload, model=TextEvidenceIn, locate=_text_location)


def verify_cell_evidence_in_session(db, *, draft_id, actor_user_id, payload):
    return _verify_evidence(db, draft_id=draft_id, actor_user_id=actor_user_id,
                            payload=payload, model=CellEvidenceIn, locate=_cell_location)


@dataclass(frozen=True)
class _VerifiedDocumentObservation:
    """Detached contents of a wrapper-authorized document, not an authorization token."""
    draft_id: int
    client_id: int
    document_id: int
    ingest_id: int
    original_sha256: str
    extraction_sha256: str
    method: str
    filename: str | None
    artifact: dict


def _observe_verified_document(*, draft, doc, client_id, job):
    """Read the whole original once and detach a size-checked extraction."""
    verified_bytes(job)
    artifact = job.extraction
    if (not isinstance(artifact, dict) or artifact.get('method') not in METHODS
            or not isinstance(artifact.get('text'), str) or len(artifact['text']) > 100_000):
        raise ValueError('artifact_unavailable')
    digest = artifact_digest(artifact)  # Bound untrusted JSON before copying it.
    detached = deepcopy(artifact)
    return _VerifiedDocumentObservation(
        draft_id=draft.id, client_id=client_id, document_id=doc.id,
        ingest_id=job.id, original_sha256=doc.sha256,
        extraction_sha256=digest, method=artifact['method'],
        filename=doc.filename, artifact=detached)


def _select_verified_evidence(observation, request, locate):
    """Project one exact selector from a detached verified observation."""
    if (observation.document_id != request.document_id
            or observation.original_sha256 != request.expected_original_sha256
            or observation.extraction_sha256 != request.expected_extraction_sha256):
        raise ValueError('artifact_changed')
    artifact = deepcopy(observation.artifact)
    location = locate(request, artifact, SimpleNamespace(filename=observation.filename))
    warnings = artifact.get('warnings', [])
    if not isinstance(warnings, list) or any(type(w) is not str for w in warnings):
        raise ValueError('artifact_warnings_invalid')
    return location, bool(warnings)


def _evidence_receipt(observation, request, location, has_warnings, context_sha256):
    """Format the unchanged version-one receipt from checked plain values."""
    receipt = {'contract_version': 1, 'draft_id': observation.draft_id,
        'client_id': observation.client_id,
        'document_id': observation.document_id, 'ingest_id': observation.ingest_id,
        'original_sha256': observation.original_sha256,
        'extraction_sha256': observation.extraction_sha256, 'method': observation.method,
        'location': location,
        'quote': request.quote, 'literal': request.literal,
        'document_context_sha256': context_sha256,
        'has_extraction_warnings': has_warnings, 'content_verified': True,
        'source_role_verified': False, 'same_item_verified': False,
        'semantic_fact_verified': False, 'source_evidence_verified': False,
        'approved': False, 'changed': False, 'eligible_for_mapping': False,
        'business_rules_checked': False, 'ready_for_submission': False,
        'handoff_available': False}
    receipt['receipt_sha256'] = artifact_digest(receipt)
    return receipt


def _resolve_verified_document_job(db, *, draft, doc, client_id, expected_original_sha256):
    """Resolve the job before any file read, using wrapper-authorized case rows.

    This private boundary does not authorize caller-supplied ORM objects. Its
    caller first resolves actual document membership under case authorization.
    """
    if doc.inbound_message_attachment_id is not None:
        attachment = db.get(InboundMessageAttachment, doc.inbound_message_attachment_id)
        if (attachment is None or draft.inbound_message_id is None
                or attachment.inbound_message_id != draft.inbound_message_id
                or attachment.sha256 != doc.sha256):
            raise ValueError('attachment_case_mismatch')
    if doc.order_document_id is not None:
        original = db.get(OrderDocument, doc.order_document_id)
        if (original is None or draft.order_id is None or original.order_id != draft.order_id
                or original.client_id != client_id or original.sha256 != doc.sha256):
            raise ValueError('original_case_mismatch')
    if doc.status in {'pending', 'blocked'} or doc.sha256 != expected_original_sha256:
        raise ValueError('original_unavailable')
    path = (packages.get_imap_storage_dir() / (doc.storage_key or '')).resolve()
    job = db.scalar(select(DocumentIngest).where(DocumentIngest.storage_path == str(path)))
    # Authorize the ingest BEFORE opening its original; a valid actor alone
    # does not authorize a corrupted cross-case document pointer.
    if (job is None or job.client_id != client_id or job.work_status != 'COMPLETE'
            or job.scan_status != 'CLEAN' or job.sha256 != doc.sha256
            or job.size_bytes != doc.size_bytes
            or not (job.draft_document_id == doc.id or doc.inbound_message_attachment_id
                    and job.inbound_attachment_id == doc.inbound_message_attachment_id)):
        raise ValueError('job_unavailable')
    return job


def _verify_evidence(db, *, draft_id, actor_user_id, payload, model, locate):
    """Authorize first, read verified original and whole artifact; never commit."""
    # This read-only boundary must not flush caller edits or trust an earlier
    # identity-map snapshot of permissions/extraction. Do not discard edits.
    if db.new or db.dirty or db.deleted:
        raise packages.DeclarationAttachmentConflictError('description_requires_clean_session')
    db.expire_all()
    draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
    request = model.model_validate(payload)
    doc = next((item for item in docs if item.id == request.document_id), None)
    if doc is None:
        raise packages.DeclarationAttachmentConflictError('description_document_unavailable')
    try:
        job = _resolve_verified_document_job(
            db, draft=draft, doc=doc, client_id=client_id,
            expected_original_sha256=request.expected_original_sha256)
        observation = _observe_verified_document(draft=draft, doc=doc, client_id=client_id, job=job)
        location, has_warnings = _select_verified_evidence(observation, request, locate)
        # Keep the authenticated context snapshot after selector/warning checks.
        context_sha256 = artifact_digest(packages._snapshot(draft, [doc]))
        return _evidence_receipt(observation, request, location, has_warnings, context_sha256)
    except (ValueError, TypeError, OverflowError, OSError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError('description_source_changed_or_unavailable') from exc
