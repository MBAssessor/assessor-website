"""Informational EC refresh in the existing worker; no party/declaration writes.

Candidates are existing active client registry numbers or previously explicitly
checked numbers of that same client. Neither is evidence of a transport role.
GET readers use receipts only and never initiate an external request.
"""
import base64
import hashlib
import json
import os
import time
from datetime import timedelta, timezone
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.models.audit_log import AuditLog
from app.services import eori_ec
from app.services.audit import log_event_system

LOCK = (694211, 0)  # Shared with all existing manual DDS2 lookups.
FRESH_SECONDS = 86400
RETRY_SECONDS = 3600
_next_tick = 0.0
EVENTS = ('eori.ec.received', 'eori.ec.auto.started', 'eori.ec.auto.received',
          'eori.ec.auto.unavailable')


class ReceiptBudgetExceeded(ValueError):
    pass


def enabled():
    return all(os.getenv(name, 'false').lower() == 'true'
               for name in ('EORI_EC_LIVE_ENABLED', 'EORI_EC_AUTO_ENABLED'))


def _now(db):
    value = db.scalar(text('SELECT clock_timestamp()'))
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _events(db, client_id):
    # Cover the entire freshness/retry window. Never treat truncated history
    # as a cache miss and start duplicate lookups under higher daily load.
    cutoff = (_now(db)-timedelta(days=2)).astimezone(timezone.utc).replace(tzinfo=None)
    rows = list(db.scalars(select(AuditLog).where(
        AuditLog.client_id == client_id, AuditLog.event_type.in_(EVENTS),
        AuditLog.ts_utc >= cutoff).order_by(AuditLog.id.desc()).limit(5001)))
    if len(rows)>5000 or sum(len((r.meta_json or '').encode()) for r in rows)>8*1024*1024:
        raise ReceiptBudgetExceeded('eori_receipt_window_budget')
    return rows


def _meta(row):
    try:
        value = json.loads(row.meta_json)
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def _age(row, now):
    stamp = row.ts_utc
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (now - stamp).total_seconds()


def _verified(meta):
    """Reparse the exact official bytes, not unverified audit display fields."""
    try:
        expected = [b['eori'] for b in meta['bindings']]
        raw = base64.b64decode(meta['response_base64'], validate=True)
        if hashlib.sha256(raw).hexdigest() != meta['response_sha256']:
            return []
        return eori_ec.parse_response(raw, expected)['results']
    except (ValueError, KeyError, TypeError, eori_ec.EoriUnavailable):
        return []


def inspect_information(db, client_id, draft_id=None):
    """Same-client receipt view. No network, role assignment or source mutation."""
    result = {'scope': 'client_known_numbers_not_carrier_assignment',
              'automatic_enabled': enabled(), 'informational_only': True,
              'blocks_declaration': False, 'automatic_registry_status': False,
              'results': [], 'state': 'not_checked'}
    try:
        with db.begin_nested():
            now = _now(db)
            events = _events(db, client_id)
            allowed = None
            if draft_id is not None:
                allowed = set(_explicit_numbers(db, client_id))
                for event in events:
                    allowed.update(b['eori'] for b in _meta(event).get('bindings', [])
                                   if b.get('draft_id') == draft_id)
    except (SQLAlchemyError, ReceiptBudgetExceeded):
        return {**result, 'state': 'unavailable'}
    seen, pending = set(), {}
    for event in events:
        if event.event_type in ('eori.ec.auto.started', 'eori.ec.auto.unavailable'):
            for binding in _meta(event).get('bindings', []):
                if binding.get('eori') not in seen:
                    pending.setdefault(binding.get('eori'), 'unavailable' if event.event_type.endswith('unavailable') else 'pending')
            continue
        if event.event_type not in ('eori.ec.received', 'eori.ec.auto.received'):
            continue
        meta = _meta(event)
        age = _age(event, now)
        for item in _verified(meta):
            number = item['eori']
            if allowed is not None and number not in allowed:
                continue
            if number in seen:
                continue
            seen.add(number)
            fresh = 0 <= age < FRESH_SECONDS and number not in pending
            result['results'].append({**item, 'tested': fresh,
                'passed': fresh and item['provider_status_code'] == 0
                          and item['provider_status_description'] == 'Valid',
                'stale': not fresh, 'receipt_id': meta.get('receipt_id'),
                'latest_attempt': pending.get(number, 'received'),
                'retrieved_at': meta.get('retrieved_at'),
                'automatic': event.event_type == 'eori.ec.auto.received'})
            if len(result['results']) == 10:
                break
        if len(result['results']) == 10:
            break
    if result['results']:
        result['state'] = 'checked' if all(r['tested'] for r in result['results']) else 'stale'
    return result


def _explicit_numbers(db, client_id):
    """Latest explicitly requested batch only, never the whole client archive."""
    history = db.scalars(select(AuditLog).where(AuditLog.client_id == client_id,
        AuditLog.event_type == 'eori.ec.received').order_by(AuditLog.id.desc()).limit(1))
    return [item['eori'] for event in history for item in _verified(_meta(event))]


