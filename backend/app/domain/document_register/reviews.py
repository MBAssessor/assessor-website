"""Append-only staff decisions in the existing locked draft JSON; no original edits."""
from copy import deepcopy
from datetime import datetime, timezone
import json

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview
from app.domain.document_register.contracts import SaveReviewIn, ApplyIn, ReviewedDocument, validate_review_documents, validate_number_absence, validate_document_date

KEY = '_document_register_ledger_v1'
SCOPE = 'document_register_human_decisions'
MAX_LEDGER_BYTES = 2_000_000


def _fail(code):
    raise packages.DeclarationAttachmentConflictError(code)


def _bounded(value):
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)
    if len(raw.encode('utf-8')) > MAX_LEDGER_BYTES:
        _fail('document_register_history_limit')
    return preview._digest(value)


def _intent(draft, client_id, actor_id, operation, request):
    return _bounded({'draft_id': draft.id, 'client_id': client_id, 'actor_id': actor_id,
                     'operation': operation, 'request': request})


def _ledger(draft, client_id):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []}))
    try:
        _bounded(ledger)
        if (type(ledger) is not dict or set(ledger) != {'version', 'revision', 'entries'}
                or type(ledger['version']) is not int or ledger['version'] != 1
                or type(ledger['revision']) is not int or type(ledger['entries']) is not list
                or ledger['revision'] != len(ledger['entries']) or not 0 <= ledger['revision'] <= 100):
            _fail('document_register_history_invalid')
        seen, previous = set(), None
        for revision, entry in enumerate(ledger['entries'], 1):
            keys = {'revision', 'operation', 'request', 'draft_id', 'client_id', 'actor_id',
                    'recorded_at', 'intent_sha256', 'previous_receipt_sha256', 'receipt_sha256'}
            if type(entry) is not dict or set(entry) != keys:
                _fail('document_register_history_invalid')
            cls = SaveReviewIn if entry['operation'] == 'review' else ApplyIn if entry['operation'] == 'apply' else None
            if cls is None:
                _fail('document_register_history_invalid')
            request = cls.model_validate(entry['request']).model_dump(mode='json')
            stamp = datetime.fromisoformat(entry['recorded_at'])
            if (type(entry['revision']) is not int or entry['revision'] != revision
                    or request['expected_revision'] != revision - 1 or entry['request'] != request
                    or type(entry['draft_id']) is not int or entry['draft_id'] != draft.id
                    or type(entry['client_id']) is not int or entry['client_id'] != client_id
                    or type(entry['actor_id']) is not int or entry['actor_id'] <= 0
                    or stamp.tzinfo is None or entry['previous_receipt_sha256'] != previous
                    or request['request_id'] in seen
                    or entry['intent_sha256'] != _intent(draft, client_id, entry['actor_id'], entry['operation'], request)
                    or entry['receipt_sha256'] != _bounded({k:v for k,v in entry.items() if k != 'receipt_sha256'})):
                _fail('document_register_history_invalid')
            previous = entry['receipt_sha256'];seen.add(request['request_id'])
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        _fail('document_register_history_invalid')
    return ledger


def _number_absence_eligible(row):
    try:
        validate_number_absence(ReviewedDocument.model_validate(row))
        return True
    except ValueError:
        return False


def _document_date_eligible(row):
    try:
        validate_document_date(ReviewedDocument.model_validate(row))
        return True
    except ValueError:
        return False


