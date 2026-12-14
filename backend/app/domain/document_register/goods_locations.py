"""Operator-maintained, client-scoped goods-place register; no customs authority."""
from copy import deepcopy
from datetime import datetime, timezone
from typing import Annotated
import re

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import location_rules, reviews
from app.domain.document_register.contracts import StrictContract, _uuid, _safe as _safe_controls
from app.models.system_setting import SystemSetting

SCOPE = 'goods_location_register'
MAX_ENTRIES = 200
MAX_REVISIONS = 1000


def _fail(code):
    raise packages.DeclarationAttachmentConflictError('goods_locations_' + code)


def _key(client):
    return 'customs_goods_location_register:' + str(client)


def _safe(value):
    _safe_controls(value)
    return location_rules.safe_text(value, 1000, True)


class Place(StrictContract):
    entry_id: StrictStr
    code: Annotated[StrictStr, Field(min_length=1, max_length=100)]
    name: Annotated[StrictStr, Field(min_length=1, max_length=200)]
    address: Annotated[StrictStr, Field(min_length=1, max_length=500)]
    authorisation: Annotated[StrictStr, Field(max_length=100)] = ''
    number: Annotated[StrictStr, Field(max_length=100)] = ''
    sender_authorisation: Annotated[StrictStr, Field(max_length=100)] = ''
    active: StrictBool = True
    goods_value: dict[str, StrictStr] | None = None
    mapping_evidence: Annotated[StrictStr, Field(max_length=1000)] = ''

    _id = field_validator('entry_id')(_uuid)
    _strings = field_validator('code', 'name', 'address', 'authorisation', 'number', 'sender_authorisation', 'mapping_evidence')(_safe)


class SaveIn(StrictContract):
    request_id: StrictStr
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    entry: Place
    reason: Annotated[StrictStr, Field(min_length=3, max_length=1000)]
    reviewed: StrictBool

    _id = field_validator('request_id')(_uuid)
    _reason = field_validator('reason')(_safe)

    @field_validator('reviewed')
    @classmethod
    def explicit_review(cls, value):
        if value is not True:
            raise ValueError('goods_locations_review_required')
        return value


def _normal_place(raw):
    place = Place.model_validate(raw).model_dump(mode='json')
    if re.fullmatch(r'[A-Z0-9][A-Z0-9._/\-]{0,99}', place['code'], re.ASCII) is None:
        raise ValueError('goods_locations_code_format')
    if place['goods_value'] is not None:
        place['goods_value'] = location_rules.value('goods_location', place['goods_value'])
        if len(place['mapping_evidence']) < 3:
            raise ValueError('goods_locations_mapping_evidence_required')
    return place


def _ledger(raw, client):
    if raw is None:
        return {'version': 1, 'revision': 0, 'entries': []}
    reviews._bounded(raw)
    if (type(raw) is not dict or set(raw) != {'version', 'revision', 'entries'}
            or type(raw['version']) is not int or raw['version'] != 1
            or type(raw['revision']) is not int or type(raw['entries']) is not list
            or raw['revision'] != len(raw['entries']) or not 0 <= raw['revision'] <= MAX_REVISIONS):
        _fail('history_invalid')
    previous = None
    seen = set()
    for revision, event in enumerate(raw['entries'], 1):
        if (type(event) is not dict or event.get('client_id') != client
                or event.get('revision') != revision or event.get('previous_receipt_sha256') != previous
                or event.get('receipt_sha256') != packages._digest({k: v for k, v in event.items() if k != 'receipt_sha256'})):
            _fail('history_invalid')
        try:
            request = SaveIn.model_validate(event['request']).model_dump(mode='json')
            normalized = _normal_place(request['entry'])
            if normalized != request['entry'] or request != event['request'] or request['request_id'] in seen:
                _fail('history_invalid')
            intent = packages._digest({'client_id': client, 'actor_id': event['actor_id'], 'request': request})
            if intent != event['intent_sha256']:
                _fail('history_invalid')
        except (KeyError, TypeError, ValueError):
            _fail('history_invalid')
        previous = event['receipt_sha256']
        seen.add(request['request_id'])
    return deepcopy(raw)


def _current(ledger):
    result = {}
    for event in ledger['entries']:
        entry = event['request']['entry']
        result[entry['entry_id']] = deepcopy(entry)
    if len(result) > MAX_ENTRIES:
        _fail('entry_limit')
    return result


def in_session(db, client):
    row = db.get(SystemSetting, _key(client))
    ledger = _ledger(row.value_json if row else None, client)
    return row, ledger, _current(ledger)


