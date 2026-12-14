"""Opt-in LT description sidecar. Originals and immutable goods-v1 stay untouched."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import re
import time
import unicodedata
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator
from sqlalchemy import select, text

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods, preview, reviews, automation_policy, controlled_wording
from app.domain.document_register.contracts import StrictContract, _uuid, _safe
from app.models import OrderDraft
from app.domain.document_register import description_operator_facts as operator_facts

KEY = '_document_goods_descriptions_v1'
POLICY = 'goods_description_lt_v1'
EVIDENCE_POLICY_VERSION = 5
MAX_LENGTH = 280
MAX_REQUESTS, MAX_EVENTS = 40, 200
MAX_ATTEMPTS = 3
DEFER_REASONS = frozenset({'local_runtime_busy', 'description_role_unavailable'})
SHA = Annotated[StrictStr, Field(pattern=r'^[0-9a-f]{64}$')]


class GenerateIn(StrictContract):
    request_id: StrictStr
    target_id: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    context_sha256: SHA
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    expected_registry_revision: Annotated[StrictInt, Field(ge=1)]
    expected_goods_revision: Annotated[StrictInt, Field(ge=1)]
    _id = field_validator('request_id')(_uuid)


class ClarifyIn(GenerateIn):
    wing_form: Literal['parts', 'whole']
    note: Annotated[StrictStr, Field(min_length=8, max_length=500)]
    source_reference: Annotated[StrictStr, Field(min_length=8, max_length=500)]
    reviewed: Literal[True]
    qualifier_disposition: Literal['omit_supplier_label'] | None = None

    @field_validator('qualifier_disposition', mode='before')
    @classmethod
    def explicit_disposition(cls, value):
        if value != 'omit_supplier_label':
            raise ValueError('operator_disposition_explicit')
        return value

    @field_validator('reviewed', mode='before')
    @classmethod
    def reviewed_bool(cls, value):
        if value is not True:
            raise ValueError('operator_review_required')
        return value

    @field_validator('note', 'source_reference')
    @classmethod
    def note_text(cls, value):
        if value != value.strip() or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value):
            raise ValueError('operator_review_text')
        _safe(value)
        return value


class ConfirmIn(GenerateIn):
    description_lt: Annotated[StrictStr, Field(min_length=1, max_length=MAX_LENGTH)]
    reviewed: StrictBool

    @field_validator('description_lt')
    @classmethod
    def description(cls, value):
        return checked_text(value)

    @field_validator('reviewed')
    @classmethod
    def review(cls, value):
        if value is not True:
            raise ValueError('description_review_required')
        return value


def checked_text(value, *, empty=False):
    if (type(value) is not str or len(value) > MAX_LENGTH
            or value != unicodedata.normalize('NFC', value)
            or value != value.strip() or (not value and not empty)
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 or (ord(c) & 0xffff) in (0xfffe, 0xffff) for c in value)):
        raise ValueError('description_text_invalid')
    _safe(value)
    return value


def _fail(code):
    raise packages.DeclarationAttachmentConflictError('document_descriptions_' + code)


def _now():
    return datetime.now(timezone.utc)


def _hash(value):
    return reviews._bounded(value)


def _load(draft, client):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'events': [], 'requests': []}))
    try:
        _hash(ledger)
        if (set(ledger) != {'version', 'revision', 'events', 'requests'} or type(ledger['version']) is not int
                or ledger['version'] != 1 or type(ledger['revision']) is not int
                or type(ledger['events']) is not list or type(ledger['requests']) is not list
                or ledger['revision'] != len(ledger['events']) or len(ledger['events']) > MAX_EVENTS
                or len(ledger['requests']) > MAX_REQUESTS):
            raise ValueError('ledger')
        previous, jobs, states = None, {}, {}
        for sequence, event in enumerate(ledger['events'], 1):
            if (set(event) != {'sequence', 'operation', 'target_id', 'context_sha256', 'actor_id', 'client_id',
                              'draft_id', 'recorded_at', 'payload', 'previous_receipt_sha256', 'receipt_sha256'}
                    or event['sequence'] != sequence or type(event['sequence']) is not int
                    or event['client_id'] != client or event['draft_id'] != draft.id
                    or type(event['actor_id']) is not int or event['actor_id'] <= 0
                    or type(event['target_id']) is not str or not 1 <= len(event['target_id']) <= 128
                    or re.fullmatch(r'[0-9a-f]{64}', event['context_sha256']) is None
                    or type(event['payload']) is not dict
                    or datetime.fromisoformat(event['recorded_at']).tzinfo is None
                    or event['previous_receipt_sha256'] != previous
                    or event['receipt_sha256'] != _hash({k: v for k, v in event.items() if k != 'receipt_sha256'})):
                raise ValueError('event')
            operation, payload = event['operation'], event['payload']
            if operation == 'queued':
                identity = payload['job_id']
                if identity in jobs or _uuid(identity) != identity:
                    raise ValueError('job')
                jobs[identity] = event; states[identity] = event
            elif operation == 'claimed':
                identity = payload['job_id']; before = states[identity]
                if (before['operation'] not in {'queued', 'deferred'}
                        or (before['operation'] == 'deferred' and before['payload']['retry_exhausted'])
                        or _uuid(payload['claim_token']) != payload['claim_token']
                        or datetime.fromisoformat(payload['lease_until']).tzinfo is None):
                    raise ValueError('claim')
                states[identity] = event
            elif operation in {'proposed', 'failed', 'stale', 'deferred'}:
                identity = payload['job_id']; before = states[identity]
                if (before['operation'] != 'claimed' or payload['claim_token'] != before['payload']['claim_token']
                        or event['target_id'] != jobs[identity]['target_id']
                        or event['context_sha256'] != jobs[identity]['context_sha256']):
                    raise ValueError('terminal')
                if operation == 'proposed':
                    _model_result(payload['result'])
                if operation == 'deferred':
                    attempts = sum(e['operation'] == 'claimed' and e['payload']['job_id'] == identity
                                   for e in ledger['events'][:sequence - 1])
                    retry_at = datetime.fromisoformat(payload['retry_at'])
                    if (set(payload) != {'job_id', 'claim_token', 'reason', 'attempt', 'retry_at', 'retry_exhausted'}
                            or payload['reason'] not in DEFER_REASONS or type(payload['attempt']) is not int
                            or payload['attempt'] != attempts or not 1 <= attempts <= MAX_ATTEMPTS
                            or type(payload['retry_exhausted']) is not bool
                            or payload['retry_exhausted'] != (attempts == MAX_ATTEMPTS or
                                sequence + 2 + _minimum_pending_events(states, except_job=identity) > MAX_EVENTS)
                            or retry_at.tzinfo is None):
                        raise ValueError('deferral')
                states[identity] = event
            elif operation == 'clarified':
                operator_facts.validate(payload, provenance=False)
            elif operation == 'confirmed':
                checked_text(payload['description_lt'])
                if 'operator_fact_review' in payload:
                    operator_facts.validate(payload['operator_fact_review'])
            else:
                raise ValueError('operation')
            previous = event['receipt_sha256']
        seen = set()
        for request in ledger['requests']:
            if (set(request) != {'request_id', 'operation', 'actor_id', 'request', 'intent_sha256', 'revision', 'receipt_sha256'}
                    or request['request_id'] in seen or _uuid(request['request_id']) != request['request_id']
                    or request['operation'] not in {'generate', 'confirm', 'clarify'}
                    or request['intent_sha256'] != _intent(draft.id, client, request['actor_id'], request['operation'], request['request'])
                    or type(request['revision']) is not int or not 1 <= request['revision'] <= ledger['revision']
                    or ledger['events'][request['revision'] - 1]['receipt_sha256'] != request['receipt_sha256']):
                raise ValueError('request')
            seen.add(request['request_id'])
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        _fail('history_invalid')
    return ledger


def _intent(draft, client, actor, operation, request):
    return _hash({'draft_id': draft, 'client_id': client, 'actor_id': actor, 'operation': operation, 'request': request})


def _event(ledger, draft, client, actor, operation, target, context, payload):
    if len(ledger['events']) >= MAX_EVENTS:
        _fail('history_limit')
    event = {'sequence': len(ledger['events']) + 1, 'operation': operation, 'target_id': target,
             'context_sha256': context, 'actor_id': actor, 'client_id': client, 'draft_id': draft,
             'recorded_at': _now().isoformat(), 'payload': deepcopy(payload),
             'previous_receipt_sha256': ledger['events'][-1]['receipt_sha256'] if ledger['events'] else None}
    event['receipt_sha256'] = _hash(event); ledger['events'].append(event); ledger['revision'] += 1
    return event


def _save(db, draft, ledger, actor, client, operation):
    _hash(ledger)
    draft.extracted_data = {**(draft.extracted_data or {}), KEY: deepcopy(ledger)}
    _load(draft, client); db.flush()
    packages.log_event_system(db, 'document_descriptions_' + operation, user_id=actor, client_id=client,
        meta_dict={'draft_id': draft.id, 'revision': ledger['revision'], 'receipt_sha256': ledger['events'][-1]['receipt_sha256']})


def _target_id(kind, identity):
    return kind + ':' + (identity if len(identity) < 120 else _hash(identity))


def _snapshot(db, draft, docs, actor, client, *, lock_context=True):
    source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor, lock_sources=lock_context, lock_context=lock_context)
    registry, _ = goods._registry(draft, client, source)
    ledger = goods._ledger(draft, client)
    state = goods._response(draft, ledger, registry, source)
    targets = []
    def add(kind, identity, lines, group=None):
        original = '; '.join(dict.fromkeys(line['description'] for line in lines))
        target = {'target_id': _target_id(kind, identity), 'target_kind': kind,
                  'line_ids': [line['line_id'] for line in lines], 'original_description': original}
        if group is not None:
            target['group_id'] = group['group_id']
        target['context_sha256'] = _hash({'draft_id': draft.id, 'client_id': client, 'target': target,
            'lines': lines, 'group': group, 'registry_revision': registry['revision'],
            'goods_revision': state['revision'], 'source_fingerprint': source['source_fingerprint'],
            'policy_version': POLICY, 'evidence_policy_version': EVIDENCE_POLICY_VERSION, 'terms_version': controlled_wording.TERMS_VERSION, 'renderer_version': controlled_wording.RENDERER_VERSION, 'max_length': MAX_LENGTH})
        targets.append(target)
    by_id = {line['line_id']: line for line in state['lines']}
    for line in state['lines']:
        add('line', line['line_id'], [line])
    for group in state['groups']:
        if not set(group['line_ids']) <= by_id.keys():
            _fail('group_changed')
        add('group', group['group_id'], [by_id[identity] for identity in group['line_ids']], group)
    description_ledger = _load(draft, client)
    for target in targets:
        target['base_context_sha256'] = target['context_sha256']
        clarification = next((event for event in reversed(description_ledger['events'])
            if event['operation'] == 'clarified' and event['target_id'] == target['target_id']), None)
        target['operator_fact_review'] = None
        if clarification:
            review = {**deepcopy(clarification['payload']), **{key: clarification[key]
                for key in ('actor_id','client_id','draft_id','recorded_at','receipt_sha256')}}
            current = (review['base_context_sha256'] == target['base_context_sha256']
                and review['source_fingerprint'] == source['source_fingerprint']
                and review['registry_revision'] == registry['revision']
                and review['goods_revision'] == state['revision'])
            target['operator_fact_review'] = {**operator_facts.validate(review, original=target['original_description'] if current else None), 'current': current}
            if current:
                target['context_sha256'] = _hash({'base_context_sha256': target['base_context_sha256'],
                    'operator_fact_receipt_sha256': review['receipt_sha256']})
        target['partial_preview_only'] = bool(controlled_wording.build_facts(target['original_description'], [])['issues']
                == ['unresolved_qualifier_not_classified']
            and not (target['operator_fact_review'] and target['operator_fact_review']['current']
                     and target['operator_fact_review'].get('qualifier_disposition') == 'omit_supplier_label'))
    return {'source': source, 'registry': registry, 'goods': state, 'targets': targets,
            'registry_revision': registry['revision'], 'goods_revision': state['revision'],
            'source_current': bool(state['source_current'] and registry['source_current'])}


def _latest_job_events(ledger):
    jobs = {event['payload']['job_id']: event for event in ledger['events'] if event['operation'] == 'queued'}
    states = {}
    for event in ledger['events']:
        if event['operation'] not in {'confirmed', 'clarified'}:
            states[event['payload']['job_id']] = event
    return jobs, states


def _pending(event):
    return event['operation'] in {'queued', 'claimed'} or (
        event['operation'] == 'deferred' and not event['payload']['retry_exhausted'])


def _minimum_pending_events(states, *, except_job):
    """Legacy jobs reserved one result pair, not all three automatic attempts."""
    return sum(1 if state['operation'] == 'claimed' else 2
               for identity, state in states.items() if identity != except_job and _pending(state))


def _worker_ready():
    from app.domain.document_register.description_ai import description_runtime_ready
    return description_runtime_ready() is True


def _reserved_events(ledger):
    """Keep enough room for every pending job's three claim/result pairs."""
    _, states = _latest_job_events(ledger)
    reserved = 0
    for identity, state in states.items():
        if not _pending(state):
            continue
        attempts = sum(e['operation'] == 'claimed' and e['payload']['job_id'] == identity
                       for e in ledger['events'])
        reserved += 2 * (MAX_ATTEMPTS - attempts) + int(state['operation'] == 'claimed')
    return reserved


