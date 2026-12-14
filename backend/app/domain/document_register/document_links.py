"""Audited document-only operator associations; never approve goods or submission."""
from copy import deepcopy
from datetime import datetime, timezone
from typing import Annotated, Literal
import re

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_serializer
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview, reviews
from app.domain.document_register.contracts import StrictContract, ReviewedDocument, _uuid, _safe
from app.domain.document_register import document_link_evidence as evidence

KEY = '_document_register_links_v1'
SCOPE = 'document_register_links'
_SHA = re.compile(r'[0-9a-f]{64}\Z', re.ASCII)


class LinkIn(StrictContract):
    request_id: StrictStr
    action: Literal['confirm', 'revoke']
    packing_logical_id: StrictStr
    invoice_logical_id: StrictStr
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    expected_registry_revision: Annotated[StrictInt, Field(ge=1)]
    expected_source_fingerprint: StrictStr
    reviewed: StrictBool
    reason: Annotated[StrictStr, Field(min_length=3, max_length=1000)]
    review_evidence: evidence.LinkReview | None = None

    @model_serializer(mode='wrap')
    def historical_shape(self, handler):
        data = handler(self)
        if self.review_evidence is None:
            data.pop('review_evidence', None)
        return data

    _ids = field_validator('request_id', 'packing_logical_id', 'invoice_logical_id')(_uuid)

    @field_validator('expected_source_fingerprint')
    @classmethod
    def fingerprint(cls, value):
        if not _SHA.fullmatch(value):
            raise ValueError('sha256_required')
        return value

    @field_validator('reviewed')
    @classmethod
    def human_review(cls, value):
        if value is not True:
            raise ValueError('human_review_required')
        return value

    @field_validator('reason')
    @classmethod
    def safe_reason(cls, value):
        _safe(value)
        if value != value.strip() or len(value.strip()) < 3:
            raise ValueError('reason_required')
        return value


def _fail(code):
    raise packages.DeclarationAttachmentConflictError('document_register_links_' + code)


def _hash(value):
    return reviews._bounded(value)


def _intent(draft, client_id, actor_id, request):
    return _hash({'draft_id': draft.id, 'client_id': client_id, 'actor_id': actor_id, 'request': request})


def _load(draft, client_id):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []}))
    try:
        _hash(ledger)
        if (type(ledger) is not dict or set(ledger) != {'version', 'revision', 'entries'}
                or type(ledger['version']) is not int or ledger['version'] != 1
                or type(ledger['revision']) is not int or type(ledger['entries']) is not list
                or ledger['revision'] != len(ledger['entries']) or not 0 <= ledger['revision'] <= 100):
            _fail('history_invalid')
        seen, previous, latest = set(), None, {}
        for revision, entry in enumerate(ledger['entries'], 1):
            keys = {'revision', 'request', 'draft_id', 'client_id', 'actor_id', 'recorded_at',
                    'binding', 'intent_sha256', 'previous_receipt_sha256', 'receipt_sha256'}
            if type(entry) is not dict or set(entry) != keys:
                _fail('history_invalid')
            request = LinkIn.model_validate(entry['request']).model_dump(mode='json')
            stamp = datetime.fromisoformat(entry['recorded_at'])
            binding = entry['binding']
            extra = {'operator_evidence', 'evidence_documents'} if request.get('review_evidence') else set()
            if (type(binding) is not dict or set(binding) != {'source_fingerprint', 'registry_revision',
                    'registry_receipt_sha256', 'packing_document', 'invoice_document'} | extra
                    or binding['source_fingerprint'] != request['expected_source_fingerprint']
                    or type(binding['registry_revision']) is not int
                    or binding['registry_revision'] != request['expected_registry_revision']
                    or not _SHA.fullmatch(binding['registry_receipt_sha256'])):
                _fail('history_invalid')
            for kind, field in [('packing_list', 'packing_document'), ('invoice', 'invoice_document')]:
                row = binding[field]
                if type(row) is not dict or set(row) != {'document', 'sha256'} or not _SHA.fullmatch(row['sha256']):
                    _fail('history_invalid')
                document = ReviewedDocument.model_validate(row['document']).model_dump(mode='json')
                identity = request['packing_logical_id' if kind == 'packing_list' else 'invoice_logical_id']
                if (document != row['document'] or document['logical_id'] != identity
                        or document['document_kind'] not in (evidence.KINDS if kind == 'packing_list' and extra else {kind})
                        or document['confirmed'] is not True):
                    _fail('history_invalid')
            if extra:
                if (type(binding['evidence_documents']) is not list or not 2 <= len(binding['evidence_documents']) <= 4):
                    _fail('history_invalid')
                for wrapper in binding['evidence_documents']:
                    if (type(wrapper) is not dict or set(wrapper) != {'document', 'sha256'}
                            or not _SHA.fullmatch(wrapper['sha256'])
                            or ReviewedDocument.model_validate(wrapper['document']).model_dump(mode='json') != wrapper['document']):
                        _fail('history_invalid')
                evidence.validate_saved(request, binding)
            prior = latest.get(request['packing_logical_id'])
            if request['action'] == 'revoke' and (not prior or prior['action'] != 'confirm'
                    or prior['invoice_logical_id'] != request['invoice_logical_id']):
                _fail('history_invalid')
            if (type(entry['revision']) is not int or entry['revision'] != revision
                    or request['expected_revision'] != revision - 1 or entry['request'] != request
                    or type(entry['draft_id']) is not int or entry['draft_id'] != draft.id
                    or type(entry['client_id']) is not int or entry['client_id'] != client_id
                    or type(entry['actor_id']) is not int or entry['actor_id'] <= 0 or stamp.tzinfo is None
                    or entry['previous_receipt_sha256'] != previous or request['request_id'] in seen
                    or entry['intent_sha256'] != _intent(draft, client_id, entry['actor_id'], request)
                    or entry['receipt_sha256'] != _hash({k:v for k,v in entry.items() if k != 'receipt_sha256'})):
                _fail('history_invalid')
            previous = entry['receipt_sha256']
            seen.add(request['request_id'])
            latest[request['packing_logical_id']] = request
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        _fail('history_invalid')
    return ledger


