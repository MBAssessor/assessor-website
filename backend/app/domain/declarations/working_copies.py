"""Private staff working copies; canonical archive writes remain explicit.

The canonical writer invokes completion immediately before its audit COMMIT.
Neither autosave nor recovery invokes a declaration writer or XML generator.
"""
from datetime import datetime, timezone
from copy import deepcopy
import hashlib
import json
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from sqlalchemy import text

from app.services.audit import log_event

MAX_BYTES = 2_000_000
MAX_RECEIPTS = 50_000
EDITOR_KEYS = {'goods_identity_v1', 'mif_item_invoice_v1', 'mif_non_insurance_costs_v1', 'valuation_fx_context_v1'}


class ContentIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    declaration: dict
    editor_metadata: dict = Field(default_factory=dict)
    xml_sender_role: Literal['declarant', 'representative'] | None = None
    reason: str = Field(default='', max_length=500)
    import_source: dict | None = None
    preparation_source: dict | None = None


class EditorStateIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    date_drafts: dict = Field(default_factory=dict)


class WorkingCopyIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    expected_actor_id: StrictInt = Field(gt=0)
    expected_revision: StrictInt = Field(ge=0)
    profile_id: str = Field(min_length=1, max_length=80)
    mode: Literal['new', 'edit', 'start']
    record_id: StrictInt | None = Field(default=None, gt=0)
    base_dataset_id: StrictInt | None = Field(default=None, gt=0)
    content: ContentIn
    editor_state: EditorStateIn = Field(default_factory=EditorStateIn)

    @model_validator(mode='after')
    def target(self):
        if self.mode == 'new' and (self.record_id is not None or self.base_dataset_id is not None):
            raise ValueError('new_requires_no_record')
        if self.mode != 'new' and self.record_id is None:
            raise ValueError('record_required')
        if self.mode == 'edit' and self.base_dataset_id is None:
            raise ValueError('dataset_required')
        if self.mode == 'start' and self.base_dataset_id is not None:
            raise ValueError('start_requires_empty_record')
        return self


class WorkingCopySaveIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    expected_actor_id: StrictInt = Field(gt=0)
    expected_revision: StrictInt = Field(ge=1)
    expected_payload_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


def _json(value):
    try:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, 'working_copy_json_invalid') from exc
    if len(encoded.encode('utf-8')) > MAX_BYTES:
        raise HTTPException(422, 'working_copy_too_large')
    return encoded


def _sha(value):
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _data(value):
    return json.loads(value) if isinstance(value, str) else value


def _enabled(db):
    value = db.execute(text('SELECT enabled FROM record_working_copy_control WHERE singleton=1')).scalar()
    if value is not True:
        raise HTTPException(503, 'working_copy_disabled')


def _staff(user):
    from app.api.v1.endpoints.record_templates import staff
    staff(user)
    if getattr(user, 'is_active', True) is not True:
        raise HTTPException(403, 'working_copy_actor_inactive')


def _target(db, user, profile_id, mode, record_id, base_dataset_id, *, lock=False):
    from app.api.v1.endpoints.record_templates import template_state
    from app.services.customs_forms import profile
    _staff(user)
    spec = profile(profile_id)
    if spec.get('mode') != 'new_declaration':
        raise HTTPException(422, 'working_copy_profile_unsupported')
    if mode == 'new':
        cid = getattr(user, 'client_id', None)
        if not cid or not db.execute(text('SELECT id FROM clients WHERE id=:id'), {'id': cid}).first():
            raise HTTPException(403, 'working_copy_client_required')
        return cid, True
    record, row, data, tree, can_edit = template_state(db, user, record_id, lock=lock)
    current = bool(record['record_type'] == spec['record_type'] and not record['is_archived']
                   and record['status'] == 'draft' and not record['mrn'])
    if mode == 'start':
        current = current and row is None
    else:
        current = current and can_edit and row['id'] == base_dataset_id
        current = current and data.get('metadata', {}).get('customs_form_id') == profile_id
    return record['client_id'], bool(current)


def _owner(row, user):
    # Bound declarations use the canonical Records ACL, not private staff forks.
    # Unbound new forms remain private until an explicit archive action.
    if not row or (row['record_id'] is None and row['user_id'] != user.id):
        raise HTTPException(404, 'working_copy_not_found')