def _candidates(db, client_id, events):
    result = {number: {'eori': number, 'source': 'explicit_lookup_history'}
              for number in _explicit_numbers(db, client_id)}
    # Only source-revalidated carrier proposals from active cases can add a
    # registry candidate. Do not send every organisation in the client's archive.
    from app.models import OrderDraft, Order
    from app.domain.document_register import shipment, carrier_preparation
    cases = db.scalars(select(OrderDraft).join(Order,Order.id==OrderDraft.order_id)
        .where(Order.client_id==client_id,OrderDraft.status=='draft')
        .order_by(OrderDraft.updated_at.desc(),OrderDraft.id.desc()).limit(20)).all()
    for draft in cases:
        ledger=(draft.extracted_data or {}).get(shipment.KEY) or {}
        entries=ledger.get('entries') or []
        actor=entries[-1].get('actor_id') if entries else None
        if type(actor) is not int or actor<1:
            continue
        try:
            from app.domain.declarations import attachment_packager as packages
            with db.begin_nested():
                _,docs,owner=packages._context(db,draft.id,actor,lock=False)
                if owner!=client_id:
                    continue
                report=carrier_preparation.current_report(db,draft,docs,client_id,actor,lock=False)
            resolution=report.get('registry_resolution') or report.get('resolution') or {}
            match=resolution.get('proposal')
            if resolution.get('state')=='matched' and match:
                party=match['party_snapshot'];number=match['identification_number']
                result[number]={'eori':number,'source':'current_carrier','draft_id':draft.id,
                    'party_id':party['id'],'party_version':party['version'],
                    'report_fingerprint':report.get('source_report_fingerprint',report['report_fingerprint'])}
        except (ValueError, SQLAlchemyError, packages.DeclarationAttachmentError):
            # A case-source failure neither creates an external candidate nor
            # turns an unrelated archive entry into the shipment's carrier.
            continue
    rows = db.execute(text('''SELECT id,version,eori FROM declaration_parties
        WHERE client_id=:cid AND active=1 ORDER BY id LIMIT 1000'''), {'cid': client_id}).mappings()
    for row in rows:
        try:
            eori_ec.numbers([row['eori']])
        except ValueError:
            continue
        if row['eori'] in result and result[row['eori']]['source']=='explicit_lookup_history':
            result[row['eori']].update(party_id=row['id'],party_version=row['version'])
    return result


def _due(bindings, events, now):
    remaining = dict(bindings)
    seen = set()
    for event in events:
        if not event.event_type.startswith('eori.ec.auto.'):
            continue
        meta = _meta(event)
        ttl = FRESH_SECONDS if event.event_type == 'eori.ec.auto.received' and _verified(meta) else RETRY_SECONDS
        for binding in meta.get('bindings', []):
            number = binding.get('eori')
            key = json.dumps(binding, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            # A changed registry version is a new binding, not a cache hit.
            if remaining.get(number) == binding and 0 <= _age(event, now) < ttl:
                remaining.pop(number)
    return list(remaining.values())[:10]


def run_one(session_factory):
    if not enabled():
        return {'state': 'disabled', 'sent': False}
    with session_factory() as db:
        engine = db.get_bind()
    if engine.dialect.name != 'postgresql':
        raise ValueError('automatic_eori_requires_postgresql')
    with engine.connect() as lock:
        acquired = lock.scalar(text('SELECT pg_try_advisory_lock(:a,:b)'), {'a': LOCK[0], 'b': LOCK[1]})
        lock.commit()
        if acquired is not True:
            return {'state': 'busy', 'sent': False}
        try:
            with session_factory() as db:
                # Only clients with an existing active preparation case.
                clients = db.scalars(text('''SELECT DISTINCT o.client_id FROM orders o
                    JOIN order_drafts d ON d.order_id=o.id WHERE d.status='draft' AND o.client_id>0
                    ORDER BY o.client_id LIMIT 100''')).all()
                now = _now(db)
                recent = db.scalar(text("""SELECT EXISTS(SELECT 1 FROM audit_log WHERE
                    event_type IN ('eori.ec.started','eori.ec.auto.started','rex.ec.started','cd.ec.started','aeo.ec.started')
                    AND ts_utc > (clock_timestamp() AT TIME ZONE 'UTC') - interval '1 second')"""))
                if recent:
                    return {'state': 'rate_limited', 'sent': False}
                selected = None
                for client_id in clients:
                    events = _events(db, client_id)
                    bindings = _due(_candidates(db, client_id, events), events, now)
                    if bindings:
                        selected = client_id, bindings
                        break
                if selected is None:
                    return {'state': 'cached_or_empty', 'sent': False}
                client_id, bindings = selected
                receipt = str(uuid4())
                log_event_system(db, 'eori.ec.auto.started', client_id=client_id,
                    meta_dict={'receipt_id': receipt, 'bindings': bindings,
                               'source_url': eori_ec.ENDPOINT})
            # No ORM transaction/source locks while waiting on the external service.
            try:
                result = eori_ec.check([b['eori'] for b in bindings])
                event = 'eori.ec.auto.received'
            except eori_ec.EoriUnavailable:
                result = {'state': 'unavailable', 'informational_only': True,
                          'blocks_declaration': False}
                event = 'eori.ec.auto.unavailable'
            with session_factory() as db:
                log_event_system(db, event, client_id=client_id, meta_dict={
                    **result, 'receipt_id': receipt, 'bindings': bindings,
                    'informational_only': True, 'blocks_declaration': False})
            return {'state': result['state'], 'sent': True, 'receipt_id': receipt,
                    'count': len(bindings), 'client_id': client_id}
        finally:
            try:
                released = lock.scalar(text('SELECT pg_advisory_unlock(:a,:b)'), {'a': LOCK[0], 'b': LOCK[1]})
                lock.commit()
                if released is not True:
                    raise RuntimeError('automatic_eori_lock_lost')
            except BaseException:
                lock.invalidate()
                raise


def tick(session_factory):
    global _next_tick
    if not enabled() or time.monotonic() < _next_tick:
        return {'state': 'idle', 'sent': False}
    _next_tick = time.monotonic() + 60
    try:
        return run_one(session_factory)
    except Exception as error:
        # Informational failure cannot stop OCR, model work or mail receipt.
        return {'state': 'unavailable', 'sent': False, 'error_type': type(error).__name__}
