"""Strict human-review inputs; authorization and source verification belong to caller.

Evidence offsets are Python Unicode code points, never UTF-16 offsets. Validation
does not infer that OCR, a citation, or a reviewed document is a customs approval.
"""
from datetime import date
import re
import unicodedata
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator, model_serializer

from app.domain.document_register.candidates import _validate


PositiveId = Annotated[StrictInt, Field(gt=0)]
Page = Annotated[StrictInt, Field(ge=1, le=20)]
Offset = Annotated[StrictInt, Field(ge=0, le=100_000)]
Kind = Literal['cmr', 'awb', 'invoice', 'proforma_invoice', 'packing_list', 'quality_certificate',
               'origin_certificate', 'veterinary_certificate', 'statement', 'letter', 'other']
Purpose = Literal['export', 'transit', 'unknown']
DateRole = Literal['issue', 'loading', 'unknown']
_SHA = re.compile(r'[0-9a-f]{64}\Z')
_ISO = re.compile(r'\d{4}-\d{2}-\d{2}\Z', re.ASCII)


def _safe(value, *, multiline=False):
    if value is None:
        return value
    for char in value:
        category = unicodedata.category(char)
        if category in {'Cc', 'Cf', 'Cs'} and not (multiline and char in '\n\r\t'):
            raise ValueError('unsafe_unicode_control')
    return value


def _uuid(value):
    if type(value) is not str:
        raise ValueError('canonical_uuid_required')
    try:
        if str(UUID(value)) != value:
            raise ValueError('canonical_uuid_required')
    except (ValueError, AttributeError):
        raise ValueError('canonical_uuid_required') from None
    return value


class StrictContract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, validate_assignment=True)


class FieldEvidence(StrictContract):
    page: Page
    start: Offset
    end: Offset
    raw_value: Annotated[StrictStr, Field(min_length=1, max_length=300)]

    @field_validator('raw_value')
    @classmethod
    def safe_raw(cls, value):
        return _safe(value, multiline=True)

    @model_validator(mode='after')
    def valid_interval(self):
        if self.end <= self.start or len(self.raw_value) != self.end - self.start:
            raise ValueError('invalid_evidence_interval')
        return self


class FieldProvenance(StrictContract):
    document_number: FieldEvidence | None = None
    issue_date: FieldEvidence | None = None
    issuer: FieldEvidence | None = None
    document_date: FieldEvidence | None = None

    @model_serializer(mode='wrap')
    def historical_shape(self, handler):
        data = handler(self)
        if self.document_date is None:
            data.pop('document_date', None)
        return data


class ReviewedDocument(StrictContract):
    logical_id: StrictStr
    document_id: PositiveId
    page_start: Page
    page_end: Page
    document_kind: Kind
    purpose: Purpose
    document_number: Annotated[StrictStr, Field(min_length=1, max_length=160)] | None = None
    number_absence_confirmed: StrictBool | None = None
    issue_date: StrictStr | None = None
    document_date: StrictStr | None = None
    document_date_role: DateRole | None = None
    issuer: Annotated[StrictStr, Field(min_length=1, max_length=300)] | None = None
    confirmed: StrictBool
    field_provenance: FieldProvenance = Field(default_factory=FieldProvenance)
    manual_reason: Annotated[StrictStr, Field(max_length=1000)] | None = None

    _logical_uuid = field_validator('logical_id')(_uuid)

    @model_serializer(mode='wrap')
    def historical_shape(self, handler):
        data = handler(self)
        # Old ledger requests must reserialize byte-for-byte canonically: a
        # newly introduced default may not change their intent/receipt hashes.
        if self.number_absence_confirmed is None:
            data.pop('number_absence_confirmed', None)
        for field in ('document_date', 'document_date_role'):
            if getattr(self, field) is None:
                data.pop(field, None)
        return data

    @field_validator('document_number', 'issuer', 'manual_reason')
    @classmethod
    def safe_field(cls, value):
        _safe(value)
        if value is not None and not value.strip():
            raise ValueError('blank_field')
        return value

    @field_validator('issue_date', 'document_date')
    @classmethod
    def iso_date(cls, value):
        if value is not None:
            if not _ISO.fullmatch(value):
                raise ValueError('iso_date_required')
            date.fromisoformat(value)
        return value

    @model_validator(mode='after')
    def valid_boundaries(self):
        if self.page_end < self.page_start:
            raise ValueError('invalid_document_interval')
        if self.document_kind != 'veterinary_certificate' and self.purpose != 'unknown':
            raise ValueError('purpose_requires_veterinary_certificate')
        return self


class ReviewRequest(StrictContract):
    request_id: StrictStr
    expected_source_fingerprint: StrictStr
    reviewed: StrictBool

    _request_uuid = field_validator('request_id')(_uuid)

    @field_validator('expected_source_fingerprint')
    @classmethod
    def fingerprint(cls, value):
        if not _SHA.fullmatch(value):
            raise ValueError('invalid_source_fingerprint')
        return value

    @field_validator('reviewed')
    @classmethod
    def explicit_review(cls, value):
        if value is not True:
            raise ValueError('explicit_review_required')
        return value


