"""Bounded catalog of currently verified extracted document text.

This endpoint exposes no original path, source-role judgment, historical
continuity, mapping approval, or readiness claim. Every result needs later
reverification against its exact extraction and document context.
"""
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.models.document_ingest import DocumentIngest
from . import description_sources as sources
from .description_facts import _safe


_TOTAL_TEXT_LIMIT = 200_000
_UNAVAILABLE = 'document_text_unavailable'


def _ids(*values):
    if any(type(value) is not int or not 1 <= value <= 2**63 - 1 for value in values):
        raise packages.DeclarationAttachmentValidationError(['description_identifier_invalid'])


def _filename(doc):
    name = doc.filename
    if type(name) is str and 1 <= len(name) <= 255:
        try:
            _safe(name)
            return name
        except (ValueError, UnicodeError):
            pass
    return f'Document {doc.id}'


def _unavailable(doc):
    return {'document_id': doc.id, 'filename': _filename(doc),
            'available': False, 'unavailable_reason': _UNAVAILABLE,
            'original_sha256': None, 'extraction_sha256': None,
            'method': None, 'text': None, 'has_extraction_warnings': None,
            'content_verified': False}


def _safe_excerpt(value):
    """One exact printable character suffices to invoke the full verifier."""
    for index, character in enumerate(value):
        if character.strip() and ord(character) >= 32 and not 0x7f <= ord(character) <= 0x9f:
            try:
                character.encode('utf-8', errors='strict')
            except UnicodeError:
                continue
            return index, character
    return None


def _verified_row(db, draft_id, actor_id, client_id, doc, remaining):
    if (doc.status in {'pending', 'blocked'} or type(doc.sha256) is not str
            or type(doc.size_bytes) is not int or doc.size_bytes < 0):
        return _unavailable(doc)
    try:
        path = (packages.get_imap_storage_dir() / (doc.storage_key or '')).resolve()
        job = db.scalar(select(DocumentIngest).where(DocumentIngest.storage_path == str(path)))
        # Establish the case/client/job link before the verifier opens the
        # original. It independently repeats this check under authorization.
        if (job is None or job.client_id != client_id or job.work_status != 'COMPLETE'
                or job.scan_status != 'CLEAN' or job.sha256 != doc.sha256
                or job.size_bytes != doc.size_bytes
                or not (job.draft_document_id == doc.id
                        or doc.inbound_message_attachment_id is not None
                        and job.inbound_attachment_id == doc.inbound_message_attachment_id)):
            return _unavailable(doc)
        artifact = job.extraction
        if (type(artifact) is not dict or artifact.get('method') not in sources.METHODS
                or type(artifact.get('text')) is not str
                or len(artifact['text']) > 100_000 or len(artifact['text']) > remaining):
            return _unavailable(doc)
        warnings = artifact.get('warnings', [])
        if type(warnings) is not list or any(type(item) is not str for item in warnings):
            return _unavailable(doc)
        extraction_sha256 = sources.artifact_digest(artifact)
        excerpt = _safe_excerpt(artifact['text'])
        if excerpt is None:
            return _unavailable(doc)
        start, character = excerpt
        receipt = sources.verify_text_evidence_in_session(
            db, draft_id=draft_id, actor_user_id=actor_id,
            payload={'document_id': doc.id, 'expected_original_sha256': doc.sha256,
                     'expected_extraction_sha256': extraction_sha256,
                     'start': start, 'end': start + 1,
                     'quote': character, 'literal': character})
        if (receipt['document_id'] != doc.id
                or receipt['original_sha256'] != doc.sha256
                or receipt['extraction_sha256'] != extraction_sha256
                or receipt['method'] != artifact['method']
                or receipt['content_verified'] is not True):
            return _unavailable(doc)
        return {'document_id': doc.id, 'filename': _filename(doc),
                'available': True, 'unavailable_reason': None,
                'original_sha256': doc.sha256,
                'extraction_sha256': extraction_sha256,
                'method': artifact['method'], 'text': artifact['text'],
                'has_extraction_warnings': bool(warnings), 'content_verified': True}
    except (packages.DeclarationAttachmentConflictError,
            packages.DeclarationAttachmentValidationError,
            ValueError, TypeError, OverflowError, RecursionError, UnicodeError, OSError):
        return _unavailable(doc)


def inspect_description_documents(draft_id, actor_id):
    _ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name != 'postgresql':
            raise packages.DeclarationAttachmentConflictError('description_documents_unavailable')
        try:
            if db.execute(text("SELECT pg_catalog.current_setting('transaction_isolation')")).scalar_one() != 'read committed':
                raise packages.DeclarationAttachmentConflictError('description_documents_isolation_unavailable')
            _, docs, client_id = packages._context(db, draft_id, actor_id)
            result, used = [], 0
            for doc in docs:
                row = _verified_row(db, draft_id, actor_id, client_id, doc,
                                    _TOTAL_TEXT_LIMIT - used)
                result.append(row)
                if row['available']:
                    used += len(row['text'])
            digest = sources.artifact_digest(result)  # bounded whole-list check
            return {'contract_version': 3, 'scope': 'description_verified_text_documents',
                    'documents': result, 'documents_sha256': digest,
                    'changed': False, 'approved': False,
                    'source_evidence_verified': False, 'business_rules_checked': False,
                    'ready_for_submission': False, 'handoff_available': False,
                    'requires_reverification': True}
        except SQLAlchemyError as exc:
            raise packages.DeclarationAttachmentConflictError('description_documents_unavailable') from exc