def _response(draft, ledger, source, *, replayed=False, operation_entry=None):
    review = next((entry for entry in reversed(ledger['entries']) if entry['operation'] == 'review'), None)
    applied = next((entry for entry in reversed(ledger['entries']) if entry['operation'] == 'apply'), None)
    current = bool(review and review['request']['expected_source_fingerprint'] == source['source_fingerprint'])
    documents = deepcopy(review['request']['documents']) if review else []
    available = {f['document_id'] for f in source['files'] if f['state'] == 'available'}
    eligible = current and any(d['confirmed'] and d['document_id'] in available
                              and _number_absence_eligible(d) and _document_date_eligible(d) for d in documents)
    projection = (draft.extracted_data or {}).get('summary', {})
    projection = projection.get('document_register') if type(projection) is dict else None
    projection_current = False
    if applied and review and current and applied['revision'] > review['revision']:
        rows = {row['logical_id']: row for row in review['request']['documents']}
        files = {file['document_id']:file for file in source['files'] if file['state'] == 'available'}
        selected = [rows[key] for key in applied['request']['logical_ids'] if key in rows]
        if (len(selected) == len(applied['request']['logical_ids'])
                and all(row['document_id'] in files for row in selected)):
            try:
                projection_current = _bounded(projection) == _bounded(_projection(review, selected, files, source['source_fingerprint']))
            except (ValueError, TypeError, packages.DeclarationAttachmentConflictError):
                projection_current = False
    return {'contract_version': 1, 'scope': SCOPE, 'draft_id': draft.id, 'revision': ledger['revision'],
            'documents': documents, 'source_fingerprint': source['source_fingerprint'],
            'source_current': current, 'can_apply': bool(eligible), 'replayed': replayed,
            'history': [{k:e[k] for k in ('revision', 'operation', 'actor_id', 'recorded_at', 'receipt_sha256')}
                        | {'source_fingerprint': e['request']['expected_source_fingerprint']} for e in ledger['entries']],
            'applied': None if not applied else {
                'logical_ids': applied['request']['logical_ids'], 'revision': applied['revision'],
                'receipt_sha256': applied['receipt_sha256'],
                'source_fingerprint': applied['request']['expected_source_fingerprint'],
                'current': bool(projection_current),
                **({'invoice_confirmation': deepcopy(applied['request']['invoice_confirmation'])}
                   if applied['request'].get('invoice_confirmation') is not None else {})},
            'operation_receipt': None if operation_entry is None else {
                'request_id': operation_entry['request']['request_id'],
                'operation': operation_entry['operation'], 'revision': operation_entry['revision'],
                'actor_id': operation_entry['actor_id'], 'intent_sha256': operation_entry['intent_sha256'],
                'receipt_sha256': operation_entry['receipt_sha256']},
            'requires_review': True, 'ready_for_submission': False, 'handoff_available': False}


def inspect_reviews(draft_id, actor_id):
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id, lock=False)
        source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_context=False)
        return _response(draft, _ledger(draft, client_id), source)


def _append(draft, client_id, actor_id, ledger, operation, request):
    entry = {'revision': ledger['revision'] + 1, 'operation': operation, 'request': request,
             'draft_id': draft.id, 'client_id': client_id, 'actor_id': actor_id,
             'recorded_at': datetime.now(timezone.utc).isoformat(),
             'intent_sha256': _intent(draft, client_id, actor_id, operation, request),
             'previous_receipt_sha256': ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None}
    entry['receipt_sha256'] = _bounded(entry)
    updated = {'version': 1, 'revision': entry['revision'], 'entries': [*ledger['entries'], entry]}
    _bounded(updated)
    draft.extracted_data = {**draft.extracted_data, KEY: updated}
    _ledger(draft, client_id)
    return updated, entry


def _projection(review, selected, files, fingerprint):
    documents = []
    for original in selected:
        row = deepcopy(original)
        row['source'] = {'document_id': row['document_id'], 'sha256': files[row['document_id']]['sha256']}
        documents.append(row)
    return {'scope': SCOPE, 'review_revision': review['revision'],
            'review_receipt_sha256': review['receipt_sha256'], 'source_fingerprint': fingerprint,
            'documents': documents, 'requires_freshness_check': True, 'customs_mapping_confirmed': False}


def record_review(draft_id, actor_id, payload):
    return _write(draft_id, actor_id, 'review', SaveReviewIn.model_validate(payload))


def apply_review(draft_id, actor_id, payload):
    return _write(draft_id, actor_id, 'apply', ApplyIn.model_validate(payload))