class SaveReviewIn(ReviewRequest):
    expected_revision: Annotated[StrictInt, Field(ge=0, le=100)]
    documents: Annotated[list[ReviewedDocument], Field(min_length=1, max_length=60)]
    reason: Annotated[StrictStr, Field(min_length=3, max_length=1000)]

    @field_validator('reason')
    @classmethod
    def meaningful_reason(cls, value):
        _safe(value)
        if len(value.strip()) < 3:
            raise ValueError('review_reason_required')
        return value

    @model_validator(mode='after')
    def unique_documents(self):
        if len({row.logical_id for row in self.documents}) != len(self.documents):
            raise ValueError('duplicate_logical_id')
        return self


class InvoiceConfirmationIn(StrictContract):
    """Human confirmation of one logical invoice, not a whole-file classification."""
    logical_id: StrictStr
    document_id: PositiveId
    source_sha256: Annotated[StrictStr, Field(pattern=r'^[0-9a-f]{64}$')]
    page_start: Page
    page_end: Page
    total_amount: Annotated[StrictStr, Field(pattern=r'^[0-9]{1,16}(\.[0-9]{1,6})?$', max_length=23)]
    currency: Annotated[StrictStr, Field(pattern=r'^[A-Z]{3}$')]
    invoice_date: StrictStr
    original_checked: StrictBool
    manual_reason: Annotated[StrictStr, Field(min_length=3, max_length=1000)]
    _id = field_validator('logical_id')(_uuid)

    @model_validator(mode='after')
    def original_required(self):
        if self.original_checked is not True or self.page_end < self.page_start:
            raise ValueError('invoice_original_confirmation_required')
        if not _ISO.fullmatch(self.invoice_date):
            raise ValueError('invoice_iso_issue_date_required')
        date.fromisoformat(self.invoice_date)
        _safe(self.manual_reason)
        if self.manual_reason != self.manual_reason.strip() or len(self.manual_reason) < 3:
            raise ValueError('invoice_manual_reason_required')
        return self


class ApplyIn(ReviewRequest):
    expected_revision: Annotated[StrictInt, Field(ge=1, le=100)]
    logical_ids: Annotated[list[StrictStr], Field(min_length=1, max_length=60)]
    invoice_confirmation: InvoiceConfirmationIn | None = None

    @model_serializer(mode='wrap')
    def historical_apply_shape(self, handler):
        data = handler(self)
        if self.invoice_confirmation is None:
            data.pop('invoice_confirmation', None)
        return data

    @field_validator('logical_ids')
    @classmethod
    def unique_selection(cls, value):
        for logical_id in value:
            _uuid(logical_id)
        if len(set(value)) != len(value):
            raise ValueError('duplicate_logical_id')
        return value


def _equivalent(field, value, raw):
    if value == raw:
        return True
    if field not in {'issue_date', 'document_date'}:
        return False
    # Only unambiguous printed date normalization is automatic.
    if not re.fullmatch(r'\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{4}', raw, re.ASCII):
        return False
    parts = list(map(int, re.split(r'[-./]', raw)))
    if len(re.split(r'[-./]', raw)[0]) == 4:
        year, month, day = parts
    else:
        day, month, year = parts
        if day <= 12:
            return False
    try:
        return date(year, month, day).isoformat() == value
    except ValueError:
        return False


def validate_number_absence(row):
    """New-write gate only; historical DTO parsing deliberately stays permissive.

    B/N is an explicit staff attestation about the original, never an OCR
    fallback or a synthesized document number. Do not normalize aliases.
    """
    number = row.document_number
    normalized = unicodedata.normalize('NFKC', number).strip().upper() if number is not None else None
    alias = normalized is not None and re.fullmatch(r'(?:B|Б|В)[\s./\\_-]*(?:N|Н)\.?', normalized)
    described_marker = normalized is not None and re.match(r'^(?:B|Б|В)\s*[/\\]\s*(?:N|Н)(?:$|\s|\()', normalized)
    if (alias or described_marker) and number != 'B/N':
        raise ValueError('number_absence_canonical_marker_required')
    if row.number_absence_confirmed is True and number != 'B/N':
        raise ValueError('number_absence_marker_required')
    if number == 'B/N':
        if (row.number_absence_confirmed is not True or row.document_kind == 'other'
                or row.field_provenance.document_number is not None
                or row.manual_reason is None or len(row.manual_reason.strip()) < 3):
            raise ValueError('number_absence_explicit_review_required')