def _response(draft, ledger, snapshot=None, receipt=None, *, replayed=False):
    snapshot = snapshot or {'targets': [], 'registry_revision': 0, 'goods_revision': 0, 'source_current': False}
    jobs, states = _latest_job_events(ledger); targets = []
    for target in snapshot['targets']:
        same = [event for event in ledger['events'] if event['target_id'] == target['target_id']]
        approved = next((event for event in reversed(same) if event['operation'] == 'confirmed'), None)
        proposal = next((event for event in reversed(same) if event['operation'] == 'proposed'), None)
        recent = next((event for event in reversed(same) if event['operation'] not in {'confirmed', 'clarified'}), None)
        def current(event):
            return bool(event and snapshot['source_current'] and event['context_sha256'] == target['context_sha256'])
        pending = any(job['target_id'] == target['target_id'] and current(job)
                      and _pending(states[identity]) for identity, job in jobs.items())
        deferred = recent if current(recent) and recent['operation'] == 'deferred' else None
        status = ('confirmed' if current(approved) else 'pending' if pending else
                  'deferred' if deferred else
                  'needs_review' if current(proposal) else 'failed' if current(recent) and recent['operation'] == 'failed'
                  else 'stale' if same else 'not_generated')
        if deferred and not current(approved):
            status = 'deferred'
        targets.append({**deepcopy(target), 'status': status, 'generation_pending': pending,
            'deferral': None if deferred is None else {key: deferred['payload'][key]
                for key in ('reason', 'attempt', 'retry_at', 'retry_exhausted')},
            'proposal': None if proposal is None else {**deepcopy(proposal['payload']['result']),
                'recorded_at': proposal['recorded_at'], 'current': current(proposal)},
            'approved': None if approved is None else {**deepcopy(approved['payload']),
                'actor_id': approved['actor_id'], 'recorded_at': approved['recorded_at'],
                'receipt_sha256': approved['receipt_sha256'], 'current': current(approved)}})
    from app.core.config import settings
    return {'contract_version': 1, 'scope': 'goods_description_lt', 'draft_id': draft.id,
            'revision': ledger['revision'], 'registry_revision': snapshot['registry_revision'],
            'goods_revision': snapshot['goods_revision'], 'max_length': MAX_LENGTH,
            'enabled': bool(ledger['requests']), 'worker_enabled': settings.D2_DOCUMENT_JOBS_ENABLED is True,
            'worker_ready': _worker_ready(),
            'source_current': snapshot['source_current'], 'targets': targets,
            'operation_receipt': None if receipt is None else {k: receipt[k] for k in ('request_id', 'revision', 'receipt_sha256')},
            'replayed': replayed, 'can_apply': False, 'ready_for_submission': False}