def _write(draft_id, actor_id, operation, dto):
    request = dto.model_dump(mode='json')
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        ledger = _ledger(draft, client_id)
        intent = _intent(draft, client_id, actor_id, operation, request)
        previous = next((e for e in ledger['entries'] if e['request']['request_id'] == request['request_id']), None)
        if previous:
            if previous['intent_sha256'] != intent:
                _fail('document_register_request_reused')
            # Historical replay never reapplies or claims current approval.
            try:
                source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id)
            except (packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentValidationError):
                source = {'files': [], 'source_fingerprint': preview._digest({'source_unavailable': True})}
            return _response(draft, ledger, source, replayed=True, operation_entry=previous)
        source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_sources=True)
        if request['expected_revision'] != ledger['revision'] or ledger['revision'] >= 100:
            _fail('document_register_revision_changed')
        if request['expected_source_fingerprint'] != source['source_fingerprint']:
            _fail('document_register_source_changed')
        review = next((e for e in reversed(ledger['entries']) if e['operation'] == 'review'), None)
        if operation == 'review':
            selected = dto.documents
            sources = {}
            allowed = {f['document_id'] for f in source['files'] if f['state'] == 'available'}
            for doc in docs:
                if doc.id in {item.document_id for item in selected}:
                    if doc.id not in allowed:
                        _fail('document_register_source_unavailable')
                    raw, _ = preview._source(db, draft, doc, client_id, lock=True)
                    sources[doc.id] = {'review': raw, 'sha256': doc.sha256}
            validate_review_documents(selected, sources, automatic_candidates=source['files'])
            old = {d['logical_id']:d for d in review['request']['documents']} if review else {}
            for item in request['documents']:
                prior = old.get(item['logical_id'])
                if prior and any(prior.get(f) != item.get(f) for f in ('document_number', 'issue_date', 'issuer', 'document_date', 'document_date_role')):
                    if len((item.get('manual_reason') or '').strip()) < 3:
                        _fail('document_register_edit_reason_required')
            if set(old) - {d['logical_id'] for d in request['documents']} and len(request['reason'].strip()) < 3:
                _fail('document_register_removal_reason_required')
        else:
            if not review or review['request']['expected_source_fingerprint'] != source['source_fingerprint']:
                _fail('document_register_review_stale')
            rows = {d['logical_id']:d for d in review['request']['documents']}
            if any(identity not in rows or not rows[identity]['confirmed'] for identity in dto.logical_ids):
                _fail('document_register_unconfirmed_selection')
            selected_rows = [deepcopy(rows[identity]) for identity in dto.logical_ids]
            if any(not _number_absence_eligible(row) for row in selected_rows):
                _fail('document_register_number_absence_unconfirmed')
            if any(not _document_date_eligible(row) for row in selected_rows):
                _fail('document_register_date_role_unconfirmed')
            allowed = {f['document_id']:f for f in source['files'] if f['state'] == 'available'}
            if any(row['document_id'] not in allowed for row in selected_rows):
                _fail('document_register_source_unavailable')
            if dto.invoice_confirmation is not None:
                from app.domain.document_register.order_invoice import validate_confirmation, InvoiceReadinessError
                try:
                    validate_confirmation(request['invoice_confirmation'], review['request']['documents'],
                        dto.logical_ids, source['files'], docs)
                except InvoiceReadinessError as exc:
                    _fail(str(exc))
            data = deepcopy(draft.extracted_data)
            summary = data.get('summary', {})
            if type(summary) is not dict:
                _fail('document_register_summary_invalid')
            existing = summary.get('document_register')
            if existing is not None and (type(existing) is not dict or existing.get('scope') != SCOPE):
                _fail('document_register_summary_conflict')
            # One explicit projection replaces this module's earlier projection only.
            # Existing invoice/packing/transport/Records values are never overwritten.
            summary['document_register'] = _projection(review, selected_rows, allowed, source['source_fingerprint'])
            data['summary'] = summary
            draft.extracted_data = data
        updated, entry = _append(draft, client_id, actor_id, ledger, operation, request)
        db.flush()
        final = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_sources=True)
        if final['source_fingerprint'] != source['source_fingerprint']:
            _fail('document_register_source_changed')
        # Established audit writer commits all pending business+ledger+audit changes
        # together. Never call the older summary helper, which commits prematurely.
        state = _response(draft, updated, final, operation_entry=entry)
        packages.log_event_system(db, 'document_register_review_saved' if operation == 'review' else 'document_register_applied',
            client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft_id, 'revision': entry['revision'],
                       'request_id': request['request_id'], 'receipt_sha256': entry['receipt_sha256'],
                       **({'invoice_confirmation_sha256': _bounded(request['invoice_confirmation'])}
                          if request.get('invoice_confirmation') is not None else {})})
        return state
