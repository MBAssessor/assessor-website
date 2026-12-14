"""Append-only scoped human review journal. Never approves declaration wording."""
from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID
import re
from pydantic import Field, field_validator, model_validator
from sqlalchemy import text
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_links as links, description_sources as sources
from app.domain.preparation.description_facts import _Strict, _safe

KEY = '_preparation_description_reviews_v1'
SCOPE = 'description_correspondence_role_property_review_only'


def _ids(*values):
    if any(type(value) is not int or not 1 <= value <= 2**63 - 1 for value in values):
        raise packages.DeclarationAttachmentValidationError(['description_review_identifier_invalid'])


class ReviewIn(_Strict):
    request_id: str = Field(strict=True, max_length=36)
    expected_revision: int = Field(strict=True, ge=0, le=100)
    expected_link_fingerprint: str = Field(strict=True, pattern=r'^[0-9a-f]{64}$')
    link: links.DescriptionLinkIn
    reviewed_correspondence: bool = Field(strict=True)
    correspondence_reason: str = Field(strict=True, min_length=3, max_length=1000)
    reviewed_source_role: bool = Field(strict=True)
    source_role_reason: str = Field(strict=True, min_length=3, max_length=1000)
    reviewed_property: bool = Field(strict=True)
    property_reason: str = Field(strict=True, min_length=3, max_length=1000)
    _text = field_validator('correspondence_reason', 'source_role_reason', 'property_reason')(_safe)

    @field_validator('request_id')
    @classmethod
    def canonical_uuid(cls, value):
        if str(UUID(value)) != value:
            raise ValueError('description_review_uuid_invalid')
        return value

    @model_validator(mode='after')
    def explicit_reviews(self):
        if not (self.reviewed_correspondence and self.reviewed_source_role and self.reviewed_property):
            raise ValueError('description_explicit_reviews_required')
        return self


def _fail():
    raise packages.DeclarationAttachmentConflictError('description_review_ledger_invalid')


def _ledger(draft, client_id):
    value = (draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []})
    try:
        sources.artifact_digest(value)  # bounded before inspecting untrusted persisted JSON
        if (type(value) is not dict or set(value) != {'version', 'revision', 'entries'}
                or type(value['version']) is not int or value['version'] != 1
                or type(value['revision']) is not int or type(value['entries']) is not list
                or value['revision'] != len(value['entries']) or len(value['entries']) > 100):
            _fail()
        seen = set()
        for revision, entry in enumerate(value['entries'], 1):
            if type(entry) is not dict or set(entry) != {'scope', 'revision', 'request', 'record_id', 'draft_id',
                    'client_id', 'actor_id', 'recorded_at', 'intent_sha256', 'receipt_sha256'}:
                _fail()
            request = ReviewIn.model_validate(entry['request'])
            canonical = request.model_dump(mode='json')
            timestamp = datetime.fromisoformat(entry['recorded_at'])
            if (entry['scope'] != SCOPE or type(entry['revision']) is not int or entry['revision'] != revision
                    or request.expected_revision != revision - 1 or entry['draft_id'] != draft.id
                    or type(entry['draft_id']) is not int or entry['client_id'] != client_id
                    or type(entry['client_id']) is not int or type(entry['actor_id']) is not int or entry['actor_id'] <= 0
                    or type(entry['record_id']) is not int or entry['record_id'] <= 0
                    or timestamp.tzinfo is None or timestamp.utcoffset() is None
                    or request.request_id in seen or entry['request'] != canonical
                    or entry['intent_sha256'] != _intent(draft.id, client_id, entry['actor_id'], entry['record_id'], canonical)
                    or entry['receipt_sha256'] != sources.artifact_digest({k: v for k, v in entry.items() if k != 'receipt_sha256'})):
                _fail()
            seen.add(request.request_id)
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        _fail()
    return deepcopy(value)


def _intent(draft_id, client_id, actor_id, record_id, request):
    return sources.artifact_digest({'draft_id': draft_id, 'client_id': client_id, 'actor_id': actor_id,
                                    'record_id': record_id, 'request': request})


def _response(ledger, *, changed=False, replayed=False):
    return {'scope': SCOPE, 'revision': ledger['revision'], 'entries': ledger['entries'],
            'changed': changed, 'replayed': replayed, 'approved': False,
            'requires_freshness_check': True, 'eligible_for_mapping': False,
            'business_rules_checked': False, 'ready_for_submission': False, 'handoff_available': False}