def _snapshot(db, draft, client_id, actor_id, *, lock=False, lock_context=True):
    source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor_id, lock_sources=lock, lock_context=lock_context)
    ledger = reviews._ledger(draft, client_id)
    return source, ledger, reviews._response(draft, ledger, source)


def _binding(request, source, registry_ledger, registry, *, operator_evidence=None):
    available = {row['document_id']: row for row in source['files'] if row['state'] == 'available'}
    rows = {row['logical_id']: row for row in registry['documents']}
    selected = []
    for field, kind in [('packing_logical_id', 'packing_list'), ('invoice_logical_id', 'invoice')]:
        row = rows.get(request[field])
        kinds = evidence.KINDS if kind == 'packing_list' and request.get('review_evidence') else {kind}
        if not row or row['confirmed'] is not True or row['document_kind'] not in kinds or row['document_id'] not in available:
            return None
        selected.append({'document': deepcopy(row), 'sha256': available[row['document_id']]['sha256']})
    if not registry['source_current'] or not registry_ledger['entries']:
        return None
    result = {'source_fingerprint': source['source_fingerprint'], 'registry_revision': registry['revision'],
            'registry_receipt_sha256': registry_ledger['entries'][-1]['receipt_sha256'],
            'packing_document': selected[0], 'invoice_document': selected[1]}
    if request.get('review_evidence'):
        try:
            identities = evidence.selection(request, rows)
            if operator_evidence is None or any(rows[identity]['document_id'] not in available for identity in identities):
                return None
            result['evidence_documents'] = [{'document': deepcopy(rows[identity]),
                'sha256': available[rows[identity]['document_id']]['sha256']} for identity in identities]
            result['operator_evidence'] = deepcopy(operator_evidence)
            evidence.validate_saved(request, result)
        except (ValueError, TypeError, KeyError):
            return None
    return result