def inspect_descriptions(draft_id, actor_id):
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, docs, client = packages._context(db, draft_id, actor_id, lock=False)
        return _response(draft, _load(draft, client), _snapshot(db, draft, docs, actor_id, client, lock_context=False))



def _same_product_state_position(body, original):
    # Only expand the literal trailing abbreviation using otherwise identical
    # source wording. No OCR correction, SKU guessing or cross-product state.
    if not re.match(r'^\d{4,16}\s+', original):
        return -1 # no unambiguous literal SKU binding; leave review TODO
    short = re.search(r'\s+fro\s*$', original, re.IGNORECASE)
    if not short:
        return -1
    prefix = original[:short.start()].rstrip()
    if not prefix:
        return -1
    match = re.search(r'(?<![\w])' + re.escape(prefix) + r'\s+(?:frozen|chilled|fresh|fro)\b', body, re.IGNORECASE)
    return match.start() if match else -1


def _model_context(db, draft, docs, client, snapshot, target):
    if len(target['original_description']) > 2000:
        _fail('original_description_too_long')
    selected = {line['line_id']: line for line in snapshot['goods']['lines'] if line['line_id'] in target['line_ids']}
    registry = {row['logical_id']: row for row in snapshot['registry']['documents'] if row['confirmed']}
    pages, invoice_pages = set(), set()
    for line in selected.values():
        invoice = registry.get(line['logical_document_id'])
        if invoice:
            invoice_pages.add((invoice['document_id'], invoice['page_start']))
            pages.add((invoice['document_id'], invoice['page_start']))
        # Description support is a field role, not every page cited for an
        # item's code, origin or weights. Those independent facts stay bound in
        # the goods ledger; their unrelated table columns are not wording input.
        citation = line['field_provenance'].get('description')
        if citation is not None:
            pages.add((citation['document_id'], citation['page']))
    evidence, budget, cache = [], 1400, {}
    quality_pages = set()
    # A confirmed quality sheet may contain the complete wording omitted by INV
    # OCR. Add only a literal same-SKU/type/attributes/packing prefix match;
    # another product or a generic "frozen" heading cannot supply its state.
    searched = 0
    for row in registry.values():
        if row.get('document_kind') != 'quality_certificate':
            continue
        doc = next((doc for doc in docs if doc.id == row['document_id']), None)
        if doc is None:
            _fail('evidence_unavailable')
        if doc.id not in cache:
            cache[doc.id], _ = preview._source(db, draft, doc, client, lock=True)
        review = cache[doc.id]
        for page in review['pages']:
            if not row['page_start'] <= page['page'] <= row['page_end']:
                continue
            searched += 1
            if searched > 8:
                _fail('quality_evidence_search_limit')
            body = review['text'][page['start']:page['end']]
            if _same_product_state_position(body, target['original_description']) >= 0:
                quality_pages.add((doc.id, page['page']))
    pages.update(quality_pages)
    for document_id, page_number in sorted(pages, key=lambda pair: (0 if pair in invoice_pages else 1 if pair in quality_pages else 2, pair)):
        if len(evidence) >= 4 or budget <= 0:
            break
        doc = next((doc for doc in docs if doc.id == document_id), None)
        if doc is None:
            _fail('evidence_unavailable')
        if document_id not in cache:
            cache[document_id], _ = preview._source(db, draft, doc, client, lock=True)
        review = cache[document_id]
        page = next((page for page in review['pages'] if page['page'] == page_number), None)
        if not page:
            _fail('evidence_unavailable')
        body = review['text'][page['start']:page['end']]
        anchor = target['original_description'][:30]
        position = _same_product_state_position(body, target['original_description'])
        if position < 0:
            position = body.casefold().find(anchor.casefold())
        if position < 0:
            words = re.findall(r'[^\W\d_]{3,}', target['original_description'], flags=re.UNICODE)
            if words:
                position = body.casefold().find(words[0].casefold())
        start = max(0, position - 30) if position >= 0 else 0
        excerpt = body[start:start + min(450, budget)].strip()
        if not excerpt:
            continue
        evidence.append({'document_id': document_id, 'page': page_number, 'text': excerpt,
                         'source_sha256': review['source_sha256']}); budget -= len(excerpt)
    context = {'target_id': target['target_id'], 'original_description': target['original_description'],
            'max_length': MAX_LENGTH, 'evidence': evidence, 'policy_version': POLICY}
    review = target.get('operator_fact_review')
    if review and review['current']:
        context['operator_fact_review'] = operator_facts.validate({key: value for key, value in review.items() if key != 'current'}, original=target['original_description'])
    return context