def inspect_description_reviews(draft_id, actor_id):
    _ids(draft_id, actor_id)
    with packages.SessionLocal() as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        return _response(_ledger(draft, client_id))


def record_description_review(draft_id, actor_id, record_id, payload):
    _ids(draft_id, actor_id, record_id)
    with packages.SessionLocal() as db:
        # SQLite FOR UPDATE is ineffective. Reserve its write transaction before
        # reading the journal; PG serializes with the existing draft row lock.
        if db.get_bind().dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        request = ReviewIn.model_validate(payload)
        normalized = request.model_dump(mode='json')
        ledger = _ledger(draft, client_id)
        intent = _intent(draft_id, client_id, actor_id, record_id, normalized)
        prior = next((e for e in ledger['entries'] if e['request']['request_id'] == request.request_id), None)
        if prior is not None:
            if prior['intent_sha256'] != intent:
                raise packages.DeclarationAttachmentConflictError('description_review_request_reused')
            # Historical replay is not a current-source or current-record claim.
            return _response(ledger, replayed=True)
        if request.expected_revision != ledger['revision'] or ledger['revision'] >= 100:
            raise packages.DeclarationAttachmentConflictError('description_review_revision_changed')
        preview = links.preview_description_link_in_session(db, draft_id, actor_id, record_id, request.link)
        if preview['fingerprint'] != request.expected_link_fingerprint:
            raise packages.DeclarationAttachmentConflictError('description_review_link_stale')
        db.expire_all()
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        if _ledger(draft, client_id) != ledger:
            raise packages.DeclarationAttachmentConflictError('description_review_revision_changed')
        entry = {'scope': SCOPE, 'revision': ledger['revision'] + 1, 'request': normalized,
                 'record_id': record_id, 'draft_id': draft_id, 'client_id': client_id, 'actor_id': actor_id,
                 'recorded_at': datetime.now(timezone.utc).isoformat(), 'intent_sha256': intent}
        entry['receipt_sha256'] = sources.artifact_digest(entry)
        updated = {'version': 1, 'revision': entry['revision'], 'entries': [*ledger['entries'], entry]}
        sources.artifact_digest(updated)
        draft.extracted_data = {**draft.extracted_data, KEY: updated}
        _ledger(draft, client_id)
        # Existing audited commit is the only commit: a failed audit rolls back
        # the review append together with it. No declaration values are written.
        packages.log_event_system(db, 'preparation_description_review_recorded', client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft_id, 'record_id': record_id, 'revision': entry['revision'],
                       'request_id': request.request_id, 'receipt_sha256': entry['receipt_sha256']})
        return _response(updated, changed=True)


def inspect_description_review_freshness(draft_id, actor_id, receipt_sha256):
    """Reverify one historical review. Never turns a scoped review into approval."""
    _ids(draft_id, actor_id)
    if type(receipt_sha256) is not str or not re.fullmatch('[0-9a-f]{64}', receipt_sha256):
        raise packages.DeclarationAttachmentValidationError(['description_review_receipt_invalid'])
    with packages.SessionLocal() as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        ledger = _ledger(draft, client_id)
        entry = next((e for e in ledger['entries'] if e['receipt_sha256'] == receipt_sha256), None)
        if entry is None:
            raise packages.DeclarationAttachmentConflictError('description_review_receipt_unavailable')
        try:
            result = links.preview_description_link_in_session(db, draft_id, actor_id, entry['record_id'], entry['request']['link'])
            state = ('snapshot_matches_requires_history_review'
                     if result['fingerprint'] == entry['request']['expected_link_fingerprint'] else 'stale')
        except (packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentValidationError,
                packages.DeclarationAttachmentNotFoundError):
            state = 'stale_or_unavailable'
        from app.domain.preparation.description_history import inspect_dataset_history_in_session
        history = inspect_dataset_history_in_session(db, draft_id, actor_id, entry)
        if history['state'] == 'changed':
            state = 'stale_dataset_history'
        elif history['state'] == 'unavailable':
            state = 'history_unavailable'
        return {'scope': SCOPE, 'receipt_sha256': receipt_sha256, 'state': state,
                'dataset_history': history,
                'review_recorded': True, 'source_change_history_verified': False,
                'approved': False, 'changed': False,
                'eligible_for_mapping': False, 'business_rules_checked': False,
                'ready_for_submission': False, 'handoff_available': False}