def validate_document_date(row):
    """New-write date-role gate; never reinterpret legacy issue_date/history.

    A loading date is a separately accepted document reference date, not a
    manufactured issuance date. Its acceptance always needs a human reason.
    """
    value, role = row.document_date, row.document_date_role
    if value is None:
        if row.field_provenance.document_date is not None:
            raise ValueError('document_date_evidence_without_value')
        if role is not None and row.confirmed:
            raise ValueError('document_date_role_requires_value')
        return
    if role not in {'issue', 'loading'}:
        raise ValueError('document_date_role_required')
    if role == 'issue' and row.issue_date is not None and row.issue_date != value:
        raise ValueError('document_issue_date_conflict')
    if role == 'loading' and (row.manual_reason is None or len(row.manual_reason.strip()) < 3):
        raise ValueError('document_loading_date_explicit_review_required')


def _automatic_equivalent(row, field, value, evidence, sourcefiles, automatic_candidates):
    """Internal current-server witness only; never a client attestation.

    The caller freshly obtains authorized preview files from the same locked
    source transaction. Match the entire document role and exact raw citation,
    not just a normalized value or a client-provided candidate identifier.
    """
    if evidence is None or type(automatic_candidates) is not list:
        return False
    source=sourcefiles.get(row.document_id)
    if not source: return False
    citation=evidence.model_dump()
    for file in automatic_candidates:
        if (type(file) is not dict or file.get('state')!='available'
                or file.get('document_id')!=row.document_id or file.get('sha256')!=source['sha256']):
            continue
        analysis=file.get('analysis')
        if type(analysis) is not dict or type(analysis.get('documents')) is not list: continue
        for candidate in analysis['documents']:
            if (type(candidate) is not dict or any(candidate.get(k)!=getattr(row,k)
                    for k in ('document_kind','purpose','page_start','page_end'))): continue
            identity=candidate.get('source')
            if (type(identity) is not dict or identity.get('document_id')!=row.document_id
                    or identity.get('sha256')!=source['sha256']): continue
            for proposed in candidate.get('field_candidates',[]):
                if (type(proposed) is not dict or proposed.get('field_name')!=field
                        or proposed.get('normalized_value')!=value or proposed.get('source')!=identity
                        or any(proposed.get(k)!=v for k,v in citation.items())): continue
                if field=='document_date' and proposed.get('date_role')!=row.document_date_role: continue
                return True
    return False


def validate_review_documents(documents, sourcefiles, *, automatic_candidates=None):
    """Return uncovered [{document_id, page}], or raise ValueError.

    sourcefiles maps authorized document IDs to {sha256, review:{text,pages}}.
    The caller must reverify original bytes, source identity and fingerprints in
    its transaction. Optional automatic_candidates must be those freshly rebuilt
    server preview files, never request JSON. This function neither obtains nor
    establishes ownership. Historical DTO/ledger serialization is unchanged.
    """
    if type(documents) is not list or not 1 <= len(documents) <= 60 or type(sourcefiles) is not dict:
        raise ValueError('invalid_review_documents')
    occupied, sources, logical_ids = set(), {}, set()
    for document_id, source in sourcefiles.items():
        if (type(document_id) is not int or document_id <= 0 or type(source) is not dict
                or type(source.get('sha256')) is not str or not _SHA.fullmatch(source['sha256'])
                or type(source.get('review')) is not dict):
            raise ValueError('invalid_review_source')
        review = source['review']
        _validate(review.get('text'), review.get('pages'))
        sources[document_id] = review
    for row in documents:
        if not isinstance(row, ReviewedDocument):
            raise ValueError('validated_document_required')
        validate_number_absence(row)
        validate_document_date(row)
        if row.logical_id in logical_ids:
            raise ValueError('duplicate_logical_id')
        logical_ids.add(row.logical_id)
        review = sources.get(row.document_id)
        if review is None or row.page_end > len(review['pages']):
            raise ValueError('document_source_or_page_unavailable')
        for page in range(row.page_start, row.page_end + 1):
            key = (row.document_id, page)
            if key in occupied:
                raise ValueError('overlapping_document_pages')
            occupied.add(key)
        for field in ('document_number', 'issue_date', 'issuer', 'document_date'):
            value, evidence = getattr(row, field), getattr(row.field_provenance, field)
            if evidence is not None:
                if value is None or not row.page_start <= evidence.page <= row.page_end:
                    raise ValueError('evidence_outside_document')
                page = review['pages'][evidence.page - 1]
                if not page['start'] <= evidence.start < evidence.end <= page['end']:
                    raise ValueError('evidence_outside_page')
                if review['text'][evidence.start:evidence.end] != evidence.raw_value:
                    raise ValueError('evidence_text_mismatch')
            if value is not None and (evidence is None or not _equivalent(field, value, evidence.raw_value)):
                if _automatic_equivalent(row,field,value,evidence,sourcefiles,automatic_candidates):
                    continue
                if row.manual_reason is None or len(row.manual_reason.strip()) < 3:
                    raise ValueError('manual_reason_required')
    return [{'document_id': document_id, 'page': page['page']}
            for document_id, review in sorted(sources.items()) for page in review['pages']
            if (document_id, page['page']) not in occupied]