def _write(draft_id, actor_id, payload, operation):
    dto = {'generate': GenerateIn, 'confirm': ConfirmIn, 'clarify': ClarifyIn}[operation].model_validate(payload)
    request = dto.model_dump(mode='json', exclude_unset=True); _hash(request)
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        draft, docs, client = packages._context(db, draft_id, actor_id)
        ledger = _load(draft, client); intent = _intent(draft_id, client, actor_id, operation, request)
        prior = next((row for row in ledger['requests'] if row['request_id'] == request['request_id']), None)
        if prior:
            if prior['intent_sha256'] != intent:
                _fail('request_reused')
            try:
                with db.begin_nested():
                    snapshot = _snapshot(db, draft, docs, actor_id, client)
            except (packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentValidationError):
                snapshot = None
            return _response(draft, ledger, snapshot, prior, replayed=True)
        if len(ledger['requests']) >= MAX_REQUESTS or len(ledger['events']) + _reserved_events(ledger) + 1 > MAX_EVENTS:
            _fail('history_limit')
        snapshot = _snapshot(db, draft, docs, actor_id, client)
        target = next((row for row in snapshot['targets'] if row['target_id'] == request['target_id']), None)
        if (not snapshot['source_current'] or target is None or target['context_sha256'] != request['context_sha256']
                or ledger['revision'] != request['expected_revision']
                or snapshot['registry_revision'] != request['expected_registry_revision']
                or snapshot['goods_revision'] != request['expected_goods_revision']):
            _fail('context_changed')
        if operation == 'clarify':
            if target['target_kind'] != 'line' or len(target['line_ids']) != 1:
                _fail('clarification_line_required')
            parsed, issues = controlled_wording._parse(target['original_description'])
            if (parsed['product'] not in {'chicken','turkey'} or parsed['cut'] != 'wings'
                    or issues not in ([], ['unresolved_qualifier_not_classified'])):
                _fail('clarification_source_unsupported')
            context = _model_context(db, draft, docs, client, snapshot, target)
            data = {key: request[key] for key in ('wing_form','note','source_reference')}
            data.update(base_context_sha256=target['base_context_sha256'],
                source_fingerprint=snapshot['source']['source_fingerprint'],
                registry_revision=snapshot['registry_revision'], goods_revision=snapshot['goods_revision'],
                source_references=[{key: item[key] for key in ('document_id','page','source_sha256')}
                                   for item in context['evidence']])
            if 'qualifier_disposition' in request:
                if issues != ['unresolved_qualifier_not_classified']:
                    _fail('qualifier_disposition_source_unsupported')
                data.update(qualifier_disposition=request['qualifier_disposition'],
                            qualifier_omission=operator_facts.literal_omission(target['original_description']))
            operator_facts.validate(data, provenance=False, original=target['original_description'])
            event = _event(ledger, draft_id, client, actor_id, 'clarified', target['target_id'], target['context_sha256'], data)
        elif operation == 'generate':
            from app.core.config import settings
            if settings.D2_DOCUMENT_JOBS_ENABLED is not True:
                _fail('worker_disabled')
            jobs, states = _latest_job_events(ledger)
            if any(job['target_id'] == target['target_id'] and _pending(states[identity]) for identity, job in jobs.items()):
                _fail('generation_pending')
            if len(ledger['events']) + _reserved_events(ledger) + 1 + 2 * MAX_ATTEMPTS > MAX_EVENTS:
                _fail('history_limit')
            data = {'job_id': str(uuid4()), 'context': _model_context(db, draft, docs, client, snapshot, target)}
            event = _event(ledger, draft_id, client, actor_id, 'queued', target['target_id'], target['context_sha256'], data)
        else:
            if target.get('partial_preview_only'):
                _fail('qualifier_unresolved')
            from app.services.ex_free_text import require_description_text
            require_description_text(request['description_lt'])
            confirmed = {'description_lt': request['description_lt']}
            review = target.get('operator_fact_review')
            if review and review['current'] and review.get('qualifier_disposition') == 'omit_supplier_label':
                confirmed['operator_fact_review'] = operator_facts.validate(
                    {key: value for key, value in review.items() if key != 'current'}, original=target['original_description'])
            event = _event(ledger, draft_id, client, actor_id, 'confirmed', target['target_id'], target['context_sha256'], confirmed)
        receipt = {'request_id': request['request_id'], 'operation': operation, 'actor_id': actor_id,
                   'request': request, 'intent_sha256': intent, 'revision': event['sequence'],
                   'receipt_sha256': event['receipt_sha256']}
        ledger['requests'].append(receipt)
        _save(db, draft, ledger, actor_id, client, operation)
        if operation == 'clarify':
            snapshot = _snapshot(db, draft, docs, actor_id, client)
        return _response(draft, ledger, snapshot, receipt)