def _get(db, key, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    return db.execute(text('SELECT * FROM record_working_copies WHERE id=:id' + suffix), {'id': str(key)}).mappings().first()


def _receipt(db, key, user, request_id, action, intent):
    row = db.execute(text('SELECT * FROM record_working_copy_receipts WHERE user_id=:uid AND request_id=:rid'),
                     {'uid': user.id, 'rid': str(request_id)}).mappings().first()
    if not row:
        return None
    if str(row['working_copy_id']) != str(key) or row['action'] != action or row['intent_sha256'] != intent:
        raise HTTPException(409, 'working_copy_request_reused')
    return {**_data(row['response_json']), 'replayed': True}


def _capacity(db, key, *, save=False):
    count = db.execute(text('SELECT count(*) FROM record_working_copy_receipts WHERE working_copy_id=:id'), {'id': str(key)}).scalar_one()
    if count >= MAX_RECEIPTS - (0 if save else 1):
        raise HTTPException(409, 'working_copy_receipt_limit')


def _record_receipt(db, key, user, request_id, action, intent, response):
    db.execute(text('''INSERT INTO record_working_copy_receipts
        (user_id,request_id,working_copy_id,action,intent_sha256,response_json,created_at)
        VALUES(:uid,:rid,:id,:action,:sha,CAST(:response AS jsonb),:now)'''),
        {'uid': user.id, 'rid': str(request_id), 'id': str(key), 'action': action, 'sha': intent,
         'response': _json(response), 'now': datetime.now(timezone.utc)})


def _public(row, *, current, full=False, replayed=False, user=None):
    result = {'id': str(row['id']), 'revision': row['revision'], 'payload_sha256': row['payload_sha256'],
              'saved_at': row['updated_at'].isoformat(), 'replayed': replayed, 'status': row['status'],
              'profile_id': row['profile_id'], 'mode': row['mode'], 'record_id': row['record_id'],
              'client_id': row['client_id'],
              'base_dataset_id': row['base_dataset_id'], 'source_current': bool(current),
              'can_restore': bool(current and row['status'] == 'open')}
    if full:
        content = deepcopy(_data(row['payload_json']))
        # Dates remain visibly pending when another authorised employee resumes
        # this shared record. This is a GET representation only; its stored hash
        # continues to bind the original payload until the next explicit PUT.
        if user is not None:
            remapped = {}
            for key, value in content['editor_state']['date_drafts'].items():
                identity = json.loads(key)
                identity[3] = user.id
                remapped[json.dumps(identity, ensure_ascii=False, separators=(',', ':'))] = value
            content['editor_state']['date_drafts'] = remapped
        result.update(content)
    return result


def inspect_copy(db, key, user):
    _enabled(db); _staff(user)
    row = _get(db, key); _owner(row, user)
    cid, current = _target(db, user, row['profile_id'], row['mode'], row['record_id'], row['base_dataset_id'])
    if cid != row['client_id']:
        raise HTTPException(404, 'working_copy_not_found')
    return _public(row, current=current, full=True, user=user)


def list_copies(db, user, profile_id, mode, record_id=None):
    _enabled(db); _staff(user)
    rows = db.execute(text('''SELECT * FROM record_working_copies WHERE (record_id IS NOT NULL OR user_id=:uid)
        AND profile_id=:profile AND mode=:mode AND record_id IS NOT DISTINCT FROM :rid
        AND status='open' ORDER BY updated_at DESC,id LIMIT 21'''),
        {'uid': user.id, 'profile': profile_id, 'mode': mode, 'rid': record_id}).mappings().all()
    items = []
    for row in rows[:20]:
        cid, current = _target(db, user, profile_id, mode, record_id, row['base_dataset_id'])
        if cid != row['client_id']:
            continue
        items.append(_public(row, current=current))
    return {'items': items, 'has_more': len(rows) > 20}


def put_copy(db, key, user, payload, request):
    body = payload if isinstance(payload, WorkingCopyIn) else WorkingCopyIn.model_validate(payload)
    _enabled(db); _staff(user)
    if body.expected_actor_id != user.id:
        raise HTTPException(409, 'working_copy_actor_changed')
    encoded_body = body.model_dump(mode='json')
    intent = _sha(encoded_body)
    # Lock the canonical record first, even on replay; replay does not require
    # the historical base to remain editable, but always rechecks access.
    cid, current = _target(db, user, body.profile_id, body.mode, body.record_id, body.base_dataset_id, lock=True)
    # Serialize first creation and same-user UUID reuse without a gap-row race.
    db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': 7_265_130_298_198_005})
    old = _get(db, key, lock=True)
    if old:
        _owner(old, user)
        if old['client_id'] != cid:
            raise HTTPException(404, 'working_copy_not_found')
    replay = _receipt(db, key, user, body.request_id, 'put', intent)
    if replay:
        return replay
    if not current:
        raise HTTPException(409, 'working_copy_source_changed')
    if old and (old['status'] != 'open' or any(old[name] != getattr(body, name) for name in ('profile_id', 'mode', 'record_id', 'base_dataset_id'))):
        raise HTTPException(409, 'working_copy_scope_changed')
    if not old and db.execute(text('''SELECT id FROM record_working_copies WHERE status='open' AND (
            (record_id IS NOT NULL AND record_id=:rid) OR
            (record_id IS NULL AND :rid IS NULL AND user_id=:uid AND client_id=:cid AND profile_id=:profile AND mode=:mode)) LIMIT 1'''),
            {'uid': user.id, 'cid': cid, 'profile': body.profile_id, 'mode': body.mode, 'rid': body.record_id}).first():
        raise HTTPException(409, 'existing_working_copy')
    if (old['revision'] if old else 0) != body.expected_revision:
        raise HTTPException(409, 'working_copy_revision_changed')
    from app.services.record_template import clean_tree
    from app.services.customs_forms import inspect
    tree = body.content.declaration
    try:
        if clean_tree(tree) != tree:
            raise ValueError('system_fields')
        inspect(body.profile_id, tree)
    except ValueError as exc:
        raise HTTPException(422, 'working_copy_declaration_invalid') from exc
    if set(body.content.editor_metadata) - EDITOR_KEYS:
        raise HTTPException(422, 'working_copy_editor_metadata_invalid')
    if len(_json(body.editor_state.model_dump()).encode('utf-8')) > 12_000 or len(body.editor_state.date_drafts) > 4:
        raise HTTPException(422, 'working_copy_editor_state_too_large')
    for name, entry in body.editor_state.date_drafts.items():
        try:
            identity = json.loads(name)
            valid = (isinstance(identity, list) and len(identity) == 6 and identity[:4] == [body.record_id, body.profile_id, cid, user.id]
                     and identity[4] in {'principal_date', 'signature_date'} and identity[5] is False
                     and isinstance(entry, dict) and set(entry) == {'base', 'value', 'error'}
                     and all(isinstance(entry[k], str) and len(entry[k]) <= limit for k, limit in [('base', 10), ('value', 10), ('error', 1000)]))
        except (TypeError, ValueError):
            valid = False
        if not valid:
            raise HTTPException(422, 'working_copy_date_draft_owner_invalid')
    data = {'content': body.content.model_dump(mode='json'), 'editor_state': body.editor_state.model_dump(mode='json')}
    encoded = _json(data); digest = _sha(data)
    _capacity(db, key)
    now = datetime.now(timezone.utc)
    if old:
        if old['payload_sha256'] != digest:
            db.execute(text('''UPDATE record_working_copies SET payload_json=CAST(:payload AS jsonb),
                payload_sha256=:sha,revision=revision+1,updated_at=:now WHERE id=:id'''),
                {'payload': encoded, 'sha': digest, 'now': now, 'id': str(key)})
    else:
        db.execute(text('''INSERT INTO record_working_copies
            (id,user_id,client_id,profile_id,mode,record_id,base_dataset_id,revision,payload_json,payload_sha256,status,created_at,updated_at)
            VALUES(:id,:uid,:cid,:profile,:mode,:record,:base,1,CAST(:payload AS jsonb),:sha,'open',:now,:now)'''),
            {'id': str(key), 'uid': user.id, 'cid': cid, 'profile': body.profile_id, 'mode': body.mode,
             'record': body.record_id, 'base': body.base_dataset_id, 'payload': encoded, 'sha': digest, 'now': now})
    row = _get(db, key)
    response = _public(row, current=True)
    _record_receipt(db, key, user, body.request_id, 'put', intent, response)
    log_event(db, 'record.working_copy_saved', cid, user.id, request,
              {'working_copy_id': str(key), 'revision': row['revision'], 'payload_sha256': digest, 'request_id': str(body.request_id)})
    return response


def archive_copy(db, key, user, payload, request):
    body = payload if isinstance(payload, WorkingCopySaveIn) else WorkingCopySaveIn.model_validate(payload)
    _enabled(db); _staff(user)
    if body.expected_actor_id != user.id:
        raise HTTPException(409, 'working_copy_actor_changed')
    initial = _get(db, key); _owner(initial, user)
    cid, current = _target(db, user, initial['profile_id'], initial['mode'], initial['record_id'], initial['base_dataset_id'], lock=True)
    if cid != initial['client_id']:
        raise HTTPException(404, 'working_copy_not_found')
    db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': 7_265_130_298_198_005})
    row = _get(db, key, lock=True); _owner(row, user)
    intent = _sha(body.model_dump(mode='json'))
    replay = _receipt(db, key, user, body.request_id, 'save', intent)
    if replay:
        return replay
    if row['status'] != 'open' or not current:
        raise HTTPException(409, 'working_copy_source_changed')
    if row['revision'] != body.expected_revision or row['payload_sha256'] != body.expected_payload_sha256:
        raise HTTPException(409, 'working_copy_revision_changed')
    data = _data(row['payload_json'])
    if data['editor_state']['date_drafts']:
        raise HTTPException(422, 'working_copy_partial_dates')
    _capacity(db, key, save=True)
    from app.api.v1.endpoints import record_templates as canonical
    content = data['content']
    metadata = content['editor_metadata']
    common = {'profile_id': row['profile_id'], 'declaration': content['declaration'], 'request_id': str(body.request_id), **metadata}
    if content['xml_sender_role'] is not None:
        if 'xml_sender_role' not in canonical.CustomsFormIn.model_fields:
            raise HTTPException(422, 'working_copy_runtime_profile_unavailable')
        common['xml_sender_role'] = content['xml_sender_role']
    if content['import_source'] is not None:
        common['import_source'] = content['import_source']
    if content['preparation_source'] is not None:
        common['preparation_source'] = content['preparation_source']
    response = None

    def completion(record_id):
        nonlocal response
        result = db.execute(text('''SELECT r.id,r.lrn,r.record_type,d.id AS dataset_id FROM records r
            JOIN record_datasets d ON d.record_id=r.id WHERE r.id=:rid ORDER BY d.version_no DESC LIMIT 1'''), {'rid': record_id}).mappings().one()
        now = datetime.now(timezone.utc)
        response = {**_public(row, current=True), 'status': 'closed', 'record_id': result['id'],
                    'can_restore': False, 'dataset_id': result['dataset_id'], 'lrn': result['lrn'], 'record_type': result['record_type'], 'saved_at': now.isoformat()}
        db.execute(text("UPDATE record_working_copies SET status='closed',closed_record_id=:rid,updated_at=:now WHERE id=:id"),
                   {'rid': record_id, 'now': now, 'id': str(key)})
        _record_receipt(db, key, user, body.request_id, 'save', intent, response)

    if row['mode'] == 'edit':
        if content['import_source'] is not None or content['preparation_source'] is not None:
            raise HTTPException(422, 'working_copy_edit_provenance_invalid')
        values = {name: value for name, value in common.items() if name not in {'profile_id', 'request_id'}}
        values.update(base_dataset_id=row['base_dataset_id'], reason=content['reason'])
        canonical._edit_customs_form(row['record_id'], canonical.CustomsFormEdit.model_validate(values), request, db, user, _completion=completion)
    elif row['mode'] == 'start':
        canonical._start_record_form(row['record_id'], canonical.CustomsFormIn.model_validate(common), request, db, user, _completion=completion)
    else:
        canonical._save_customs_form(canonical.CustomsFormIn.model_validate(common), request, db, user, _completion=completion)
    if response is None:
        raise RuntimeError('working_copy_canonical_completion_missing')
    return response
