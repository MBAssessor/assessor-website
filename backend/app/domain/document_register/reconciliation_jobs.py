"""Opt-in, audited missing-data tasks and bounded local OCR follow-up.

All facts remain proposals. Original files, original extraction/review and human
decisions are immutable inputs; this ledger records only automation work.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re
import time
from uuid import uuid4
from typing import Literal

from pydantic import StrictBool, StrictInt, StrictStr, Field, field_validator, model_validator
from sqlalchemy import select, text

from app.core.config import settings
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods, preview, reviews
from app.domain.document_register.contracts import StrictContract, _uuid
from app.domain.document_register.layout_tables import validate_layout
from app.domain.document_register import reconciliation_artifacts as artifacts
from app.models import OrderDraft

KEY = '_document_reconciliation_jobs_v1'
STRATEGY = 'exact_review_geometry_v1'
CROP_STRATEGY = 'exact_review_crop_checks_v1'
CMR_STRATEGY = 'exact_cmr_header_checks_v1'
ENABLE_LOCK = 726513029819957
MAX_ENABLED_DRAFTS = 100
MAX_EVENTS = 240
MAX_NORMAL_EVENTS = 220  # Remaining capacity is for terminal events and one stop.
MAX_NORMAL_BYTES = 1_500_000  # Existing hard ledger bound is 2MB.
CLAIM_BYTE_MARGIN = 2_048
MAX_JOBS = 60
MAX_SNAPSHOTS = 20
MAX_TASKS = 120
MAX_REQUESTS = 40
MAX_ARTIFACT_TOTAL = 4_000_000
_SHA = re.compile(r'[0-9a-f]{64}\Z', re.ASCII)
_STATES = {'queued', 'running', 'needs_review', 'blocked', 'stale'}


class RefreshIn(StrictContract):
    request_id: StrictStr
    expected_revision: StrictInt = Field(ge=0, le=MAX_EVENTS)
    expected_registry_revision: StrictInt = Field(ge=0, le=100)
    expected_goods_revision: StrictInt = Field(ge=0, le=100)
    expected_source_fingerprint: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    expected_proposal_fingerprint: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    enabled: StrictBool = True
    mode: Literal['automation', 'snapshot_only'] = 'automation'
    _request_id = field_validator('request_id')(_uuid)

    @model_validator(mode='after')
    def snapshot_stays_off(self):
        if self.mode == 'snapshot_only' and self.enabled is not False:
            raise ValueError('snapshot_only_requires_disabled_automation')
        return self


def _fail(code):
    raise packages.DeclarationAttachmentConflictError(code)


def _now():
    return datetime.now(timezone.utc)


def _hash(value):
    return reviews._bounded(value)


def _encoded_size(value):
    return len(json.dumps(value, ensure_ascii=True, sort_keys=True,
                          separators=(',', ':'), allow_nan=False).encode('ascii'))


def _empty(draft, client):
    return {'version': 1, 'draft_id': draft.id, 'client_id': client, 'revision': 0,
            'enabled': False, 'actor_id': None, 'requests': [], 'snapshots': [], 'jobs': [], 'events': []}


def _load(draft, client):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, _empty(draft, client)))
    try:
        _hash(ledger)
        if (type(ledger) is not dict or set(ledger) != set(_empty(draft, client))
                or type(ledger['version']) is not int or ledger['version'] != 1
                or type(ledger['draft_id']) is not int or ledger['draft_id'] != draft.id
                or type(ledger['client_id']) is not int or ledger['client_id'] != client
                or type(ledger['revision']) is not int or type(ledger['enabled']) is not bool
                or any(type(ledger[key]) is not list for key in ('requests', 'snapshots', 'jobs', 'events'))
                or not 0 <= len(ledger['events']) == ledger['revision'] <= MAX_EVENTS
                or len(ledger['jobs']) > MAX_JOBS or len(ledger['snapshots']) > MAX_SNAPSHOTS
                or len(ledger['requests']) > MAX_REQUESTS + 1
                or (ledger['revision'] and (type(ledger['actor_id']) is not int or ledger['actor_id'] <= 0))
                or (not ledger['revision'] and ledger != _empty(draft, client))):
            raise ValueError('ledger')
        ids = set()
        for job in ledger['jobs']:
            keys = {'job_id', 'draft_id', 'client_id', 'actor_id', 'document_id', 'source_sha256',
                    'review_sha256', 'budget_key', 'strategy', 'source_fingerprint',
                    'registry_revision', 'goods_revision', 'binding_sha256'}
            if (type(job) is not dict or set(job) != keys or job['draft_id'] != draft.id
                    or job['client_id'] != client or _uuid(job['job_id']) != job['job_id'] or job['job_id'] in ids
                    or any(type(job[key]) is not int or job[key] <= 0 for key in ('actor_id', 'document_id'))
                    or any(type(job[key]) is not int or not 0 <= job[key] <= 100 for key in ('registry_revision', 'goods_revision'))
                    or any(type(job[key]) is not str or not _SHA.fullmatch(job[key]) for key in
                           ('source_sha256', 'review_sha256', 'budget_key', 'source_fingerprint', 'binding_sha256'))
                    or job['strategy'] not in {STRATEGY, CROP_STRATEGY, CMR_STRATEGY} or job['budget_key'] != _budget(job)
                    or job['binding_sha256'] != _hash({key: value for key, value in job.items() if key != 'binding_sha256'})):
                raise ValueError('job')
            ids.add(job['job_id'])
        if len({job['budget_key'] for job in ledger['jobs']}) != len(ledger['jobs']):
            raise ValueError('duplicate_budget')
        previous, states, attempts, controls = None, {}, {}, []
        for seq, event in enumerate(ledger['events'], 1):
            if (type(event) is not dict or set(event) != {'sequence', 'job_id', 'state', 'at', 'details', 'previous_sha256', 'event_sha256'}
                    or type(event['sequence']) is not int or event['sequence'] != seq
                    or event['previous_sha256'] != previous or type(event['details']) is not dict
                    or datetime.fromisoformat(event['at']).utcoffset() is None
                    or event['event_sha256'] != _hash({key: value for key, value in event.items() if key != 'event_sha256'})):
                raise ValueError('event')
            previous = event['event_sha256']
            if event['job_id'] is None:
                if (event['state'] not in {'refreshed', 'enabled', 'disabled'}
                        or set(event['details']) != {'snapshot_id', 'enabled', 'actor_id'}
                        or type(event['details']['enabled']) is not bool
                        or type(event['details']['actor_id']) is not int or event['details']['actor_id'] <= 0):
                    raise ValueError('control_event')
                controls.append(event['details'])
                continue
            ident, state = event['job_id'], event['state']
            old = states.get(ident)
            if (ident not in ids or state not in _STATES or not (
                    old is None and state == 'queued'
                    or old == 'queued' and state in {'running', 'stale', 'blocked'}
                    or old == 'running' and state in {'queued', 'needs_review', 'blocked', 'stale'})):
                raise ValueError('transition')
            if state == 'running':
                attempts[ident] = attempts.get(ident, 0) + 1
                details = event['details']
                if (set(details) != {'claim_token', 'lease_until', 'attempt'}
                        or _uuid(details['claim_token']) != details['claim_token']
                        or datetime.fromisoformat(details['lease_until']).utcoffset() is None
                        or type(details['attempt']) is not int or details['attempt'] != attempts[ident]
                        or not 1 <= details['attempt'] <= 2):
                    raise ValueError('attempt')
            if state == 'queued' and old == 'running':
                if attempts[ident] >= 2 or datetime.fromisoformat(event['details']['not_before']).utcoffset() is None:
                    raise ValueError('retry')
            states[ident] = state
        if set(states) != ids:
            raise ValueError('missing_event')
        for snap in ledger['snapshots']:
            if (set(snap) != {'snapshot_id', 'context', 'tasks', 'recorded_at', 'actor_id'}
                    or len(snap['tasks']) > MAX_TASKS or type(snap['tasks']) is not list
                    or snap['snapshot_id'] != _hash({'context': snap['context'], 'tasks': snap['tasks']})
                    or datetime.fromisoformat(snap['recorded_at']).utcoffset() is None):
                raise ValueError('snapshot')
        if ledger['revision'] and (not controls or ledger['enabled'] is not controls[-1]['enabled']
                or ledger['actor_id'] != controls[-1]['actor_id']
                or any(row['snapshot_id'] not in {snap['snapshot_id'] for snap in ledger['snapshots']} for row in controls)):
            raise ValueError('control_binding')
        request_ids = set()
        for receipt in ledger['requests']:
            if (set(receipt) != {'request_id', 'intent_sha256', 'revision', 'snapshot_id', 'enabled', 'receipt_sha256'}
                    or _uuid(receipt['request_id']) != receipt['request_id'] or receipt['request_id'] in request_ids
                    or receipt['receipt_sha256'] != _hash({key: value for key, value in receipt.items() if key != 'receipt_sha256'})
                    or type(receipt['enabled']) is not bool
                    or type(receipt['revision']) is not int or not 0 < receipt['revision'] <= ledger['revision']):
                raise ValueError('receipt')
            request_ids.add(receipt['request_id'])
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        _fail('document_reconciliation_history_invalid')
    return ledger


def _pending(ledger):
    latest = {event['job_id']: event['state'] for event in ledger['events'] if event['job_id'] is not None}
    return sum(state == 'running' for state in latest.values()), latest


def _event(ledger, job_id, state, details, *, reserved=False):
    pending, latest = _pending(ledger)
    if job_id is not None:
        pending += int(state == 'running') - int(latest.get(job_id) == 'running')
    # Never spend capacity already owed to another running task's terminal
    # event. Enabled automation always retains one independently audited STOP.
    limit = MAX_EVENTS - pending - int(ledger['enabled'])
    if not reserved:
        limit = min(limit, MAX_NORMAL_EVENTS)
    if len(ledger['events']) >= limit:
        _fail('document_reconciliation_history_limit')
    value = {'sequence': len(ledger['events']) + 1, 'job_id': job_id, 'state': state,
             'at': _now().isoformat(), 'details': deepcopy(details),
             'previous_sha256': ledger['events'][-1]['event_sha256'] if ledger['events'] else None}
    value['event_sha256'] = _hash(value)
    ledger['events'].append(value); ledger['revision'] = len(ledger['events'])


def _latest(ledger, job_id):
    return next(event for event in reversed(ledger['events']) if event['job_id'] == job_id)


def _budget(job):
    return _hash({key: job[key] for key in ('document_id', 'source_sha256', 'review_sha256', 'strategy')})


def _save(db, draft, ledger, name, actor, client, *, reserved=False):
    # Normal writers must leave room for every bounded pending terminal event
    # and an audited STOP. These metadata events never contain OCR/layout bytes.
    # The hard 2MB validator remains unchanged for all reserved operations.
    if not reserved and _encoded_size(ledger) > MAX_NORMAL_BYTES:
        _fail('document_reconciliation_byte_budget')
    _hash(ledger)
    draft.extracted_data = {**(draft.extracted_data or {}), KEY: deepcopy(ledger)}
    _load(draft, client); db.flush()
    packages.log_event_system(db, name, user_id=actor, client_id=client,
        meta_dict={'draft_id': draft.id, 'revision': ledger['revision'], 'ledger_sha256': _hash(ledger)})


def _context(db, draft, actor, *, lock_context=True):
    source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor, lock_sources=lock_context, lock_context=lock_context)
    client = (draft.extracted_data or {})['client_id']
    registry = reviews._response(draft, reviews._ledger(draft, client), source)
    return source, {'source_fingerprint': source['source_fingerprint'],
                    'registry_revision': registry['revision'], 'goods_revision': goods._ledger(draft, client)['revision']}, registry


def _context_of(response):
    return {key: response[key] for key in ('source_fingerprint', 'registry_revision', 'goods_revision')}


def _tasks(response):
    tasks = deepcopy(response['reconciliation']['tasks'])
    for doc in response['registry_documents']:
        if not doc['confirmed']:
            body = {'code': 'document_review_unconfirmed', 'subject_id': doc['logical_document_id'],
                    'fields': ['document_kind', 'number', 'issue_date'], 'candidate_ids': [],
                    'source_fingerprint': response['source_fingerprint']}
            tasks.append({'task_id': _hash(body), **body, 'status': 'needs_review', 'can_send': False})
    for warning in response['warnings']:
        body = {'code': warning['code'], 'subject_id': warning.get('logical_document_id', 'draft'),
                'fields': [], 'candidate_ids': sorted(warning.get('line_ids', [])),
                'source_fingerprint': response['source_fingerprint']}
        tasks.append({'task_id': _hash(body), **body, 'status': 'needs_review', 'can_send': False})
    unique = {task['task_id']: task for task in tasks}
    result = [unique[key] for key in sorted(unique)]
    if len(result) > MAX_TASKS:
        _fail('document_reconciliation_task_limit')
    return result


def _snapshot(response, actor):
    payload = {'context': {**_context_of(response), 'proposal_fingerprint': response['reconciliation']['proposal_fingerprint']},
               'tasks': _tasks(response)}
    return {'snapshot_id': _hash(payload), **payload, 'recorded_at': _now().isoformat(), 'actor_id': actor}


def _valid_layout(review, layout, source_sha):
    try:
        validate_layout(review, layout, source_sha256=source_sha)
        return True
    except (ValueError, TypeError, KeyError):
        return False


def _eligible(db, draft, docs, client, context, registry):
    from app.domain.document_register.reconciliation_layout import cached_layout, select_layout, needs_packing_crops, needs_cmr_header_crops, unallocated_crop_segments
    durable = load_current_layouts(db, draft, docs, client)
    result = []
    for doc in docs:
        if not (doc.filename or '').lower().endswith('.pdf'):
            continue
        if not any(row['confirmed'] and row['document_id'] == doc.id and row['document_kind'] in {'invoice', 'packing_list', 'cmr'}
                   for row in registry['documents']):
            continue
        try:
            review, ingest = preview._source(db, draft, doc, client, lock=True)
        except (ValueError, OSError):
            continue
        candidate = select_layout(review, doc.sha256, (ingest.extraction or {}).get('layout_v1'),
                                  durable.get(doc.id), cached_layout(doc.sha256, review['text']))
        segments = [row for row in registry['documents'] if row['document_id'] == doc.id]
        segments = unallocated_crop_segments(draft, client, doc.sha256, segments)
        needs_cmr = needs_cmr_header_crops(review, candidate, segments)
        if candidate is not None and not needs_packing_crops(review, candidate, segments) and not needs_cmr:
            continue
        job = {'job_id': str(uuid4()), 'draft_id': draft.id, 'client_id': client,
               'actor_id': None, 'document_id': doc.id, 'source_sha256': doc.sha256,
               'review_sha256': sha256(review['text'].encode('utf-8')).hexdigest(),
               'strategy': CMR_STRATEGY if needs_cmr else CROP_STRATEGY if candidate is not None else STRATEGY, **context}
        job['budget_key'] = _budget(job)
        result.append(job)
    return result


def _response(draft, ledger, context, receipt=None, *, replayed=False, changed=False, request_consumed=True,
              proposal_fingerprint=None, context_verified=True):
    snap = ledger['snapshots'][-1] if ledger['snapshots'] else None
    current = bool(context_verified and snap and all(snap['context'][key] == value for key, value in context.items()))
    tasks_current = bool(current and proposal_fingerprint is not None
                         and snap['context']['proposal_fingerprint'] == proposal_fingerprint)
    limits = []
    if len(ledger['events']) >= MAX_NORMAL_EVENTS:limits.append('events')
    if len(ledger['snapshots']) >= MAX_SNAPSHOTS:limits.append('snapshots')
    if len(ledger['requests']) >= MAX_REQUESTS:limits.append('requests')
    if _encoded_size(ledger) + CLAIM_BYTE_MARGIN > MAX_NORMAL_BYTES:limits.append('ledger_bytes')
    pending, _ = _pending(ledger)
    if len(ledger['events']) + pending + 3 > MAX_EVENTS:limits.append('terminal_reserve')
    jobs = []
    for job in ledger['jobs']:
        event = _latest(ledger, job['job_id'])
        available = False
        if (event['state'] == 'needs_review' and 'artifact' in event['details']
                and context_verified and all(job[key] == value for key, value in context.items())):
            try:
                artifacts.read(job, event['details']['artifact'])
                available = True
            except (OSError, ValueError, packages.DeclarationAttachmentConflictError):
                pass
        jobs.append({'job_id': job['job_id'], 'document_id': job['document_id'], 'state': event['state'],
            'reason': event['details'].get('reason'),
            'source_current': bool(context_verified and all(job[key] == value for key, value in context.items())),
            'attempt_count': sum(e['job_id'] == job['job_id'] and e['state'] == 'running' for e in ledger['events']),
            'max_additional_passes': 2, 'layout_available': available})
    return {'contract_version': 1, 'scope': 'document_reconciliation_jobs', 'draft_id': draft.id,
        'revision': ledger['revision'], 'enabled': ledger['enabled'],
        'worker_enabled': settings.D2_DOCUMENT_JOBS_ENABLED is True, **context,
        'proposal_fingerprint': proposal_fingerprint if proposal_fingerprint is not None else
                                snap['context']['proposal_fingerprint'] if snap else None,
        'snapshot_proposal_fingerprint': snap['context']['proposal_fingerprint'] if snap else None,
        'source_current': current, 'tasks_current': tasks_current,
        'history_limit_reached': bool(limits), 'history_limit_reasons': limits,
        'tasks': deepcopy(snap['tasks']) if snap else [], 'jobs': jobs,
        'history': [{'snapshot_id': row['snapshot_id'], **row['context'], 'recorded_at': row['recorded_at'],
                     'task_count': len(row['tasks'])} for row in ledger['snapshots']],
        'operation_receipt': deepcopy(receipt), 'replayed': replayed, 'request_consumed': request_consumed,
        'changed': changed, 'requires_review': True, 'can_send': False, 'ready_for_submission': False}


def inspect_jobs(draft_id, actor_id):
    # Compute outside a separate locked transaction: the reconciliation reader
    # owns its own source row locks and cannot be nested inside this session.
    from app.domain.document_register.reconciliation import inspect_reconciliation
    response = inspect_reconciliation(draft_id, actor_id)
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, _, client = packages._context(db, draft_id, actor_id, lock=False)
        _, context, _ = _context(db, draft, actor_id, lock_context=False)
        if context != _context_of(response):
            _fail('document_reconciliation_source_changed')
        return _response(draft, _load(draft, client), context,
                         proposal_fingerprint=response['reconciliation']['proposal_fingerprint'])


def _enable_limit(db, draft_id):
    if db.bind.dialect.name == 'postgresql':
        db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': ENABLE_LOCK})
    enabled = list(db.scalars(select(OrderDraft.id).where(OrderDraft.status == 'draft',
        _enabled_condition(db)).limit(MAX_ENABLED_DRAFTS + 1)))
    if draft_id not in enabled and len(enabled) >= MAX_ENABLED_DRAFTS:
        _fail('document_reconciliation_enabled_limit')


def _refresh_locked(db, draft, docs, client, ledger, response, actor, enabled, request=None):
    source, context, registry = _context(db, draft, actor)
    if context != _context_of(response):
        _fail('document_reconciliation_source_changed')
    snap = _snapshot(response, actor)
    old = ledger['snapshots'][-1] if ledger['snapshots'] else None
    eligible = None
    if old and old['snapshot_id'] == snap['snapshot_id'] and ledger['enabled'] is enabled:
        # A newly deployed bounded strategy may become eligible over the same
        # immutable source. Keep old budgets; do not mistake an unchanged task
        # snapshot for proof that every eligible strategy already has a job.
        eligible = _eligible(db, draft, docs, client, context, registry) if enabled and registry['source_current'] else []
        budgets = {job['budget_key'] for job in ledger['jobs']}
        if not any(job['budget_key'] not in budgets for job in eligible):
            canonical = next((r for r in reversed(ledger['requests']) if r['snapshot_id'] == snap['snapshot_id']
                              and r['enabled'] is enabled), None)
            return _response(draft, ledger, context, canonical, replayed=True, request_consumed=False,
                             proposal_fingerprint=response['reconciliation']['proposal_fingerprint'])
    if enabled and not ledger['enabled']:
        _enable_limit(db, draft.id)
    if not old or old['snapshot_id'] != snap['snapshot_id']:
        if len(ledger['snapshots']) >= MAX_SNAPSHOTS:
            _fail('document_reconciliation_snapshot_limit')
        ledger['snapshots'].append(snap)
    ledger['enabled'] = enabled; ledger['actor_id'] = actor
    snapshot_only = request is not None and request.get('mode') == 'snapshot_only'
    _event(ledger, None, 'refreshed' if snapshot_only else 'enabled' if enabled and not old else 'refreshed' if enabled else 'disabled',
           {'snapshot_id': snap['snapshot_id'], 'enabled': enabled, 'actor_id': actor})
    if enabled and registry['source_current']:
        for job in eligible if eligible is not None else _eligible(db, draft, docs, client, context, registry):
            if any(old_job['budget_key'] == job['budget_key'] for old_job in ledger['jobs']):
                continue
            if len(ledger['jobs']) >= MAX_JOBS:
                _fail('document_reconciliation_job_limit')
            job['actor_id'] = actor; job['binding_sha256'] = _hash(job)
            ledger['jobs'].append(job); _event(ledger, job['job_id'], 'queued', {'reason': 'missing_validated_geometry'})
    receipt = None
    if request is not None:
        if len(ledger['requests']) >= MAX_REQUESTS:
            _fail('document_reconciliation_request_limit')
        receipt = {'request_id': request['request_id'], 'intent_sha256': _hash({'draft_id': draft.id,
            'client_id': client, 'actor_id': actor, 'request': request}),
            'revision': ledger['revision'], 'snapshot_id': snap['snapshot_id'], 'enabled': enabled}
        receipt['receipt_sha256'] = _hash(receipt); ledger['requests'].append(receipt)
    # Recheck locked source data immediately before the one audit+business COMMIT.
    _, final, _ = _context(db, draft, actor)
    if final != context:
        _fail('document_reconciliation_source_changed')
    _save(db, draft, ledger, 'document_reconciliation_snapshot_saved' if snapshot_only else 'document_reconciliation_refreshed', actor, client)
    return _response(draft, ledger, context, receipt, changed=True,
                     proposal_fingerprint=response['reconciliation']['proposal_fingerprint'])


def _stop_locked(db, draft, client, ledger, actor, request):
    """An audited opt-out cannot require fresh OCR, new tasks or snapshot room."""
    snap = ledger['snapshots'][-1] if ledger['snapshots'] else None
    context = {key: snap['context'][key] if snap else request['expected_' + key]
               for key in ('source_fingerprint', 'registry_revision', 'goods_revision')}
    if not ledger['enabled']:
        canonical = next((row for row in reversed(ledger['requests']) if row['enabled'] is False), None)
        return _response(draft, ledger, context, canonical, replayed=True, request_consumed=False, context_verified=False)
    if ledger['revision'] != request['expected_revision']:
        _fail('document_reconciliation_revision_changed')
    if snap is None or len(ledger['requests']) >= MAX_REQUESTS + 1:
        _fail('document_reconciliation_history_limit')
    ledger['enabled'] = False; ledger['actor_id'] = actor
    _event(ledger, None, 'disabled', {'snapshot_id': snap['snapshot_id'], 'enabled': False,
                                    'actor_id': actor}, reserved=True)
    receipt = {'request_id': request['request_id'], 'intent_sha256': _hash({'draft_id': draft.id,
        'client_id': client, 'actor_id': actor, 'request': request}), 'revision': ledger['revision'],
        'snapshot_id': snap['snapshot_id'], 'enabled': False}
    receipt['receipt_sha256'] = _hash(receipt); ledger['requests'].append(receipt)
    _save(db, draft, ledger, 'document_reconciliation_disabled', actor, client, reserved=True)
    return _response(draft, ledger, context, receipt, changed=True, context_verified=False)


def refresh_jobs(draft_id, actor_id, payload):
    request = RefreshIn.model_validate(payload).model_dump(mode='json')
    snapshot_only = request['mode'] == 'snapshot_only'
    # Preserve exact pre-existing request intent hashes and uncertain replay.
    if not snapshot_only:
        request.pop('mode')
    # Authenticate/reconcile an uncertain prior COMMIT before source I/O.
    with packages.SessionLocal() as db:
        draft, _, client = packages._context(db, draft_id, actor_id)
        ledger = _load(draft, client)
        intent = _hash({'draft_id': draft_id, 'client_id': client, 'actor_id': actor_id, 'request': request})
        old = next((row for row in ledger['requests'] if row['request_id'] == request['request_id']), None)
        if old:
            if old['intent_sha256'] != intent:
                _fail('document_reconciliation_request_reused')
            # STOP replay must not depend on now-missing originals or a full
            # normal task history. Its stored snapshot is explicitly historical.
            if request['enabled'] is False and not snapshot_only:
                snap = ledger['snapshots'][-1]
                context = {key: snap['context'][key] for key in ('source_fingerprint', 'registry_revision', 'goods_revision')}
            else:
                _, context, _ = _context(db, draft, actor_id)
            return _response(draft, ledger, context, old, replayed=True, context_verified=request['enabled'] is True or snapshot_only)
        if snapshot_only and ledger['enabled'] is not False:
            _fail('document_reconciliation_snapshot_requires_automation_off')
        if request['enabled'] is False and not snapshot_only:
            return _stop_locked(db, draft, client, ledger, actor_id, request)
    from app.domain.document_register.reconciliation import inspect_reconciliation
    response = inspect_reconciliation(draft_id, actor_id)
    with packages.SessionLocal() as db:
        draft, docs, client = packages._context(db, draft_id, actor_id)
        ledger = _load(draft, client)
        if snapshot_only and ledger['enabled'] is not False:
            _fail('document_reconciliation_snapshot_requires_automation_off')
        old = next((row for row in ledger['requests'] if row['request_id'] == request['request_id']), None)
        if old:
            if old['intent_sha256'] != intent:
                _fail('document_reconciliation_request_reused')
            return _response(draft, ledger, _context_of(response), old, replayed=True)
        expected = {key: request['expected_' + key] for key in ('source_fingerprint', 'registry_revision', 'goods_revision')}
        if (_context_of(response) != expected or response['reconciliation']['proposal_fingerprint'] != request['expected_proposal_fingerprint']):
            _fail('document_reconciliation_source_changed')
        if ledger['revision'] != request['expected_revision']:
            _fail('document_reconciliation_revision_changed')
        return _refresh_locked(db, draft, docs, client, ledger, response, actor_id, request['enabled'], request)


def _live(db, job):
    draft, docs, client = packages._context(db, job['draft_id'], job['actor_id'])
    ledger = _load(draft, client)
    if client != job['client_id'] or not ledger['enabled']:
        _fail('document_reconciliation_disabled_or_owner_changed')
    _, context, registry = _context(db, draft, job['actor_id'])
    if not registry['source_current'] or any(job[key] != value for key, value in context.items()):
        _fail('document_reconciliation_source_changed')
    doc = next((doc for doc in docs if doc.id == job['document_id']), None)
    if doc is None or doc.sha256 != job['source_sha256'] or not any(row['confirmed'] and row['document_id'] == doc.id
        and row['document_kind'] in {'invoice', 'packing_list', 'cmr'} for row in registry['documents']):
        _fail('document_reconciliation_source_changed')
    review, ingest = preview._source(db, draft, doc, client, lock=True)
    if sha256(review['text'].encode()).hexdigest() != job['review_sha256']:
        _fail('document_reconciliation_source_changed')
    return draft, ledger, review, ingest


def load_current_layouts(db, draft, docs, client):
    """Validated inert sidecars only; never recursively invoke reconciliation."""
    if KEY not in (draft.extracted_data or {}):
        return {}
    ledger = _load(draft, client)
    layouts = {}
    for job in ledger['jobs']:
        event = _latest(ledger, job['job_id'])
        if event['state'] != 'needs_review' or 'artifact' not in event['details']:
            continue
        doc = next((doc for doc in docs if doc.id == job['document_id'] and doc.sha256 == job['source_sha256']), None)
        if doc is None:
            continue
        try:
            review, _ = preview._source(db, draft, doc, client)
            if sha256(review['text'].encode()).hexdigest() != job['review_sha256']:
                continue
            layout = artifacts.read(job, event['details']['artifact'])
            validate_layout(review, layout, source_sha256=doc.sha256)
            layouts[doc.id] = layout
        except (ValueError, OSError, packages.DeclarationAttachmentConflictError):
            # Corrupt/missing sidecars cannot become OCR facts or bypass original
            # source checks. The durable job remains visible for reconciliation.
            continue
    return layouts


def _enabled_condition(db):
    field = OrderDraft.extracted_data[KEY]['enabled']
    # PostgreSQL casts malformed JSON text to boolean with a query-wide error.
    # Text comparison is bounded and safe; _load then rejects any selected
    # string/forged ledger per draft without starving independent good work.
    return field.as_string() == 'true' if db.bind.dialect.name == 'postgresql' else field.as_boolean() == True


def _enabled_ids():
    with packages.SessionLocal() as db:
        ids = list(db.scalars(select(OrderDraft.id).where(OrderDraft.status == 'draft',
            _enabled_condition(db)).order_by(OrderDraft.id).limit(MAX_ENABLED_DRAFTS + 1)))
    if len(ids) > MAX_ENABLED_DRAFTS:
        _fail('document_reconciliation_enabled_limit')
    return ids


def _claim_window_open(deadline):
    return deadline is None or time.monotonic() < deadline


def _claim(identity, deadline=None):
    with packages.SessionLocal() as db:
        draft = db.scalar(select(OrderDraft).where(OrderDraft.id == identity).with_for_update(skip_locked=True))
        if draft is None:
            return None
        client = (draft.extracted_data or {}).get('client_id')
        ledger = _load(draft, client)
        if not ledger['enabled']:
            return None
        for job in ledger['jobs']:
            event = _latest(ledger, job['job_id'])
            if event['state'] == 'running' and datetime.fromisoformat(event['details']['lease_until']) <= _now():
                _event(ledger, job['job_id'], 'blocked', {'reason': 'lease_expired_manual_reconciliation_required'}, reserved=True)
                _save(db, draft, ledger, 'document_reconciliation_lease_expired', job['actor_id'], client, reserved=True)
                return {'job': job, 'expired': True}
            if event['state'] != 'queued' or event['details'].get('not_before', '') > _now().isoformat():
                continue
            pending, _ = _pending(ledger)
            byte_limit = _encoded_size(ledger) + CLAIM_BYTE_MARGIN > MAX_NORMAL_BYTES
            if (byte_limit or len(ledger['events']) + 1 > MAX_NORMAL_EVENTS
                    or len(ledger['events']) + pending + 3 > MAX_EVENTS):
                _event(ledger, job['job_id'], 'blocked', {'reason': 'history_byte_capacity_requires_operator'
                       if byte_limit else 'history_capacity_requires_operator'}, reserved=True)
                _save(db, draft, ledger, 'document_reconciliation_capacity_blocked', job['actor_id'], client, reserved=True)
                return {'job': job, 'expired': True}
            try:
                _live(db, job)
            except (packages.DeclarationAttachmentAccessError, packages.DeclarationAttachmentConflictError, ValueError, OSError):
                _event(ledger, job['job_id'], 'stale', {'reason': 'source_or_access_changed'}, reserved=True)
                _save(db, draft, ledger, 'document_reconciliation_job_stale', job['actor_id'], client, reserved=True)
                return {'job': job, 'expired': True}
            attempts = sum(e['job_id'] == job['job_id'] and e['state'] == 'running' for e in ledger['events'])
            if attempts >= 2:
                _fail('document_reconciliation_attempt_limit')
            # The established scheduler's max_seconds is a NEW CLAIM WINDOW,
            # not a cancellation deadline for already-started work. Source I/O
            # may consume the remaining window, so check immediately before the
            # claim event/COMMIT, after all ownership/CLEAN/source checks.
            if not _claim_window_open(deadline):
                return None
            token = str(uuid4())
            _event(ledger, job['job_id'], 'running', {'claim_token': token,
                'lease_until': (_now() + timedelta(seconds=240)).isoformat(), 'attempt': attempts + 1})
            _save(db, draft, ledger, 'document_reconciliation_job_claimed', job['actor_id'], client)
            return {'job': job, 'token': token, 'attempt': attempts + 1}
    return None


def _automatic_refresh(identity):
    with packages.SessionLocal() as db:
        draft = db.scalar(select(OrderDraft).where(OrderDraft.id == identity).with_for_update(skip_locked=True))
        if draft is None:
            return False
        ledger = _load(draft, (draft.extracted_data or {}).get('client_id'))
        if not ledger['enabled']:
            return False
        actor, revision = ledger['actor_id'], ledger['revision']
    from app.domain.document_register.reconciliation import inspect_reconciliation
    response = inspect_reconciliation(identity, actor)
    with packages.SessionLocal() as db:
        draft, docs, client = packages._context(db, identity, actor)
        ledger = _load(draft, client)
        if not ledger['enabled'] or ledger['revision'] != revision:
            return False
        result = _refresh_locked(db, draft, docs, client, ledger, response, actor, True)
        return result['changed']


def _extract(data):
    from app.domain.document_register.reconciliation_layout import _fallback_ocr_options
    from app.domain.drafts.text_extract import extract_clean_document
    options = _fallback_ocr_options()
    return extract_clean_document(data, 'source.pdf', 'application/pdf', **({'ocr_options': options} if options is not None else {}))


def _work(claim, deadline=None):
    # `deadline` is retained for existing private callers, but it closes only
    # the new-claim window. OCR remains subprocess-bounded to 60 seconds; a begun
    # job may finish afterward only under its original 240-second lease/token.
    job = claim['job']
    state, details, layout = 'needs_review', {'reason': 'ocr_no_usable_geometry'}, None
    try:
        with packages.SessionLocal() as db:
            _, _, review, ingest = _live(db, job)
            original = packages.verified_bytes(ingest)
        seed = (ingest.extraction or {}).get('layout_v1')
        if _valid_layout(review, seed, job['source_sha256']):
            from app.domain.drafts.text_extract import recheck_clean_layout
            from app.domain.document_register.reconciliation_layout import _fallback_ocr_options
            result = {'review': review, 'layout_v1': recheck_clean_layout(original, review, seed,
                       ocr_options=_fallback_ocr_options())}
        else:
            result = _extract(original)
        fresh = result.get('review')
        candidate = result.get('layout_v1')
        if type(fresh) is dict and fresh.get('text') != review['text']:
            details = {'reason': 'ocr_text_changed_requires_separate_review'}
        elif type(fresh) is dict and fresh.get('text') == review['text'] and _valid_layout(review, candidate, job['source_sha256']):
            artifacts.encode(candidate)
            layout = candidate
            details = {'reason': 'geometry_candidate_requires_human_review'}
        else:
            # Only established bounded worker failure/timeout markers can retry.
            # Native exception strings or arbitrary warning text never cross API.
            transient = result.get('method') == 'unavailable' and (
                result.get('failure_code') == 'document_worker_timeout' or any(
                type(w) is str and w.split(':', 1)[0] == 'pdf_timeout' for w in result.get('warnings', [])))
            if transient and claim['attempt'] < 2:
                state, details = 'queued', {'reason': 'bounded_ocr_retry',
                    'not_before': (_now() + timedelta(seconds=30)).isoformat()}
            elif transient:
                details = {'reason': 'bounded_ocr_attempts_exhausted'}
    except TimeoutError:
        if claim['attempt'] < 2:
            state, details = 'queued', {'reason': 'bounded_ocr_retry',
                'not_before': (_now() + timedelta(seconds=30)).isoformat()}
        else:
            details = {'reason': 'bounded_ocr_attempts_exhausted'}
    except packages.DeclarationAttachmentAccessError:
        state, details = 'blocked', {'reason': 'actor_or_owner_access_revoked'}
    except (packages.DeclarationAttachmentConflictError, ValueError, OSError):
        state, details = 'needs_review', {'reason': 'ocr_source_or_runtime_requires_review'}
    except Exception:
        state, details = 'needs_review', {'reason': 'ocr_runtime_failed_requires_review'}
    with packages.SessionLocal() as db:
        draft = db.scalar(select(OrderDraft).where(OrderDraft.id == job['draft_id']).with_for_update())
        if draft is None:
            return {'worked': True, 'state': 'stale'}
        ledger = _load(draft, job['client_id']); event = _latest(ledger, job['job_id'])
        if event['state'] != 'running' or event['details']['claim_token'] != claim['token']:
            return {'worked': True, 'state': event['state']}
        if datetime.fromisoformat(event['details']['lease_until']) <= _now():
            state, details, layout = 'blocked', {'reason': 'lease_expired_manual_reconciliation_required'}, None
        try:
            _live(db, job)
        except (packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentAccessError, ValueError, OSError):
            state, details, layout = 'stale', {'reason': 'source_access_or_opt_in_changed'}, None
        if layout is not None:
            try:
                used = sum(_latest(ledger, j['job_id'])['details'].get('artifact', {}).get('size_bytes', 0) for j in ledger['jobs'])
                if used + len(artifacts.encode(layout)) > MAX_ARTIFACT_TOTAL:
                    raise ValueError('artifact_budget')
                proof = artifacts.write(job, layout)
                artifacts.read(job, proof)
                _live(db, job)
                if datetime.fromisoformat(event['details']['lease_until']) <= _now():
                    raise ValueError('work_budget')
                details['artifact'] = proof
            except (OSError, ValueError, packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentAccessError):
                state, details = 'blocked', {'reason': 'geometry_artifact_not_published'}
        _event(ledger, job['job_id'], state, details, reserved=True)
        _save(db, draft, ledger, 'document_reconciliation_job_completed', job['actor_id'], job['client_id'], reserved=True)
    return {'worked': True, 'job_id': job['job_id'], 'state': state}


def run_one(deadline=None):
    from app.domain.document_register import automation_policy
    if not (automation_policy.automatic_allowed('discrepancy_draft')
            and automation_policy.automatic_allowed('document_proposal')):
        return {'worked': False, 'state': 'forbidden'}
    if settings.D2_DOCUMENT_JOBS_ENABLED is not True:
        return {'worked': False}
    deadline = deadline if deadline is not None else time.monotonic() + 180
    if not _claim_window_open(deadline):
        return {'worked': False}
    ids = _enabled_ids()
    for identity in ids:
        if not _claim_window_open(deadline):
            break
        try:
            claim = _claim(identity, deadline=deadline)
        except packages.DeclarationAttachmentError:
            # A corrupt/full opted-in draft needs operator reconciliation; it
            # cannot starve independent drafts. Transport/audit exceptions are
            # deliberately not hidden or reported as successfully processed.
            continue
        if claim:
            return {'worked': True} if claim.get('expired') else _work(claim, deadline)
    # Source/registry/goods changes and new durable geometry produce fresh task
    # snapshots automatically only for an already opted-in draft/active actor.
    for identity in ids:
        if not _claim_window_open(deadline):
            break
        try:
            if _automatic_refresh(identity):
                return {'worked': True, 'state': 'refreshed'}
        except (packages.DeclarationAttachmentError, ValueError, OSError):
            # Independent opted-in drafts continue; no access bypass or spin.
            continue
    return {'worked': False}