def clarify_description(draft_id, actor_id, payload):
    return _write(draft_id, actor_id, payload, 'clarify')


def generate_description(draft_id, actor_id, payload):
    return _write(draft_id, actor_id, payload, 'generate')


def confirm_description(draft_id, actor_id, payload):
    return _write(draft_id, actor_id, payload, 'confirm')


def _model_result(result):
    if (type(result) is not dict or set(result) != {'description_lt', 'uncertainties', 'identity'}
            or type(result['uncertainties']) is not list or len(result['uncertainties']) > 6
            or any(type(text) is not str or not 1 <= len(text) <= 200 for text in result['uncertainties'])
            or type(result['identity']) is not dict or not result['identity']):
        raise ValueError('description_model_result_invalid')
    for warning in result['uncertainties']:
        _safe(warning)
        if any((ord(c) & 0xffff) in (0xfffe, 0xffff) for c in warning):
            raise ValueError('description_model_uncertainty_invalid')
    checked_text(result['description_lt'], empty=bool(result['uncertainties']))
    _hash(result)
    return deepcopy(result)


def _claim():
    with packages.SessionLocal() as db:
        ids = list(db.scalars(select(OrderDraft.id).where(OrderDraft.status == 'draft').order_by(OrderDraft.id)))
    for identity in ids:
        with packages.SessionLocal() as db:
            draft = db.scalar(select(OrderDraft).where(OrderDraft.id == identity).with_for_update(skip_locked=True))
            if draft is None or KEY not in (draft.extracted_data or {}):
                continue
            client = (draft.extracted_data or {}).get('client_id'); ledger = _load(draft, client)
            jobs, states = _latest_job_events(ledger)
            for job_id, job in jobs.items():
                latest = states[job_id]
                if latest['operation'] == 'claimed' and datetime.fromisoformat(latest['payload']['lease_until']) <= _now():
                    _event(ledger, draft.id, client, job['actor_id'], 'failed', job['target_id'], job['context_sha256'],
                           {'job_id': job_id, 'claim_token': latest['payload']['claim_token'], 'reason': 'lease_expired_manual_retry'})
                    _save(db, draft, ledger, job['actor_id'], client, 'expired')
                    return {'expired': True, 'job': job}
                if not _pending(latest) or latest['operation'] == 'claimed':
                    continue
                if latest['operation'] == 'deferred' and datetime.fromisoformat(latest['payload']['retry_at']) > _now():
                    continue
                token = str(uuid4())
                _event(ledger, draft.id, client, job['actor_id'], 'claimed', job['target_id'], job['context_sha256'],
                    {'job_id': job_id, 'claim_token': token, 'lease_until': (_now() + timedelta(seconds=240)).isoformat()})
                _save(db, draft, ledger, job['actor_id'], client, 'claimed')
                return {'job': job, 'token': token}
    return None


