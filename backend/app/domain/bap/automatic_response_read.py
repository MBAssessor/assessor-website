"""Opt-in TEST response reads. No submit, ticket cache or independent service.

The BAP row serializes consent, claims and helper jobs. Each HTTP step has a
durable claim before releasing its lock; revocation prevents subsequent claims,
not completion/persistence of a step already claimed.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import os
import time
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy import select, text, table, column, Integer, DateTime, String, Boolean, and_, or_
from sqlalchemy.orm import joinedload

from app.core.config import settings
from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.order_submission import OrderSubmission
from app.models.user import User
from app.services.audit import log_event, log_event_system

KEY = 'automatic_response_read_v1'
LOCK_KEY = 2026102007
NAMESPACE = uuid.UUID('a544bf9c-a595-4a92-98ce-237e356dc2f1')
BATCH = 50
# Discovery fairness only; per-document progress remains durable in the BAP row.
_scan_after = 0


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    expected_revision: StrictInt = Field(ge=0)
    enabled: StrictBool
    interval_seconds: StrictInt = Field(ge=60, le=3600)


class ReadStopped(HTTPException):
    def __init__(self, reason):
        super().__init__(409, reason)


def stamp(value=None):
    return datetime.fromtimestamp(time.time() if value is None else value, timezone.utc).isoformat()


def runtime_enabled():
    return bool(settings.BAP_AUTOMATIC_RESPONSE_READ_ENABLED
                and os.getenv('BAP_TEST_LOGIN_ENABLED') == '1'
                and os.getenv('BAP_RECORD_TEST_ENABLED') == '1')


def prefs(row):
    return deepcopy((row.generation_meta_json or {}).get(KEY) or {
        'revision': 0, 'enabled': False, 'interval_seconds': 300,
        'sequence': 0, 'status': 'DISABLED', 'consecutive_failures': 0})


def save(row, value):
    row.generation_meta_json = {**(row.generation_meta_json or {}), KEY: deepcopy(value)}


def actor(db, uid):
    return db.execute(select(User).options(joinedload(User.role)).where(User.id == uid)
                      .execution_options(populate_existing=True)).scalar_one_or_none()


def scoped(db, user, rid, lock=False):
    query = select(BapUserCertRequest).where(BapUserCertRequest.id == rid,
        BapUserCertRequest.client_id == user.client_id, BapUserCertRequest.archived_at.is_(None))
    if lock:
        query = query.with_for_update()
    row = db.execute(query.execution_options(populate_existing=True)).scalar_one_or_none()
    current = actor(db, user.id)
    if row is None:
        raise HTTPException(404, 'BAP_REQUEST_NOT_FOUND')
    if not current or not current.is_active or current.client_id != row.client_id or not current.role or current.role.name not in {'admin', 'manager'}:
        raise HTTPException(403, 'ACTOR_SCOPE_CHANGED')
    p = prefs(row)
    # A former owner can always turn their own consent off; a different staff
    # user cannot take over an existing consent or read its history.
    owner = p.get('actor_user_id') or ((row.generation_meta_json or {}).get('signer_helper') or {}).get('user_id') or row.created_by_user_id
    if owner != user.id:
        raise HTTPException(403, 'AUTOMATIC_READ_ACTOR_REQUIRED')
    return row


def certificate_window(row):
    values = {}
    for line in str((row.crt_parse_meta_json or {}).get('openssl_details', '')).splitlines():
        name, sep, value = line.partition('=')
        if sep and name in {'notBefore', 'notAfter'}:
            try:
                values[name] = datetime.strptime(value.strip(), '%b %d %H:%M:%S %Y GMT').replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                return None
    if set(values) != {'notBefore', 'notAfter'}:
        return None
    return values


def identity(row, uid, clock=None):
    clock = time.time() if clock is None else clock
    m = row.generation_meta_json or {}
    h, crt = m.get('signer_helper') or {}, row.crt_parse_meta_json or {}
    if m.get('environment') != 'test' or not m.get('rin') or not m.get('represented_eori'):
        raise ReadStopped('IDENTITY_CHANGED')
    if h.get('user_id') != uid or not h.get('session_hash'):
        raise ReadStopped('HELPER_PAIRING_CHANGED')
    if h.get('expires_at', 0) <= clock:
        raise ReadStopped('HELPER_PAIRING_EXPIRED')
    thumb = crt.get('thumbprint_sha1')
    window = certificate_window(row)
    if not window or not window['notBefore'] <= clock < window['notAfter'] or not isinstance(thumb, str) or len(thumb) != 40 or h.get('thumbprint') != thumb:
        raise ReadStopped('CERTIFICATE_INVALID')
    return {'actor_user_id': uid, 'client_id': row.client_id, 'bap_request_id': row.id,
            'pairing_generation': hashlib.sha256(h['session_hash'].encode()).hexdigest(),
            'thumbprint': thumb, 'certificate_window': window,
            'rin_sha256': hashlib.sha256(m['rin'].encode()).hexdigest(),
            'eori': m['represented_eori'],
            'expires_at': min(h['expires_at'], window['notAfter'])}


def reason(db, row, p, *, online=True, require_runtime=True):
    if not p.get('enabled'):
        return 'USER_DISABLED'
    if require_runtime and not runtime_enabled():
        return 'RUNTIME_DISABLED'
    u = actor(db, p.get('actor_user_id'))
    if not u or not u.is_active or u.client_id != row.client_id or not u.role or u.role.name not in {'admin', 'manager'}:
        return 'ACTOR_SCOPE_CHANGED'
    try:
        current = identity(row, u.id)
    except ReadStopped as exc:
        return exc.detail
    current['actor_role'] = {'id': u.role.id, 'name': u.role.name}
    if current != p.get('authorization'):
        return 'AUTHORIZATION_CHANGED'
    if p.get('status') in {'PAUSED', 'REQUIRES_CONFIRMATION', 'REVOKED'}:
        return p.get('reason') or 'AUTHORIZATION_CHANGED'
    if online and time.time() - ((row.generation_meta_json or {}).get('signer_helper') or {}).get('last_seen', 0) >= 45:
        return 'HELPER_OFFLINE'
    return None


def audit(db, row, p, action, facts=None, request=None):
    args = dict(db=db, event_type='bap_automatic_read.' + action,
                client_id=row.client_id, user_id=p.get('actor_user_id'),
                meta_dict={'bap_request_id': row.id, **(facts or {})})
    try:
        if request is None:
            log_event_system(**args)
        else:
            log_event(request=request, **args)
    except Exception:
        db.rollback()
        raise


def notification(p, code, *, level='warning'):
    texts = {'USER_DISABLED': 'Automatinis tikrinimas išjungtas.',
             'SETTINGS_CHANGED': 'Automatinio tikrinimo nustatymai išsaugoti.',
             'NO_ELIGIBLE_DOCUMENTS': 'Laukiančių tinkamų dokumentų nėra.',
             'READ_FINISHED': 'Muitinės atsakymo patikrinimas baigtas.'}
    p['notification'] = {'id': str(uuid.uuid4()), 'at': stamp(), 'level': level,
        'message': texts.get(code, 'Automatinis tikrinimas sustabdytas. Patikrinkite pagalbininką ir patvirtinkite nustatymus.')}


def public(db, row):
    p = prefs(row)
    why = reason(db, row, p)
    state = p.get('status', 'DISABLED')
    if not p.get('enabled'):
        state, why = 'DISABLED', 'USER_DISABLED'
    elif why and why != 'RUNTIME_DISABLED':
        state = 'REQUIRES_CONFIRMATION' if why in {'HELPER_OFFLINE', 'SIGN_FAILED', 'CERT_UNAVAILABLE', 'AUTHENTICATION_FAILED', 'LOGIN_INITIATION_FAILED'} else 'REVOKED'
        if p.get('status') == 'PAUSED':
            state = 'PAUSED'
    c = (row.generation_meta_json or {}).get('test_login_challenge') or {}
    inflight = None
    if c.get('automatic') and c.get('phase') in {'INITIATING', 'SIGNING', 'CONFIRMING'}:
        inflight = {'submission_id': c.get('submission_id'), 'read_intent_ref': c.get('read_intent_ref'),
                    'phase': c.get('phase'), 'origin': 'automatic'}
        if not why:
            state = 'READING'
    history = public_history(db, row, p)
    latest = history[0] if history else None
    note = p.get('notification')
    if latest and latest.get('error') and latest.get('state') == 'DOCUMENT_REJECTED':
        note = {'id': latest.get('read_intent_ref') or f'legacy-{latest["submission_id"]}',
                'at': latest.get('checked_at_utc'), 'level': 'error', 'message': latest['error']}
    return dict(revision=p['revision'], enabled=bool(p['enabled']), interval_seconds=p['interval_seconds'],
        runtime_enabled=runtime_enabled(), authorization_expires_at=stamp(p['authorization']['expires_at']) if p.get('authorization') else None,
        status=state, reason=why or p.get('reason'), next_check_at=p.get('next_check_at'),
        last_attempt_at=p.get('last_attempt_at'),
        last_network_check_at=max([x for x in [p.get('last_network_check_at'),
            *[item.get('last_network_check_at') for item in history]] if x], default=None),
        consecutive_failures=p.get('consecutive_failures', 0), inflight=inflight,
        latest_read=latest, notification=note, recent_checks=history, cycle=public_cycle(p.get('cycle')))


def get_settings(db, user, bap_id):
    return public(db, scoped(db, user, bap_id))


def put_settings(db, request, user, bap_id, payload):
    row = scoped(db, user, bap_id, True)
    p = prefs(row)
    if p['revision'] != payload.expected_revision:
        raise HTTPException(409, 'AUTOMATIC_READ_REVISION_CONFLICT')
    before = {k: p[k] for k in ('revision', 'enabled', 'interval_seconds')}
    authorization = identity(row, user.id) if payload.enabled else p.get('authorization')
    if payload.enabled:
        current = actor(db, user.id)
        authorization['actor_role'] = {'id': current.role.id, 'name': current.role.name}
    p.update(revision=p['revision'] + 1, enabled=payload.enabled,
             interval_seconds=payload.interval_seconds, actor_user_id=user.id,
             authorization=authorization, status='WAITING' if payload.enabled else 'DISABLED',
             reason=None if payload.enabled else 'USER_DISABLED', consecutive_failures=0,
             next_check_at=stamp() if payload.enabled else None)
    stop_cycle(p, 'CANCELLED')
    save(row, p)
    c = deepcopy((row.generation_meta_json or {}).get('test_login_challenge') or {})
    if c.get('automatic') and c.get('phase') == 'SIGNING':
        # No HTTP is active in SIGNING. Cancel the local helper work in the
        # same transaction as consent revision and its before/after audit.
        c['phase'] = 'CANCELLED'
        j = (row.generation_meta_json or {}).get('signer_job') or {}
        row.generation_meta_json = {**row.generation_meta_json, 'test_login_challenge': c,
            'signer_job': {**{k:v for k,v in j.items() if k != 'ticket'}, 'status':'cancelled'}}
    # INITIATING/CONFIRMING retain ownership: a claimed HTTP result must still
    # commit. Revision mismatch invalidates every subsequent step/claim.
    notification(p, 'SETTINGS_CHANGED' if payload.enabled else 'USER_DISABLED', level='info')
    save(row, p)
    audit(db, row, p, 'settings_changed', {'before': before,
        'after': {k: p[k] for k in before}}, request)
    return public(db, row)


def nonce(row, p, sid, sequence):
    return str(uuid.uuid5(NAMESPACE, f'{row.id}:{p["revision"]}:{p["authorization"]["pairing_generation"]}:{sid}:{sequence}'))


def bind(context, bap, row, state, reservation):
    p = prefs(bap)
    why = reason(context.db, bap, p)
    if why:
        raise ReadStopped(why)
    seq = p.get('sequence', 0) + 1
    cycle = p.get('cycle') or {}
    index = cycle.get('next_index', 0)
    if (cycle.get('status') != 'ACTIVE' or cycle.get('revision') != p['revision']
            or cycle.get('active_sequence') is not None or index >= len(cycle.get('targets', []))):
        raise ReadStopped('AUTOMATIC_READ_CYCLE_CONFLICT')
    target = cycle['targets'][index]
    if (reservation != {'sequence': seq, 'revision': p['revision'],
                        'nonce': nonce(bap, p, row.id, seq), 'cycle_id':cycle['id'], 'index':index}
            or target['sid'] != row.id or target['binding_sha256'] != state['binding_sha256']
            or target['doc_id'] != state.get('doc_id')):
        raise ReadStopped('AUTOMATIC_READ_SEQUENCE_CONFLICT')
    cycle.update(active_sequence=seq, active_index=index, active_submission_id=row.id, next_index=index+1)
    p.update(sequence=seq, last_attempt_at=stamp(), status='READING', reason=None, next_check_at=None)
    save(bap, p)
    return {'sequence': seq, 'revision': p['revision'], 'cycle_id':cycle['id'], 'index':index,
            'authorization': deepcopy(p['authorization'])}


def authorize_step(context, action):
    try:
        bap, row, state = context.locked()
    except HTTPException as exc:
        if exc.detail not in {'BAP_TEST_IDENTITY_CHANGED','BAP_TEST_IDENTITY_REQUIRED','BAP_ONE_XML_BINDING_MISMATCH'}:
            raise
        # Validate the original owner solely to close its operation. A stale
        # identity can never reach the network claim below.
        bap, _, _ = context.locked_for_read_completion(allow_unclaimed_cancel=True)
        c = (bap.generation_meta_json or {}).get('test_login_challenge') or {}
        if not c.get('automatic'):
            raise exc
        raise ReadStopped('IDENTITY_CHANGED') from None
    c = deepcopy((bap.generation_meta_json or {}).get('test_login_challenge') or {})
    auto = c.get('automatic')
    if not auto:
        context.db.rollback()
        return
    if c.get('id') != context.challenge_id or c.get('binding_sha256') != context.purpose_hash:
        raise ReadStopped('AUTOMATIC_READ_OWNER_CHANGED')
    p = prefs(bap)
    why = reason(context.db, bap, p, online=action in {'InitiateLogin', 'helper_claim'})
    cycle = p.get('cycle') or {}
    if not why and (auto['revision'] != p['revision'] or auto['authorization'] != p.get('authorization')
                    or auto['sequence'] != p.get('sequence') or auto.get('cycle_id') != cycle.get('id')
                    or cycle.get('status') != 'ACTIVE' or cycle.get('active_sequence') != auto['sequence']):
        why = 'AUTHORIZATION_CHANGED'
    if why:
        raise ReadStopped(why)
    context.read_target(row, state)
    target = cycle['targets'][auto['index']]
    if (target['sid'] != row.id or target['binding_sha256'] != state['binding_sha256']
            or target['doc_id'] != state.get('doc_id')
            or c.get('submission_binding_sha256') != state['binding_sha256']
            or c.get('read_doc_id') != state.get('doc_id')):
        raise ReadStopped('TARGET_BINDING_CHANGED')
    if state.get('document_outcome', 'PENDING') != 'PENDING' or row.status in {'failed', 'rejected', 'accepted'}:
        raise ReadStopped('NO_ELIGIBLE_DOCUMENTS')
    if action in c.get('claimed_steps', []):
        raise ReadStopped('AUTOMATIC_READ_STEP_ALREADY_CLAIMED')
    c['claimed_steps'] = [*c.get('claimed_steps', []), action]
    bap.generation_meta_json = {**bap.generation_meta_json, 'test_login_challenge': c}
    context.commit('automatic_step_claimed', {'state': action})


def enrich(context, state, c, latest):
    source = state['binding']['source_binding']
    latest.update(origin='automatic' if c.get('automatic') else 'manual',
        submission_id=context.sid, **{k: source.get(k) for k in ('record_id', 'dataset_id', 'dataset_version')},
        doc_id=state.get('doc_id'), mrn=None,
        last_network_check_at=c.get('last_network_check_at'),
        submission_binding_sha256=state['binding_sha256'])
    detail = diagnostic_error(state)
    if detail and latest.get('state') == 'DOCUMENT_REJECTED':
        latest['error'] = detail
    return latest


def diagnostic_error(state):
    errors = (state.get('diagnostic') or {}).get('errors') or []
    if not errors or not isinstance(errors[0], dict):
        return None
    first = errors[0]
    return ' | '.join(str(first[k]).replace('\r', ' ').replace('\n', ' ')[:300]
                      for k in ('reason', 'code', 'pointer', 'description')
                      if isinstance(first.get(k), str))[:500] or None


HISTORY_FIELDS = {'submission_id', 'record_id', 'dataset_id', 'dataset_version', 'doc_id',
    'read_intent_ref', 'origin', 'checked_at_utc', 'last_network_check_at', 'state',
    'message_type', 'error', 'mrn'}


def public_history(db, row, p):
    """Read-only projection of old manual results; never backfills old rows."""
    from app.domain.bap import record_test as engine
    uid = p.get('actor_user_id') or ((row.generation_meta_json or {}).get('signer_helper') or {}).get('user_id') or row.created_by_user_id
    values = [{k: deepcopy(v) for k, v in x.items() if k in HISTORY_FIELDS}
              for x in p.get('recent_checks', [])[:20] if isinstance(x, dict)]
    targets = db.execute(select(OrderSubmission).where(
        OrderSubmission.record_submission_id.is_not(None),
        OrderSubmission.last_result_json[engine.KEY]['binding']['bap_request_id'].as_integer() == row.id,
        OrderSubmission.last_result_json[engine.KEY]['binding']['actor_user_id'].as_integer() == uid,
        OrderSubmission.last_result_json[engine.KEY]['binding']['client_id'].as_integer() == row.client_id)
        .order_by(OrderSubmission.updated_at.desc(), OrderSubmission.id.desc()).limit(20)).scalars()
    for target in targets:
        state = (target.last_result_json or {}).get(engine.KEY) or {}
        binding = state.get('binding') or {}
        if engine.canonical(binding) != state.get('binding_sha256'):
            continue
        for saved in [*(state.get('read_checks') or [])[:20], state.get('latest_read')]:
            if not isinstance(saved, dict):
                continue
            value = {k: deepcopy(v) for k, v in saved.items() if k in HISTORY_FIELDS}
            src = binding.get('source_binding') or {}
            value.update(submission_id=target.id, **{k:src.get(k) for k in ('record_id','dataset_id','dataset_version')},
                         doc_id=state.get('doc_id'), mrn=None)
            # Legacy records cannot invent an actual network time.
            value.setdefault('origin', 'manual')
            value.setdefault('last_network_check_at', None)
            detail = diagnostic_error(state)
            if detail and value.get('state') == 'DOCUMENT_REJECTED':
                value['error'] = detail
            values.append(value)
    unique = {}
    for value in values:
        key = (value.get('submission_id'), value.get('origin'), value.get('read_intent_ref'))
        unique[key] = value
    return sorted(unique.values(), key=lambda x: x.get('checked_at_utc') or '', reverse=True)[:20]


def completed(context, bap, state, c, latest):
    """Same transaction as the existing read checkpoint; no separate commit."""
    enrich(context, state, c, latest)
    state['read_checks'] = [deepcopy(latest), *[x for x in state.get('read_checks', [])
        if (x.get('origin'), x.get('read_intent_ref')) != (latest['origin'], latest['read_intent_ref'])]][:20]
    if not c.get('automatic'):
        return
    p = prefs(bap)
    # Preserve subsequent operator config and revocation while recording the
    # real outcome of the old, already-authorized HTTP operation.
    p['latest_read'] = deepcopy(latest)
    p['recent_checks'] = [deepcopy(latest), *[x for x in p.get('recent_checks', [])
        if x.get('read_intent_ref') != latest['read_intent_ref']]][:20]
    if c.get('last_network_check_at'):
        p['last_network_check_at'] = c['last_network_check_at']
    current = (c['automatic']['revision'] == p['revision'] and p.get('enabled')
               and p.get('status') not in {'REVOKED','PAUSED','REQUIRES_CONFIRMATION','DISABLED'})
    if current:
        why = reason(context.db, bap, p, online=False)
        if why:
            p.update(status='REVOKED', reason=why)
            stop_cycle(p, 'CANCELLED')
            notification(p, why)
            current = False
    error = latest.get('error') or ''
    label = latest.get('state', '')
    if current:
        if error in {'SIGN_FAILED', 'CERT_UNAVAILABLE', 'AUTHENTICATION_FAILED_NO_RESEND', 'LOGIN_INITIATION_FAILED_NO_RESEND'}:
            p.update(status='REQUIRES_CONFIRMATION', reason=error.replace('_NO_RESEND', ''))
        elif label == 'READ_CANCELLED':
            p.update(status='REVOKED', reason=error or 'AUTHORIZATION_CHANGED')
        elif label in {'AMBIGUOUS_RESPONSE_NO_GUESS', 'RESPONSE_DOCID_MISMATCH', 'RESPONSE_CONTENT_UNLINKED_OR_INVALID', 'POST_SEND_AUDIT_FAILURE', 'READ_CONFLICT'}:
            p.update(status='PAUSED', reason='READ_CONFLICT')
        elif label == 'RESPONSE_READ_FAILED_NO_RESEND':
            failures = p.get('consecutive_failures', 0) + 1
            p.update(consecutive_failures=failures, status='PAUSED' if failures >= 5 else 'WAITING',
                     reason='FAILURE_LIMIT' if failures >= 5 else 'READ_NETWORK_FAILED')
            p['cycle']['retry_after'] = stamp(time.time() + min(p['interval_seconds'] * 2 ** min(failures, 6), 3600))
        else:
            p.update(status='WAITING', reason=None, consecutive_failures=0)
            p['cycle']['retry_after'] = None
        notification(p, 'READ_FINISHED' if p['status'] == 'WAITING' else p.get('reason'), level='info' if p['status'] == 'WAITING' else 'warning')
    finish_target(p, c['automatic'], networked=bool(c.get('last_network_check_at')))
    if current and p.get('status') in {'PAUSED', 'REQUIRES_CONFIRMATION', 'REVOKED'}:
        stop_cycle(p, 'PAUSED' if p['status'] == 'PAUSED' else 'CANCELLED')
    settle_cycle(p, time.time())
    save(bap, p)


def cancel(context, why):
    bap, row, state = context.locked_for_read_completion(allow_unclaimed_cancel=True)
    c = deepcopy((bap.generation_meta_json or {}).get('test_login_challenge') or {})
    if c.get('id') != context.challenge_id or not c.get('automatic'):
        raise ReadStopped('AUTOMATIC_READ_OWNER_CHANGED')
    latest = dict(checked_at_utc=stamp(), read_intent_ref=c['read_intent_ref'],
                  state='READ_CANCELLED', response_doc_id=None, message_type=None, error=why)
    completed(context, bap, state, c, latest)
    state['latest_read'] = latest
    c['phase'] = 'CANCELLED'
    meta = {**bap.generation_meta_json, 'test_login_challenge': c}
    j = meta.get('signer_job') or {}
    if j.get('id') == c['id']:
        meta['signer_job'] = {**{k: v for k, v in j.items() if k != 'ticket'}, 'status': 'cancelled'}
    bap.generation_meta_json = meta
    context.put(row, state)
    context.commit('automatic_read_cancelled', {'state': why})


def active_context(db, row, user):
    from app.domain.bap.record_test import ManualIntent
    c = (row.generation_meta_json or {}).get('test_login_challenge') or {}
    ctx = ManualIntent(db, None, user, row.id)
    ctx.sid, ctx.purpose = c.get('submission_id'), c.get('purpose')
    ctx.challenge_id, ctx.purpose_hash = c.get('id'), c.get('binding_sha256')
    return ctx


def before_pair_change(db, row):
    """Revoke immediately, retaining ownership of any HTTP already claimed.

    Caller performs pairing mutation and its existing commit. No intermediate
    transaction can erase consent revocation or the in-flight job reference.
    """
    c = (row.generation_meta_json or {}).get('test_login_challenge') or {}
    p = prefs(row)
    if p.get('enabled'):
        p.update(revision=p['revision'] + 1, status='REVOKED', reason='HELPER_PAIRING_CHANGED')
        stop_cycle(p, 'CANCELLED')
        save(row, p)
    if c.get('automatic') and c.get('phase') in {'INITIATING', 'CONFIRMING'}:
        return deepcopy((row.generation_meta_json or {}).get('signer_job') or {})
    if c.get('automatic') and c.get('phase') == 'SIGNING':
        row.generation_meta_json = {**row.generation_meta_json,
            'test_login_challenge': {**c, 'phase':'CANCELLED'}}
    return {}


def helper_claim(db, row, user):
    c = (row.generation_meta_json or {}).get('test_login_challenge') or {}
    if not c.get('automatic'):
        return True
    ctx = active_context(db, row, user)
    try:
        authorize_step(ctx, 'helper_claim')
        return True
    except ReadStopped as exc:
        cancel(ctx, exc.detail)
        return False


def helper_failure(db, row, user, code):
    ctx = active_context(db, row, user)
    bap, transport, state = ctx.locked_for_read_completion()
    c = deepcopy(bap.generation_meta_json['test_login_challenge'])
    latest = dict(checked_at_utc=stamp(), read_intent_ref=c['read_intent_ref'],
                  state='READ_CONFLICT' if code == 'READ_CONFLICT' else 'READ_FAILED', response_doc_id=None, message_type=None, error=code)
    completed(ctx, bap, state, c, latest)
    state['latest_read'] = latest
    c['phase'] = 'FAILED'
    j = bap.generation_meta_json.get('signer_job') or {}
    bap.generation_meta_json = {**bap.generation_meta_json, 'test_login_challenge': c,
        'signer_job': {**{k: v for k, v in j.items() if k != 'ticket'}, 'status': 'failed', 'error': code}}
    ctx.put(transport, state)
    ctx.commit('automatic_signature_failed', {'state': code})


def due(p, clock):
    try:
        return not p.get('next_check_at') or datetime.fromisoformat(p['next_check_at']).timestamp() <= clock
    except (ValueError, TypeError):
        return False


def close_pending(row):
    """Only SIGNING has no claimed HTTP in progress. Never clear its owners
    during INITIATING/CONFIRMING, including when their wall-clock TTL elapsed."""
    meta = row.generation_meta_json or {}
    c, job = meta.get('test_login_challenge') or {}, meta.get('signer_job') or {}
    if not c.get('automatic') or c.get('phase') != 'SIGNING':
        return False
    changed = {**meta, 'test_login_challenge': {**c, 'phase':'CANCELLED'}}
    if job.get('id') == c.get('id'):
        changed['signer_job'] = {**{k:v for k,v in job.items() if k != 'ticket'}, 'status':'cancelled'}
    p = prefs(row)
    cycle = p.get('cycle') or {}
    if cycle.get('active_sequence') == c['automatic'].get('sequence'):
        cycle.update(active_sequence=None, active_index=None, active_submission_id=None)
        changed[KEY] = p
    row.generation_meta_json = changed
    return True


CYCLE_PUBLIC_FIELDS = {'id','status','started_at','completed_at','next_start_at','total_count',
    'primary_count','primary_eligible_count','older_count','processed_count','read_count','skipped_count',
    'active_submission_id','retry_after'}


def public_cycle(cycle):
    if not cycle:
        return None
    value = {k:deepcopy(cycle.get(k)) for k in CYCLE_PUBLIC_FIELDS}
    if cycle.get('status') != 'ACTIVE':
        value['active_submission_id'] = None
    return value


def stop_cycle(p, status):
    cycle = p.get('cycle')
    if cycle and cycle.get('status') == 'ACTIVE':
        cycle.update(status=status, completed_at=stamp(), next_start_at=None)


def advance_older(p, target):
    if target.get('source') == 'older':
        p['older_cursor'] = {'sent_at':target['sent_at'], 'sid':target['sid']}


def finish_target(p, auto, *, networked):
    cycle = p.get('cycle') or {}
    if cycle.get('id') != auto.get('cycle_id') or cycle.get('active_sequence') != auto.get('sequence'):
        return
    target = cycle['targets'][auto['index']]
    cycle['processed_count'] += 1
    cycle['read_count' if networked else 'skipped_count'] += 1
    advance_older(p, target)
    cycle.update(active_sequence=None, active_index=None, active_submission_id=None)


def settle_cycle(p, clock):
    cycle = p.get('cycle') or {}
    if cycle.get('status') != 'ACTIVE':
        return
    if cycle.get('active_sequence') is not None:
        return
    if cycle['next_index'] >= len(cycle['targets']):
        start = datetime.fromisoformat(cycle['started_at']).timestamp()
        next_at = max(start + p['interval_seconds'], clock)
        if cycle.get('retry_after'):
            next_at = max(next_at, datetime.fromisoformat(cycle['retry_after']).timestamp())
        cycle.update(status='COMPLETE', completed_at=stamp(clock), next_start_at=stamp(next_at))
        p['next_check_at'] = cycle['next_start_at']
        if p.get('status') not in {'PAUSED','REQUIRES_CONFIRMATION','REVOKED','DISABLED'}:
            p['status'] = 'WAITING' if cycle['total_count'] else 'IDLE_NO_DOCUMENTS'
            if not cycle['total_count']:
                p['reason'] = 'NO_ELIGIBLE_DOCUMENTS'
    else:
        p['next_check_at'] = cycle.get('retry_after') or stamp(clock)


def sent_query(bap, p):
    """Relational current-head + immutable positive attempt; no summary fields."""
    from app.domain.bap import record_test as engine
    attempt = table('order_submission_attempts', column('order_submission_id',Integer),
        column('attempt_no',Integer), column('mode',String), column('provider',String),
        column('provider_ok',Boolean), column('created_at',DateTime(timezone=True))).alias('a')
    source = table('record_submissions',column('id',Integer),column('record_id',Integer)).alias('rs')
    record = table('records',column('id',Integer),column('client_id',Integer)).alias('r')
    j = OrderSubmission.last_result_json[engine.KEY]
    query = select(OrderSubmission, attempt.c.created_at.label('sent_at')).join(attempt,
        attempt.c.order_submission_id == OrderSubmission.id).join(source,
        source.c.id == OrderSubmission.record_submission_id).join(record,record.c.id == source.c.record_id).where(
        OrderSubmission.order_id.is_(None), record.c.client_id == bap.client_id,
        attempt.c.attempt_no == 1, attempt.c.mode == 'real', attempt.c.provider == 'direct_emvartai',
        attempt.c.provider_ok.is_(True), attempt.c.created_at.is_not(None),
        j['mode'].as_string() == 'manual_test', j['binding']['environment'].as_string() == 'test',
        j['binding']['bap_request_id'].as_integer() == bap.id,
        j['binding']['actor_user_id'].as_integer() == p['actor_user_id'],
        j['binding']['client_id'].as_integer() == bap.client_id,
        j['binding']['source_binding']['record_id'].as_integer() == source.c.record_id,
        OrderSubmission.id == text('(SELECT max(os_head.id) FROM order_submissions os_head JOIN record_submissions rs_head ON rs_head.id=os_head.record_submission_id WHERE rs_head.record_id=rs.record_id)'))
    return query, attempt.c.created_at


def pending_query(query):
    from app.domain.bap.record_test import KEY as ENGINE_KEY
    j = OrderSubmission.last_result_json[ENGINE_KEY]
    return query.where(j['recording'].as_string() == 'COMMITTED',
        j['submit_consumed'].as_boolean().is_(True), j['document_outcome'].as_string() == 'PENDING',
        j['phase'].as_string() == 'AWAITING_RESPONSE',
        j['delivery'].as_string().in_(['REPOSITORY_ACKNOWLEDGED','RESPONSE_RECEIVED']),
        j['doc_id'].as_string().is_not(None), j['doc_id'].as_string() != '',
        OrderSubmission.status.notin_(['failed','rejected','accepted']))


def target_descriptor(row, sent_at, source):
    from app.domain.bap.record_test import KEY as ENGINE_KEY
    state = row.last_result_json[ENGINE_KEY]
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=timezone.utc)
    return {'sid':row.id, 'binding_sha256':state.get('binding_sha256'),
            'doc_id':state.get('doc_id'), 'sent_at':sent_at.isoformat(), 'source':source}


def select_cycle_targets(db, bap, p):
    """Primary window includes cached terminal declarations. The older keyset
    wraps without OFFSET; only completion/skip advances its durable cursor.
    Candidate binding/full history is revalidated under locks before claim.
    """
    from app.domain.bap.record_test import KEY as ENGINE_KEY
    query, sent = sent_query(bap, p)
    primary = db.execute(query.order_by(sent.desc(),OrderSubmission.id.desc()).limit(50)).all()
    primary_ids = {row.id for row, _ in primary}
    selected = []
    for row, at in primary:
        state = row.last_result_json[ENGINE_KEY]
        if (state.get('recording') == 'COMMITTED' and state.get('submit_consumed') is True
                and state.get('document_outcome') == 'PENDING' and state.get('phase') == 'AWAITING_RESPONSE'
                and state.get('delivery') in {'REPOSITORY_ACKNOWLEDGED','RESPONSE_RECEIVED'}
                and isinstance(state.get('doc_id'),str) and state['doc_id'].strip()
                and row.status not in {'failed','rejected','accepted'}):
            selected.append(target_descriptor(row,at,'primary'))
    primary_eligible = len(selected)
    older = []
    if len(primary) == 50:
        boundary_row, boundary_at = primary[-1]
        old = pending_query(query).where(or_(sent < boundary_at,
            and_(sent == boundary_at, OrderSubmission.id < boundary_row.id)))
        cursor = p.get('older_cursor')
        if cursor:
            at = datetime.fromisoformat(cursor['sent_at'])
            after = or_(sent > at, and_(sent == at, OrderSubmission.id > cursor['sid']))
            older = db.execute(old.where(after).order_by(sent,OrderSubmission.id).limit(50)).all()
        if len(older) < 50:
            excluded = [row.id for row,_ in older]
            wrap = old.where(OrderSubmission.id.notin_(excluded)) if excluded else old
            if cursor:
                at = datetime.fromisoformat(cursor['sent_at'])
                wrap = wrap.where(or_(sent < at,and_(sent == at,OrderSubmission.id <= cursor['sid'])))
            older.extend(db.execute(wrap.order_by(sent,OrderSubmission.id).limit(50-len(older))).all())
    seen = set(primary_ids)
    for row, at in older:
        if row.id not in seen:
            selected.append(target_descriptor(row,at,'older'));seen.add(row.id)
    return {'targets':selected, 'primary_count':len(primary), 'primary_eligible_count':primary_eligible,
            'older_count':len(selected)-primary_eligible}


def new_cycle(db, bap, p, clock):
    chosen = select_cycle_targets(db,bap,p)
    cycle = {'id':str(uuid.uuid4()), 'revision':p['revision'], 'status':'ACTIVE',
        'started_at':stamp(clock), 'completed_at':None, 'next_start_at':stamp(clock+p['interval_seconds']),
        'next_index':0, 'active_sequence':None, 'active_index':None, 'active_submission_id':None,
        'processed_count':0, 'read_count':0, 'skipped_count':0, 'retry_after':None,
        'total_count':len(chosen['targets']), **chosen}
    p.update(cycle=cycle,status='WAITING',reason=None)
    settle_cycle(p,clock)
    return cycle


def covered_since_start(state, cycle, target):
    for item in [state.get('latest_read') or {}, *(state.get('read_checks') or [])]:
        if (item.get('last_network_check_at') and item['last_network_check_at'] >= cycle['started_at']
                and item.get('submission_binding_sha256') == target['binding_sha256']
                and item.get('doc_id') == target['doc_id']
                and item.get('state') in {'AWAITING_RESPONSE','DOCUMENT_REJECTED','OTHER_CORRELATED_CONTENT_NOT_CLASSIFIED'}):
            return True
    return False


def skip_target(db, bap, p, target, code, clock):
    cycle = p['cycle']
    cycle['next_index'] += 1
    cycle['processed_count'] += 1
    cycle['skipped_count'] += 1
    advance_older(p,target)
    settle_cycle(p,clock);save(bap,p)
    audit(db,bap,p,'target_skipped',{'cycle_id':cycle['id'],'submission_id':target['sid'],'reason':code})


def process_bap(db, rid, clock):
    from app.domain.bap import record_test as engine
    row = db.execute(select(BapUserCertRequest).where(BapUserCertRequest.id == rid,
        BapUserCertRequest.archived_at.is_(None)).execution_options(populate_existing=True).with_for_update()).scalar_one_or_none()
    if row is None:
        return 0
    p = prefs(row)
    if not p.get('enabled') or p.get('status') in {'PAUSED','REQUIRES_CONFIRMATION','REVOKED'}:
        stopped = (p.get('cycle') or {}).get('status') == 'ACTIVE'
        stop_cycle(p,'PAUSED' if p.get('status') == 'PAUSED' else 'CANCELLED');save(row,p)
        if close_pending(row) or stopped:
            audit(db,row,p,'pending_cancelled',{'reason':p.get('reason') or 'USER_DISABLED'})
        return 0
    why = reason(db,row,p)
    if why:
        p.update(status='REQUIRES_CONFIRMATION' if why == 'HELPER_OFFLINE' else 'REVOKED',reason=why)
        stop_cycle(p,'CANCELLED');notification(p,why);save(row,p);close_pending(row)
        audit(db,row,p,'paused',{'reason':why})
        return 0
    c = (row.generation_meta_json or {}).get('test_login_challenge') or {}
    if c.get('phase') in {'INITIATING','CONFIRMING'}:
        return 0
    if c.get('phase') == 'SIGNING' and c.get('expires_at',0) <= clock and c.get('automatic'):
        helper_failure(db,row,actor(db,p['actor_user_id']),'SIGN_FAILED')
        return 0
    try:
        engine.block_legacy(row)
    except HTTPException:
        return 0
    cycle = p.get('cycle') or {}
    if cycle.get('status') != 'ACTIVE':
        if not due(p,clock):
            return 0
        cycle = new_cycle(db,row,p,clock)
        save(row,p);audit(db,row,p,'cycle_started',{'cycle_id':cycle['id'],
            'primary_count':cycle['primary_count'],'older_count':cycle['older_count'], 'total_count':cycle['total_count']})
        # Reacquire BAP after the audited snapshot commit.
        row = db.execute(select(BapUserCertRequest).where(BapUserCertRequest.id==rid)
            .execution_options(populate_existing=True).with_for_update()).scalar_one()
        p=prefs(row);cycle=p.get('cycle') or {}
        if reason(db,row,p) or cycle.get('status') != 'ACTIVE':
            return 0
    if cycle.get('revision') != p['revision']:
        stop_cycle(p,'CANCELLED');save(row,p);audit(db,row,p,'cycle_cancelled',{'reason':'AUTHORIZATION_CHANGED'})
        return 0
    if cycle.get('active_sequence') is not None:
        # Owner disappeared without a durable completion: never synthesize a
        # success or replay. Requires an explicit review/re-enable.
        p.update(status='PAUSED',reason='READ_IN_FLIGHT');stop_cycle(p,'PAUSED');save(row,p)
        audit(db,row,p,'paused',{'reason':'READ_IN_FLIGHT'})
        return 0
    if cycle.get('retry_after') and datetime.fromisoformat(cycle['retry_after']).timestamp() > clock:
        return 0
    u=actor(db,p['actor_user_id'])
    # Bound snapshot; this loop only skips local cached/drift rows. At most one
    # helper job/network initiation is created by this BAP tick.
    while cycle['next_index'] < len(cycle['targets']):
        target=cycle['targets'][cycle['next_index']]
        ctx=engine.ManualIntent(db,None,u,rid);ctx.sid,ctx.purpose=target['sid'],'record_read'
        try:
            _,transport,state=ctx.locked();ctx.read_target(transport,state)
            if (state['binding_sha256'] != target['binding_sha256'] or state.get('doc_id') != target['doc_id']):
                raise HTTPException(409,'TARGET_BINDING_CHANGED')
            if state.get('document_outcome') != 'PENDING' or transport.status in {'failed','rejected','accepted'}:
                raise HTTPException(409,'TARGET_TERMINAL')
            if covered_since_start(state,cycle,target):
                raise HTTPException(409,'ALREADY_CHECKED_THIS_CYCLE')
        except HTTPException as exc:
            skip_target(db,row,p,target,str(exc.detail)[:100],clock)
            row=db.execute(select(BapUserCertRequest).where(BapUserCertRequest.id==rid)
                .execution_options(populate_existing=True).with_for_update()).scalar_one()
            p=prefs(row);cycle=p['cycle']
            if reason(db,row,p) or cycle.get('status') != 'ACTIVE':
                return 0
            continue
        seq=p.get('sequence',0)+1
        reservation={'sequence':seq,'revision':p['revision'],'nonce':nonce(row,p,target['sid'],seq),
                     'cycle_id':cycle['id'],'index':cycle['next_index']}
        intent=engine.ReadIntent(submission_id=target['sid'],idempotency_key=reservation['nonce'],
            expected_submission_binding_sha256=target['binding_sha256'],acknowledge_read_only=True)
        try:
            ctx.prepare_read(intent,delivery='helper',automatic=reservation)
        except ReadStopped as exc:
            if ctx.challenge_id:
                cancel(ctx,exc.detail)
        except HTTPException:
            db.rollback()
        return 1
    settle_cycle(p,clock);save(row,p);audit(db,row,p,'cycle_completed',{'cycle_id':cycle['id']})
    return 0


def run_once(*, now_utc=None):
    """Called by the existing scheduler only; no action when gate is OFF."""
    if not runtime_enabled():
        return {'processed_count': 0, 'mode': 'disabled'}
    from app.db.session import SessionLocal
    clock = (now_utc or datetime.now(timezone.utc)).timestamp()
    with SessionLocal() as lock_db:
        # SQLite is for isolated model tests; production PG lock is session-wide
        # and held on its dedicated connection across per-BAP commits.
        pg = lock_db.get_bind().dialect.name == 'postgresql'
        connection = lock_db.connection()
        if pg and not connection.execute(text('SELECT pg_try_advisory_lock(:key)'), {'key': LOCK_KEY}).scalar():
            return {'processed_count': 0, 'mode': 'locked'}
        try:
            global _scan_after
            candidates = select(BapUserCertRequest.id).where(
                BapUserCertRequest.archived_at.is_(None),
                BapUserCertRequest.generation_meta_json[KEY]['enabled'].as_boolean() == True)
            ids = lock_db.execute(candidates.where(BapUserCertRequest.id > _scan_after)
                .order_by(BapUserCertRequest.id).limit(BATCH)).scalars().all()
            if len(ids) < BATCH:
                ids += lock_db.execute(candidates.where(BapUserCertRequest.id <= _scan_after)
                    .order_by(BapUserCertRequest.id).limit(BATCH-len(ids))).scalars().all()
            if ids:
                _scan_after = ids[-1]
            processed = 0
            for rid in ids:
                with SessionLocal() as db:
                    try:
                        processed += process_bap(db, rid, clock)
                    except Exception:
                        db.rollback()
                        # Durable INITIATING/CONFIRMING is never turned into a
                        # new attempt by a catch-all or scheduler restart.
            return {'processed_count': processed, 'mode': 'automatic_read'}
        finally:
            if pg:
                connection.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': LOCK_KEY})
