"""Explicit answers linking missing-field tasks to already reviewed saved goods.

This ledger never writes goods, originals, OCR, shipment, Records or customs
status. Closing an internal task is not declaration approval or permission to
apply/send. Unsupported relationship/package questions remain visible TODO.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
import re
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods, preview, reviews, reconciliation, reconciliation_jobs as jobs
from app.domain.document_register.contracts import StrictContract, _uuid, _safe

KEY = '_document_reconciliation_answers_v1'
MAX_ANSWERS = 80
MAX_ENTRIES = 160
MAX_ANSWER_BYTES = 1_500_000
MAX_CLOSE_ENTRY_BYTES = 5_000
MAX_CHOICES_PER_TASK = 20
MAX_CHOICES_TOTAL = 200
MAX_CHOICE_BYTES = 1_000_000
MAX_RESPONSE_BYTES = 4_000_000
SUPPORTED_FIELDS = frozenset(goods.FIELDS | {'gross_weight'})
_SHA = re.compile(r'[0-9a-f]{64}\Z', re.ASCII)
_BINDING_KEYS = {'automation_revision', 'automation_snapshot_id', 'registry_revision', 'goods_revision',
                 'source_fingerprint', 'proposal_fingerprint', 'goods_receipt_sha256', 'task_sha256',
                 'logical_document_id', 'line_sha256'}


class AnswerIn(StrictContract):
    request_id: StrictStr
    expected_revision: StrictInt = Field(ge=0, le=MAX_ENTRIES)
    expected_automation_revision: StrictInt = Field(ge=0, le=jobs.MAX_EVENTS)
    expected_registry_revision: StrictInt = Field(ge=0, le=100)
    expected_goods_revision: StrictInt = Field(ge=0, le=20)
    expected_source_fingerprint: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    expected_proposal_fingerprint: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    task_id: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    line_id: StrictStr
    fields: Annotated[list[Annotated[StrictStr, Field(min_length=1, max_length=64)]], Field(max_length=20)]
    same_item_reviewed: StrictBool
    reason: StrictStr = Field(min_length=3, max_length=1000)
    action: Literal['answer', 'close'] = 'answer'
    _ids = field_validator('request_id', 'line_id')(_uuid)

    @field_validator('same_item_reviewed')
    @classmethod
    def explicit_identity(cls, value):
        if value is not True:
            raise ValueError('same_item_review_required')
        return value

    @field_validator('reason')
    @classmethod
    def valid_reason(cls, value):
        _safe(value)
        if value != value.strip():
            raise ValueError('answer_reason_invalid')
        return value

    @model_validator(mode='after')
    def valid_fields(self):
        if (len(set(self.fields)) != len(self.fields)
                or any(re.fullmatch(r'[a-z][a-z0-9_]{0,63}', field, re.ASCII) is None for field in self.fields)
                or (self.action == 'answer' and not self.fields)
                or (self.action == 'close' and self.fields)):
            raise ValueError('answer_fields_invalid')
        return self


def _fail(code):
    raise packages.DeclarationAttachmentConflictError(code)


def _hash(value):
    return reviews._bounded(value)


def _size(value):
    return len(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii'))


def _values(line, fields):
    result = {}
    for field in fields:
        value = line.get(field)
        if field not in SUPPORTED_FIELDS or value is None or value == '' or value == {} or value == []:
            raise ValueError('saved_goods_field_empty_or_unsupported')
        result[field] = {'source_field': field, 'value': deepcopy(value), 'value_sha256': _hash(value)}
    return result


def _intent(draft_id, client, actor, request):
    return _hash({'draft_id': draft_id, 'client_id': client, 'actor_id': actor, 'request': request})


def _context_key(binding):
    # Claim/lease bookkeeping alone does not alter the actual task snapshot.
    return {key: binding[key] for key in ('automation_snapshot_id', 'registry_revision', 'goods_revision',
        'source_fingerprint', 'proposal_fingerprint', 'goods_receipt_sha256')}


def _same_binding(left, right):
    return {key: value for key, value in left.items() if key != 'automation_revision'} == {
        key: value for key, value in right.items() if key != 'automation_revision'}


def _coverage(entries, task_id, line_id, binding):
    covered = {}
    for entry in entries:
        if (entry['request']['action'] == 'answer' and entry['request']['task_id'] == task_id
                and entry['request']['line_id'] == line_id and _same_binding(entry['binding'], binding)):
            for field, value in entry['values'].items():
                covered[field] = {'receipt_sha256': entry['receipt_sha256'], **deepcopy(value)}
    return covered


def _closed(entries, task_id, binding):
    return next((entry for entry in reversed(entries) if entry['request']['action'] == 'close'
        and entry['request']['task_id'] == task_id and _context_key(entry['binding']) == _context_key(binding)
        and entry['binding']['task_sha256'] == binding['task_sha256']), None)


def _summary(task, logical_id):
    return {key: deepcopy(task[key]) for key in ('task_id', 'subject_id', 'code', 'fields')} | {
        'logical_document_id': logical_id}


def _load(draft, client):
    value = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []}))
    try:
        _hash(value)
        if (type(value) is not dict or set(value) != {'version', 'revision', 'entries'}
                or type(value['version']) is not int or value['version'] != 1
                or type(value['revision']) is not int or type(value['entries']) is not list
                or value['revision'] != len(value['entries']) or not 0 <= value['revision'] <= MAX_ENTRIES):
            raise ValueError('ledger')
        if not value['entries']:
            return value
        source_goods = goods._ledger(draft, client)
        automation = jobs._load(draft, client)
        previous, ids, prior = None, set(), []
        answer_count = 0
        for revision, entry in enumerate(value['entries'], 1):
            keys = {'revision', 'draft_id', 'client_id', 'actor_id', 'recorded_at', 'request', 'binding',
                    'task', 'values', 'coverage', 'intent_sha256', 'previous_receipt_sha256', 'receipt_sha256'}
            if type(entry) is not dict or set(entry) != keys:
                raise ValueError('entry')
            request = AnswerIn.model_validate(entry['request']).model_dump(mode='json')
            binding = entry['binding']
            if (entry['request'] != request or type(entry['revision']) is not int or entry['revision'] != revision
                    or request['expected_revision'] != revision - 1
                    or type(entry['draft_id']) is not int or entry['draft_id'] != draft.id
                    or type(entry['client_id']) is not int or entry['client_id'] != client
                    or type(entry['actor_id']) is not int or entry['actor_id'] <= 0
                    or datetime.fromisoformat(entry['recorded_at']).utcoffset() is None
                    or request['request_id'] in ids or entry['previous_receipt_sha256'] != previous
                    or entry['intent_sha256'] != _intent(draft.id, client, entry['actor_id'], request)
                    or entry['receipt_sha256'] != _hash({key: item for key, item in entry.items() if key != 'receipt_sha256'})
                    or type(binding) is not dict or set(binding) != _BINDING_KEYS
                    or any(type(binding[key]) is not int for key in ('automation_revision', 'registry_revision', 'goods_revision'))
                    or any(type(binding[key]) is not str or not _SHA.fullmatch(binding[key]) for key in
                           ('automation_snapshot_id', 'source_fingerprint', 'proposal_fingerprint',
                            'goods_receipt_sha256', 'task_sha256', 'line_sha256'))
                    or _uuid(binding['logical_document_id']) != binding['logical_document_id']
                    or any(binding[key] != request['expected_' + key] for key in
                           ('automation_revision', 'registry_revision', 'goods_revision', 'source_fingerprint', 'proposal_fingerprint'))):
                raise ValueError('entry_binding')
            snap = next((snap for snap in automation['snapshots'] if snap['snapshot_id'] == binding['automation_snapshot_id']), None)
            original_goods = next((goods_entry for goods_entry in source_goods['entries']
                                   if goods_entry['receipt_sha256'] == binding['goods_receipt_sha256']), None)
            if snap is None or original_goods is None:
                raise ValueError('missing_history')
            task = next((task for task in snap['tasks'] if task['task_id'] == request['task_id']), None)
            line = next((line for line in original_goods['request']['lines'] if line['line_id'] == request['line_id']), None)
            if (task is None or line is None or task['code'] != 'goods_fields_need_review'
                    or entry['task'] != _summary(task, line['logical_document_id'])
                    or binding['logical_document_id'] != line['logical_document_id']
                    or binding['line_sha256'] != _hash(line) or binding['task_sha256'] != _hash(task)
                    or original_goods['revision'] != binding['goods_revision']
                    or original_goods['request']['expected_registry_revision'] != binding['registry_revision']
                    or original_goods['request']['expected_source_fingerprint'] != binding['source_fingerprint']
                    or any(snap['context'][key] != binding[key] for key in
                           ('registry_revision', 'goods_revision', 'source_fingerprint', 'proposal_fingerprint'))
                    or not any(event['job_id'] is None and event['details']['snapshot_id'] == snap['snapshot_id']
                               and event['sequence'] <= binding['automation_revision'] for event in automation['events'])):
                raise ValueError('history_binding')
            if request['action'] == 'answer':
                answer_count += 1
                if (not set(request['fields']) <= set(task['fields'])
                        or entry['values'] != _values(line, request['fields']) or entry['coverage'] != {}):
                    raise ValueError('answer_values')
                for old in prior:
                    if (old['request']['action'] == 'answer' and old['request']['line_id'] == request['line_id']
                            and _context_key(old['binding']) == _context_key(binding)
                            and old['task']['subject_id'] != task['subject_id']):
                        raise ValueError('line_reused')
                if _closed(prior, request['task_id'], binding):
                    raise ValueError('already_closed')
            else:
                covered = _coverage(prior, request['task_id'], request['line_id'], binding)
                expected = {field: covered[field]['receipt_sha256'] for field in task['fields'] if field in covered}
                if (not task['fields'] or set(expected) != set(task['fields'])
                        or entry['values'] != {} or entry['coverage'] != expected
                        or _closed(prior, request['task_id'], binding) is not None
                        or _size(entry) > MAX_CLOSE_ENTRY_BYTES):
                    raise ValueError('close_coverage')
            if answer_count > MAX_ANSWERS:
                raise ValueError('answer_limit')
            ids.add(request['request_id']); previous = entry['receipt_sha256']; prior.append(entry)
    except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
        _fail('document_reconciliation_answers_history_invalid')
    return value


def _observe(db, draft_id, actor, *, lock_context=True):
    response = reconciliation.inspect_reconciliation_in_session(db, draft_id, actor, lock_context=lock_context)
    draft, docs, client = packages._context(db, draft_id, actor, lock=lock_context)
    source, context, registry = jobs._context(db, draft, actor, lock_context=lock_context)
    if context != jobs._context_of(response):
        _fail('document_reconciliation_answers_context_changed')
    automation = jobs._load(draft, client)
    ledger_goods = goods._ledger(draft, client)
    saved = goods._response(draft, ledger_goods, registry, source)
    snap = automation['snapshots'][-1] if automation['snapshots'] else None
    proposal = response['reconciliation']['proposal_fingerprint']
    current = bool(snap and registry['source_current'] and saved['source_current']
        and snap['context'] == {**context, 'proposal_fingerprint': proposal})
    return {'draft': draft, 'docs': docs, 'client': client, 'response': response, 'automation': automation,
        'goods': ledger_goods, 'saved': saved, 'snapshot': snap, 'tasks_current': current,
        'context': {**context, 'automation_revision': automation['revision'],
                    'automation_snapshot_id': snap['snapshot_id'] if snap else None,
                    'proposal_fingerprint': proposal,
                    'goods_receipt_sha256': ledger_goods['entries'][-1]['receipt_sha256'] if ledger_goods['entries'] else None}}


def _candidate(state, task):
    if task['code'] != 'goods_fields_need_review':
        return None
    candidate = next((row for row in state['response']['reconciliation']['goods']
                      if row['invoice_line_id'] == task['subject_id']), None)
    if candidate is None:
        return None
    logical = candidate['logical_document_id']
    if not any(row['logical_document_id'] == logical and row['confirmed'] and row['document_kind'] == 'invoice'
               for row in state['response']['registry_documents']):
        return None
    actual = next((raw for raw in state['response']['reconciliation']['tasks'] if raw['task_id'] == task['task_id']), None)
    return candidate if actual is not None and _hash(actual) == _hash(task) else None


def _binding(state, task, line):
    return {**state['context'], 'task_sha256': _hash(task), 'logical_document_id': line['logical_document_id'],
            'line_sha256': _hash(line)}


def _line_used(entries, state, line, subject):
    return any(entry['request']['action'] == 'answer' and entry['request']['line_id'] == line['line_id']
        and _context_key(entry['binding']) == _context_key(state['context'])
        and entry['task']['subject_id'] != subject for entry in entries)


def _receipt(entry):
    return {key: entry[key] for key in ('revision', 'receipt_sha256')} | {
        'request_id': entry['request']['request_id'], 'action': entry['request']['action'],
        'task_id': entry['request']['task_id'], 'line_id': entry['request']['line_id']}


def _public(draft, ledger, state=None, *, entry=None, replayed=False, changed=False, consumed=True):
    tasks, active_entries = [], set()
    context = state['context'] if state else {'automation_revision': None, 'automation_snapshot_id': None,
        'registry_revision': None, 'goods_revision': None, 'source_fingerprint': None,
        'proposal_fingerprint': None, 'goods_receipt_sha256': None}
    current = bool(state and state['tasks_current'])
    limits = []
    if sum(item['request']['action'] == 'answer' for item in ledger['entries']) >= MAX_ANSWERS:limits.append('answers')
    if len(ledger['entries']) >= MAX_ENTRIES:limits.append('entries')
    if _size(ledger) >= MAX_ANSWER_BYTES:limits.append('bytes')
    choices_total, choices_bytes, byte_limit = 0, 0, False
    rows = state['saved']['lines'] if state else []
    line_hashes = {line['line_id']: _hash(line) for line in rows}
    current_entries = [item for item in ledger['entries'] if current
                       and _context_key(item['binding']) == _context_key(context)]
    prior_task_ids = {item['request']['task_id'] for item in current_entries}
    used_lines = {item['request']['line_id']: item['task']['subject_id'] for item in current_entries
                  if item['request']['action'] == 'answer'}
    task_rows = sorted(state['snapshot']['tasks'], key=lambda task: (task['task_id'] not in prior_task_ids, task['task_id'])) \
        if state and state['snapshot'] else []
    for task in task_rows:
        candidate = _candidate(state, task) if current else None
        supported = sorted(set(task['fields']) & SUPPORTED_FIELDS) if candidate else []
        unsupported = sorted(set(task['fields']) - SUPPORTED_FIELDS) if candidate else list(task['fields'])
        choices, resolutions, available_count = [], [], 0
        task_entries = [item for item in current_entries if item['request']['task_id'] == task['task_id']]
        task_sha = _hash(task)
        closed_entry = next((item for item in reversed(task_entries) if item['request']['action'] == 'close'), None)
        answered_lines = {item['request']['line_id'] for item in task_entries}
        matching_lines = [line for line in rows if candidate and line['logical_document_id'] == candidate['logical_document_id']]
        # A previously answered/closed line has priority over unrelated choices;
        # a normal preview cap must not hide the reserved explicit close path.
        matching_lines.sort(key=lambda line: (not (closed_entry and closed_entry['request']['line_id'] == line['line_id']),
                                              line['line_id'] not in answered_lines, line['line_id']))
        for line in matching_lines:
            binding = {**context, 'task_sha256': task_sha, 'logical_document_id': line['logical_document_id'],
                       'line_sha256': line_hashes[line['line_id']]}
            covered = _coverage(task_entries, task['task_id'], line['line_id'], binding)
            closed = _closed(task_entries, task['task_id'], binding)
            used = line['line_id'] in used_lines and used_lines[line['line_id']] != task['subject_id']
            available = [field for field in supported if line.get(field) not in (None, '', {}, [])]
            if not used:
                available_count += 1
                if len(choices) < MAX_CHOICES_PER_TASK and choices_total < MAX_CHOICES_TOTAL and not byte_limit:
                    choice = {'line_id': line['line_id'], 'logical_document_id': line['logical_document_id'],
                        'description': line['description'], 'available_fields': available,
                        'unavailable_fields': sorted(set(supported) - set(available)),
                        'values': {field: deepcopy(line[field]) for field in available}}
                    cost = _size(choice)
                    if choices_bytes + cost <= MAX_CHOICE_BYTES:
                        choices.append(choice); choices_total += 1; choices_bytes += cost
                    else:
                        byte_limit = True
            remaining = sorted(set(task['fields']) - set(covered))
            if covered or (closed and closed['request']['line_id'] == line['line_id']):
                resolutions.append({'line_id': line['line_id'], 'covered_fields': sorted(covered),
                    'remaining_fields': remaining, 'can_close': bool(covered and not remaining and not unsupported and not closed),
                    'closed_current': bool(closed and closed['request']['line_id'] == line['line_id']),
                    'field_answers': [{'field': field, **deepcopy(proof)} for field, proof in sorted(covered.items())]})
            for prior in task_entries:
                if _same_binding(prior['binding'], binding):
                    active_entries.add(prior['receipt_sha256'])
        closed_current = any(row['closed_current'] for row in resolutions)
        covered_any = any(row['covered_fields'] for row in resolutions)
        complete = any(row['can_close'] for row in resolutions)
        answerable = bool(current and candidate and supported and available_count and not closed_current)
        tasks.append({**{key: deepcopy(task[key]) for key in ('task_id', 'code', 'subject_id', 'fields')},
            'supported_fields': supported, 'unsupported_fields': unsupported,
            'answerable': answerable, 'can_answer': bool(answerable and choices and not limits),
            'unsupported_reason': 'task_snapshot_stale' if not current else 'unsupported_task_kind' if candidate is None
                else 'no_current_saved_line' if not available_count else 'line_choice_limit' if not choices else None,
            'line_choices': choices, 'available_line_count': available_count,
            'line_choices_truncated': available_count > len(choices),
            'resolutions': resolutions, 'closed_current': closed_current,
            'resolution_status': 'closed' if closed_current else 'answered' if complete else 'partial' if covered_any else 'todo'})
    result = {'contract_version': 1, 'scope': 'document_reconciliation_answers', 'draft_id': draft.id,
        'revision': ledger['revision'], **context, 'source_current': current, 'tasks_current': current,
        'tasks': tasks, 'history_limit_reached': bool(limits), 'history_limit_reasons': limits,
        'history': [{key: item[key] for key in ('revision', 'actor_id', 'recorded_at', 'receipt_sha256')}
            | {'action': item['request']['action'], 'task_id': item['request']['task_id'],
               'line_id': item['request']['line_id'], 'fields': item['request']['fields'],
               'current': item['receipt_sha256'] in active_entries} for item in ledger['entries']],
        'operation_receipt': _receipt(entry) if entry else None, 'replayed': replayed,
        'changed': changed, 'request_consumed': consumed, 'requires_review': True,
        'can_apply': False, 'can_send': False, 'ready_for_submission': False}
    if _size(result) > MAX_RESPONSE_BYTES:
        _fail('document_reconciliation_answers_response_limit')
    return result


def inspect_answers(draft_id, actor_id):
    with preview.readonly_session(draft_id, actor_id) as db:
        state = _observe(db, draft_id, actor_id, lock_context=False)
        return _public(state['draft'], _load(state['draft'], state['client']), state)


def record_answer(draft_id, actor_id, payload):
    request = AnswerIn.model_validate(payload).model_dump(mode='json')
    with packages.SessionLocal() as db:
        draft, _, client = packages._context(db, draft_id, actor_id)
        ledger = _load(draft, client)
        intent = _intent(draft_id, client, actor_id, request)
        old = next((item for item in ledger['entries'] if item['request']['request_id'] == request['request_id']), None)
        if old:
            if old['intent_sha256'] != intent:
                _fail('document_reconciliation_answer_request_reused')
            # Reconcile an uncertain COMMIT before any original/source I/O.
            return _public(draft, ledger, entry=old, replayed=True)
        state = _observe(db, draft_id, actor_id)
        context = state['context']
        if (not state['tasks_current'] or any(context[key] != request['expected_' + key] for key in
                ('automation_revision', 'registry_revision', 'goods_revision', 'source_fingerprint', 'proposal_fingerprint'))):
            _fail('document_reconciliation_answer_context_changed')
        if ledger['revision'] != request['expected_revision']:
            _fail('document_reconciliation_answer_revision_changed')
        task = next((task for task in state['snapshot']['tasks'] if task['task_id'] == request['task_id']), None)
        candidate = _candidate(state, task) if task else None
        if candidate is None:
            _fail('document_reconciliation_answer_task_unsupported')
        line = next((line for line in state['saved']['lines'] if line['line_id'] == request['line_id']), None)
        if line is None or line['logical_document_id'] != candidate['logical_document_id']:
            _fail('document_reconciliation_answer_line_mismatch')
        if _line_used(ledger['entries'], state, line, task['subject_id']):
            _fail('document_reconciliation_answer_line_already_linked')
        binding = _binding(state, task, line)
        closed = _closed(ledger['entries'], task['task_id'], binding)
        if closed:
            if request['action'] == 'close' and closed['request']['line_id'] == line['line_id']:
                return _public(state['draft'], ledger, state, entry=closed, replayed=True, consumed=False)
            _fail('document_reconciliation_answer_task_closed')
        if len(ledger['entries']) >= MAX_ENTRIES:
            _fail('document_reconciliation_answers_history_limit')
        values, covered = {}, {}
        if request['action'] == 'answer':
            if sum(item['request']['action'] == 'answer' for item in ledger['entries']) >= MAX_ANSWERS:
                _fail('document_reconciliation_answers_history_limit')
            if not set(request['fields']) <= set(task['fields']):
                _fail('document_reconciliation_answer_fields_invalid')
            values = _values(line, request['fields'])
        else:
            coverage = _coverage(ledger['entries'], task['task_id'], line['line_id'], binding)
            if (not task['fields'] or not set(task['fields']) <= SUPPORTED_FIELDS
                    or set(coverage) != set(task['fields'])):
                _fail('document_reconciliation_answer_coverage_incomplete')
            covered = {field: coverage[field]['receipt_sha256'] for field in task['fields']}
        entry = {'revision': ledger['revision'] + 1, 'draft_id': draft_id, 'client_id': client, 'actor_id': actor_id,
            'recorded_at': datetime.now(timezone.utc).isoformat(), 'request': request, 'binding': binding,
            'task': _summary(task, line['logical_document_id']), 'values': values, 'coverage': covered,
            'intent_sha256': intent, 'previous_receipt_sha256': ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None}
        entry['receipt_sha256'] = _hash(entry)
        if request['action'] == 'close' and _size(entry) > MAX_CLOSE_ENTRY_BYTES:
            _fail('document_reconciliation_answers_close_limit')
        updated = {'version': 1, 'revision': entry['revision'], 'entries': [*ledger['entries'], entry]}
        if request['action'] == 'answer' and _size(updated) > MAX_ANSWER_BYTES:
            _fail('document_reconciliation_answers_byte_limit')
        _hash(updated)
        # Same transaction/source locks; no nested SessionLocal reader. Recheck
        # proposal/layout availability as well as DB revisions before COMMIT.
        final = _observe(db, draft_id, actor_id)
        if (not final['tasks_current'] or final['context'] != context
                or _hash(_load(final['draft'], client)) != _hash(ledger)):
            _fail('document_reconciliation_answer_context_changed')
        final['draft'].extracted_data = {**(final['draft'].extracted_data or {}), KEY: updated}
        _load(final['draft'], client); db.flush()
        result = _public(final['draft'], updated, final, entry=entry, changed=True)
        packages.log_event_system(db, 'document_reconciliation_task_' + request['action'], user_id=actor_id,
            client_id=client, meta_dict={'draft_id': draft_id, 'revision': updated['revision'],
                'request_id': request['request_id'], 'task_id': request['task_id'],
                'receipt_sha256': entry['receipt_sha256']})
        return result