def run_one(*, model=None, deadline=None):
    # Reserve the shared resource BEFORE claiming a job. Waiting for the other
    # model must not consume the three existing deferred/model retry attempts.
    if (model is not None or not automation_policy.automatic_allowed('description_proposal')
            or deadline is not None and time.monotonic() >= deadline or not _worker_ready()):
        return _run_one(model=model, deadline=deadline)
    from app.domain.document_register.model_queue import shared_model_slot
    from app.domain.document_register.local_ai_runtime import LocalRuntimeBusyError, LocalRuntimeRoleConfigError, runtime_from_environment, _guard_available_memory
    try:
        with shared_model_slot():
            _guard_available_memory(runtime_from_environment('goods_description'))
            return _run_one(model=model, deadline=deadline)
    except LocalRuntimeBusyError:
        return {'worked': False, 'state': 'waiting_for_model'}
    except LocalRuntimeRoleConfigError:
        return {'worked': False, 'state': 'deferred', 'reason': 'description_role_unavailable'}


def _run_one(*, model=None, deadline=None):
    if not automation_policy.automatic_allowed('description_proposal'):
        return {'worked': False, 'state': 'forbidden'}
    if deadline is not None and time.monotonic() >= deadline:
        return {'worked': False}
    if model is None and not _worker_ready():
        return {'worked': False, 'state': 'deferred', 'reason': 'description_role_unavailable'}
    claim = _claim()
    if claim is None:
        return {'worked': False}
    if claim.get('expired'):
        return {'worked': True, 'state': 'failed'}
    job, token = claim['job'], claim['token']; job_id = job['payload']['job_id']
    result, state, deferred_reason = None, 'failed', None
    from app.domain.document_register.local_ai_runtime import LocalRuntimeBusyError, LocalRuntimeRoleConfigError
    try:
        with packages.SessionLocal() as db:
            draft, docs, client = packages._context(db, job['draft_id'], job['actor_id'])
            snapshot = _snapshot(db, draft, docs, job['actor_id'], client)
            target = next((target for target in snapshot['targets'] if target['target_id'] == job['target_id']), None)
            if not target or not snapshot['source_current'] or target['context_sha256'] != job['context_sha256']:
                _fail('context_changed')
        # All DB sessions and row locks are released before any model execution.
        if model is None:
            from app.domain.document_register.description_ai import run_description_model
            model = run_description_model
        result = _model_result(model(deepcopy(job['payload']['context'])))
        state = 'proposed'
    except packages.DeclarationAttachmentConflictError:
        state = 'stale'
    except LocalRuntimeBusyError:
        state, deferred_reason = 'deferred', 'local_runtime_busy'
    except LocalRuntimeRoleConfigError:
        state, deferred_reason = 'deferred', 'description_role_unavailable'
    except Exception:
        # Provider text / OCR / credentials never enter the error log or ledger.
        state = 'failed'
    with packages.SessionLocal() as db:
        draft = db.scalar(select(OrderDraft).where(OrderDraft.id == job['draft_id']).with_for_update())
        if draft is None:
            return {'worked': True, 'state': 'stale'}
        ledger = _load(draft, job['client_id']); _, states = _latest_job_events(ledger)
        current = states[job_id]
        if current['operation'] != 'claimed' or current['payload']['claim_token'] != token:
            return {'worked': True, 'state': 'stale'}
        try:
            owned, docs, client = packages._context(db, job['draft_id'], job['actor_id'])
            snapshot = _snapshot(db, owned, docs, job['actor_id'], client)
            target = next((target for target in snapshot['targets'] if target['target_id'] == job['target_id']), None)
            if not target or not snapshot['source_current'] or target['context_sha256'] != job['context_sha256']:
                state = 'stale'
        except (packages.DeclarationAttachmentAccessError, packages.DeclarationAttachmentNotFoundError,
                packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentValidationError):
            state = 'stale'
        data = {'job_id': job_id, 'claim_token': token}
        if state == 'proposed':
            data['result'] = result
        elif state == 'deferred':
            attempts = sum(e['operation'] == 'claimed' and e['payload']['job_id'] == job_id
                           for e in ledger['events'])
            exhausted = (attempts >= MAX_ATTEMPTS or len(ledger['events']) + 3 +
                         _minimum_pending_events(states, except_job=job_id) > MAX_EVENTS)
            data.update(reason=deferred_reason, attempt=attempts, retry_exhausted=exhausted,
                        retry_at=(_now() + timedelta(seconds=min(300, 30 * 2 ** (attempts - 1)))).isoformat())
        else:
            data['reason'] = 'source_changed' if state == 'stale' else 'model_or_validation_failed'
        _event(ledger, draft.id, job['client_id'], job['actor_id'], state, job['target_id'], job['context_sha256'], data)
        _save(db, draft, ledger, job['actor_id'], job['client_id'], state)
    return {'worked': True, 'state': state, 'job_id': job_id}