def binding(ledger):
    if not ledger['entries']:
        return None
    return {'revision': ledger['revision'], 'receipt_sha256': ledger['entries'][-1]['receipt_sha256']}


def candidates(ledger, places):
    result = []
    for place in places.values():
        if not place['active'] or place['goods_value'] is None:
            continue
        source = {'kind': 'goods_location_register', 'entry_id': place['entry_id'],
                  'code': place['code'], 'name': place['name'], 'address': place['address'],
                  'registry_revision': ledger['revision'], 'entry_sha256': packages._digest(place),
                  'mapping_evidence': place['mapping_evidence']}
        item = {'target': 'goods_location', 'value': deepcopy(place['goods_value']), 'source': source}
        item['candidate_id'] = packages._digest(item)
        result.append(item)
    return result


def _receipt(event):
    return {key: event[key] for key in ('revision', 'actor_id', 'intent_sha256', 'receipt_sha256')} | {
        'request_id': event['request']['request_id'], 'operation': 'goods_locations_save'}


def _response(draft_id, client, actor, ledger, places, *, event=None, replayed=False):
    entries = []
    for place in sorted(places.values(), key=lambda p: (p['code'], p['entry_id'])):
        entries.append({**deepcopy(place), 'mapping_status': 'reviewed' if place['goods_value'] is not None else 'TODO'})
    return {'contract_version': 1, 'scope': SCOPE, 'draft_id': draft_id, 'client_id': client, 'actor_id': actor,
            'revision': ledger['revision'], 'entries': entries, 'can_edit': True,
            'history': [{k: e[k] for k in ('revision', 'actor_id', 'recorded_at', 'receipt_sha256')} for e in ledger['entries']],
            'operation_receipt': _receipt(event) if event else None, 'replayed': replayed,
            'changed': event is not None and not replayed, 'ready_for_submission': False,
            'official_authorisations_verified': False}


def inspect_places(draft_id, actor_id):
    with packages.SessionLocal() as db:
        _, _, client = packages._context(db, draft_id, actor_id)
        _, ledger, places = in_session(db, client)
        return _response(draft_id, client, actor_id, ledger, places)


def save_place(draft_id, actor_id, payload):
    # Validate the exact request before reading or writing any shared client data.
    request = SaveIn.model_validate(payload).model_dump(mode='json')
    normalized = _normal_place(request['entry'])
    if normalized != request['entry']:
        raise ValueError('goods_locations_mapping_not_normalized')
    reviews._bounded(request)
    from app.domain.document_register.customs_locations import _lock_settings
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        _, _, client = packages._context(db, draft_id, actor_id)
        _lock_settings(db, client)
        row, ledger, places = in_session(db, client)
        intent = packages._digest({'client_id': client, 'actor_id': actor_id, 'request': request})
        prior = next((e for e in ledger['entries'] if e['request']['request_id'] == request['request_id']), None)
        if prior:
            if prior['intent_sha256'] != intent:
                _fail('request_reused')
            return _response(draft_id, client, actor_id, ledger, places, event=prior, replayed=True)
        if ledger['revision'] != request['expected_revision'] or ledger['revision'] >= MAX_REVISIONS:
            _fail('revision_changed')
        entry = request['entry']
        if any(p['entry_id'] != entry['entry_id'] and p['code'] == entry['code'] for p in places.values()):
            _fail('code_already_exists')
        if entry['entry_id'] not in places and len(places) >= MAX_ENTRIES:
            _fail('entry_limit')
        event = {'revision': ledger['revision'] + 1, 'client_id': client, 'actor_id': actor_id,
                 'recorded_at': datetime.now(timezone.utc).isoformat(), 'request': request,
                 'intent_sha256': intent,
                 'previous_receipt_sha256': ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None}
        event['receipt_sha256'] = packages._digest(event)
        updated = {'version': 1, 'revision': event['revision'], 'entries': [*ledger['entries'], event]}
        reviews._bounded(updated)
        if row is None:
            row = SystemSetting(key=_key(client))
            db.add(row)
        row.value_json = updated
        row.updated_by_user_id = actor_id
        db.flush()
        result = _response(draft_id, client, actor_id, updated, _current(updated), event=event)
        packages.log_event_system(db, 'goods_location_register_saved', client_id=client, user_id=actor_id,
                                  meta_dict={'draft_id': draft_id, 'revision': event['revision'],
                                             'entry_id': entry['entry_id'], 'receipt_sha256': event['receipt_sha256']})
        db.commit()
        return result