def _response(draft, ledger, source, registry_ledger, registry, *, operation_entry=None, replayed=False):
    latest = {}
    for entry in ledger['entries']:
        latest[entry['request']['packing_logical_id']] = entry
    links = []
    for identity, entry in sorted(latest.items()):
        request = entry['request']
        current = _binding(request, source, registry_ledger, registry,
                           operator_evidence=entry['binding'].get('operator_evidence'))
        state = 'revoked' if request['action'] == 'revoke' else 'current' if current == entry['binding'] and _chain_compatible(request, latest) else 'stale'
        links.append({'packing_logical_id': identity, 'invoice_logical_id': request['invoice_logical_id'],
                      'state': state, 'revision': entry['revision'], 'receipt_sha256': entry['receipt_sha256'],
                      **({'review_basis': request['review_evidence']['basis'], 'operator_confirmed': True,
                          'review_evidence': deepcopy(entry['binding']['operator_evidence'])} if request.get('review_evidence') else {})})
    available = {row['document_id'] for row in source['files'] if row['state'] == 'available'}
    def options(kind):
        return [{key: row[key] for key in ('logical_id', 'document_id', 'document_kind', 'document_number', 'issue_date', 'issuer', 'page_start', 'page_end')}
                for row in registry['documents'] if row['confirmed'] is True and row['document_kind'] == kind
                and row['document_id'] in available]
    return {'contract_version': 1, 'scope': SCOPE, 'draft_id': draft.id, 'revision': ledger['revision'],
            'source_fingerprint': source['source_fingerprint'], 'registry_revision': registry['revision'],
            'source_current': registry['source_current'], 'packing_documents': options('packing_list'),
            'supporting_documents': [item for kind in sorted(evidence.KINDS) for item in options(kind)],
            'invoices': options('invoice'), 'links': links, 'replayed': replayed,
            'history': [{key: entry[key] for key in ('revision', 'actor_id', 'recorded_at', 'receipt_sha256')}
                        | {key: entry['request'][key] for key in ('action', 'packing_logical_id', 'invoice_logical_id', 'reason')}
                        | ({'review_basis': entry['request']['review_evidence']['basis'],
                            'review_evidence': deepcopy(entry['binding']['operator_evidence'])} if entry['request'].get('review_evidence') else {})
                        for entry in ledger['entries']],
            'operation_receipt': None if operation_entry is None else {
                'request_id': operation_entry['request']['request_id'], 'revision': operation_entry['revision'],
                'receipt_sha256': operation_entry['receipt_sha256']},
            'can_apply': False, 'can_send': False, 'ready_for_submission': False}


def trusted_links(draft, client_id, source, registry_ledger, registry):
    """Only verified CURRENT receipts enter the pure reconciliation boundary."""
    state = _response(draft, _load(draft, client_id), source, registry_ledger, registry)
    return [{key: row[key] for key in ('packing_logical_id', 'invoice_logical_id', 'receipt_sha256')}
            for row in state['links'] if row['state'] == 'current']


def inspect_links(draft_id, actor_id):
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id, lock=False)
        ledger = _load(draft, client_id)
        return _response(draft, ledger, *_snapshot(db, draft, client_id, actor_id, lock_context=False))


def _chain_compatible(request, latest):
    review = request.get('review_evidence')
    if not review or review['basis'] != 'reviewed_chain':
        return True
    # A self-contained explicit page review does not require automatic chain
    # propagation. It also cannot overrule a conflicting/revoked operator
    # decision on another document in that chain.
    for identity in {review['bridge_logical_id'], review['veterinary_logical_id']} - {request['packing_logical_id']}:
        previous = latest.get(identity)
        if previous and (previous['request']['action'] != 'confirm'
                         or previous['request']['invoice_logical_id'] != request['invoice_logical_id']):
            return False
    return True


def _resolve_review(db, draft, docs, client_id, request, source, registry):
    if not request.get('review_evidence'):
        return None
    from app.domain.document_register.document_observations import extract_observations
    from app.domain.document_register.cross_document import reconcile_documents
    rows = {row['logical_id']: row for row in registry['documents']}
    try:
        latest = {entry['request']['packing_logical_id']: entry for entry in _load(draft, client_id)['entries']}
        if not _chain_compatible(request, latest):
            _fail('evidence_contradiction')
        selected = evidence.selection(request, rows)
        available = {row['document_id'] for row in source['files'] if row['state'] == 'available'}
        identities = set(selected) | {row['logical_id'] for row in registry['documents']
                                     if row['confirmed'] and row['document_kind'] == 'invoice'}
        reviews_by_id, observations = {}, []
        for identity in sorted(identities):
            row = rows[identity]
            doc = next((doc for doc in docs if doc.id == row['document_id']), None)
            if doc is None or doc.id not in available:
                _fail('evidence_unavailable')
            review, _ = preview._source(db, draft, doc, client_id, lock=True)
            reviews_by_id[identity] = review, doc.sha256
            observations.append(extract_observations(review, {
                'logical_document_id': identity, 'document_kind': row['document_kind'],
                'document_id': doc.id, 'source_sha256': doc.sha256,
                'page_start': row['page_start'], 'page_end': row['page_end']})['document'])
        proof = evidence.resolve(request, rows, reviews_by_id)
        # Preserve the full existing automatic identity contradiction guards.
        # This temporary proposal never persists facts or infers chain links.
        for identity in selected:
            if rows[identity]['document_kind'] == 'invoice':
                continue
            result = reconcile_documents(scope_id=f'draft:{draft.id}', source_fingerprint=source['source_fingerprint'],
                documents=observations, lines=[], required_fields=[], operator_links=[{
                    'packing_logical_id': identity, 'invoice_logical_id': request['invoice_logical_id'],
                    'receipt_sha256': '0'*64}])
            relation = next(item for item in result['document_links'] if item['logical_document_id'] == identity)
            if relation['state'] != 'proposed' or relation['invoice_document_ids'] != [request['invoice_logical_id']]:
                _fail('evidence_contradiction')
        return proof
    except (ValueError, KeyError, TypeError):
        _fail('evidence_invalid')