def augment_proposal(db, draft, docs, client, actor, proposal):
    ledger = _load(draft, client)
    if not ledger['requests']:
        return proposal
    snapshot = _snapshot(db, draft, docs, actor, client)
    state = _response(draft, ledger, snapshot)
    if not snapshot['source_current']:
        _fail('context_changed')
    targets = {target['target_id']: target for target in state['targets']}
    shipment = next(child for child in proposal['declaration']['children'] if child['tag'] == 'GoodsShipment')
    items = [child for child in shipment['children'] if child['tag'] == 'GoodsItem']
    if len(items) != len(proposal['register_goods']):
        _fail('proposal_items_changed')
    bindings = []
    for item, row in zip(items, proposal['register_goods']):
        target_id = _target_id('group', row['group_id']) if row.get('group_id') else _target_id('line', row['line_id'])
        target = targets.get(target_id)
        if not target or target.get('partial_preview_only') or target['status'] != 'confirmed' or not target['approved']['current']:
            _fail('approval_required')
        description = checked_text(target['approved']['description_lt'])
        leaf = next(child for child in item['children'] if child['tag'] == 'descriptionOfGoods')
        leaf['text'] = description
        for field in row['applied_fields']:
            if field['field'] == 'description':
                field['value'] = description
        binding = {'target_id': target_id, 'context_sha256': target['context_sha256'],
                   'receipt_sha256': target['approved']['receipt_sha256'], 'actor_id': target['approved']['actor_id'],
                   'recorded_at': target['approved']['recorded_at'], 'max_length': MAX_LENGTH}
        row['description_review'] = deepcopy(binding); bindings.append(binding)
    from app.services.customs_forms import inspect
    proposal['inspection'] = inspect(proposal['profile_id'], proposal['declaration'])
    proposal['description_reviews'] = {'policy_version': POLICY, 'bindings': bindings}
    return proposal