def record_link(draft_id, actor_id, payload):
    request = LinkIn.model_validate(payload).model_dump(mode='json')
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        ledger = _load(draft, client_id)
        intent = _intent(draft, client_id, actor_id, request)
        prior = next((e for e in ledger['entries'] if e['request']['request_id'] == request['request_id']), None)
        if prior:
            if prior['intent_sha256'] != intent:
                _fail('request_reused')
            try:
                snapshot = _snapshot(db, draft, client_id, actor_id)
            except (packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentValidationError):
                # Replaying historical intent never requires reauthorizing its old sources.
                empty = {'files': [], 'source_fingerprint': preview._digest({'source_unavailable': True})}
                register = reviews._ledger(draft, client_id)
                snapshot = empty, register, reviews._response(draft, register, empty)
            return _response(draft, ledger, *snapshot, operation_entry=prior, replayed=True)
        source, register, registry = _snapshot(db, draft, client_id, actor_id, lock=True)
        if request['expected_revision'] != ledger['revision'] or ledger['revision'] >= 100:
            _fail('revision_changed')
        if request['expected_source_fingerprint'] != source['source_fingerprint']:
            _fail('source_changed')
        if request['expected_registry_revision'] != registry['revision']:
            _fail('registry_changed')
        proof = _resolve_review(db, draft, docs, client_id, request, source, registry)
        binding = _binding(request, source, register, registry, operator_evidence=proof)
        if binding is None:
            _fail('selection_unavailable')
        previous = next((e for e in reversed(ledger['entries'])
                         if e['request']['packing_logical_id'] == request['packing_logical_id']), None)
        if request['action'] == 'revoke' and (not previous or previous['request']['action'] != 'confirm'
                or previous['request']['invoice_logical_id'] != request['invoice_logical_id']):
            _fail('revoke_conflict')
        entry = {'revision': ledger['revision'] + 1, 'request': request, 'draft_id': draft.id,
                 'client_id': client_id, 'actor_id': actor_id, 'recorded_at': datetime.now(timezone.utc).isoformat(),
                 'binding': binding, 'intent_sha256': intent,
                 'previous_receipt_sha256': ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None}
        entry['receipt_sha256'] = _hash(entry)
        updated = {'version': 1, 'revision': entry['revision'], 'entries': [*ledger['entries'], entry]}
        _hash(updated)
        draft.extracted_data = {**draft.extracted_data, KEY: updated}
        _load(draft, client_id)
        db.flush()
        final = _snapshot(db, draft, client_id, actor_id, lock=True)
        final_proof = _resolve_review(db, draft, docs, client_id, request, final[0], final[2])
        if _binding(request, *final, operator_evidence=final_proof) != binding:
            _fail('source_changed')
        state = _response(draft, updated, *final, operation_entry=entry)
        packages.log_event_system(db, 'document_register_link_' + request['action'], client_id=client_id,
            user_id=actor_id, meta_dict={'draft_id': draft_id, 'revision': entry['revision'],
                'request_id': request['request_id'], 'receipt_sha256': entry['receipt_sha256'],
                'packing_logical_id': request['packing_logical_id'], 'invoice_logical_id': request['invoice_logical_id']})
        return state
