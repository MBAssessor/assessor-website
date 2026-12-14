"""Archive relationships; source identifiers never overwrite the internal LRN."""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from app.core.deps import get_current_user, get_db
from app.api.v1.endpoints.records import _ensure_record_scope_or_404, _require_records_access, _is_admin_or_manager
from app.services.audit import log_event

router = APIRouter()


class LinksIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: int = Field(ge=0)
    source_lrn: str | None = Field(default=None, max_length=64)
    source_lrn_origin: Literal['manual', 'xml', 'filename'] | None = None
    representative_name: str | None = Field(default=None, max_length=255)
    representative_eori: str | None = Field(default=None, max_length=64)
    representation_status: Literal['2', '3'] | None = None
    order_id: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode='after')
    def source_consistent(self):
        if bool(self.source_lrn) != bool(self.source_lrn_origin):
            raise ValueError('Šaltinio LRN ir jo kilmę nurodykite kartu.')
        return self


def scope(db, user, rid):
    _require_records_access(user)
    return _ensure_record_scope_or_404(db, record_id=rid, current_user=user)


def read_links(db, rid):
    row = db.execute(text('SELECT * FROM record_links WHERE record_id=:rid'), {'rid':rid}).mappings().first()
    result = dict(row) if row else {'record_id':rid, 'version':0}
    result['order_no'] = None
    if result.get('order_id'):
        result['order_no'] = db.execute(text('''SELECT o.order_no FROM orders o
            JOIN records r ON r.client_id=o.client_id WHERE r.id=:rid AND o.id=:oid'''),
            {'rid':rid,'oid':result['order_id']}).scalar()
    return result


@router.get('/records/{record_id}/links')
def get_links(record_id: int, db=Depends(get_db), current_user=Depends(get_current_user)):
    record = scope(db,current_user,record_id)
    result = read_links(db,record_id)
    result['client_name'] = db.execute(text('SELECT name FROM clients WHERE id=:cid'), {'cid':record['client_id']}).scalar()
    result['can_edit'] = _is_admin_or_manager(current_user) and not record['is_archived']
    return result


@router.get('/records/{record_id}/link-options')
def link_options(record_id: int, q: str = Query(default='', max_length=100), db=Depends(get_db), current_user=Depends(get_current_user)):
    record = scope(db,current_user,record_id)
    # Bound, same-client search; no automatic assignment based on matching EORI.
    rows = db.execute(text('''SELECT id,order_no,title FROM orders WHERE client_id=:cid
        AND (LOWER(order_no) LIKE :q OR LOWER(title) LIKE :q)
        ORDER BY id DESC LIMIT 50'''), {'cid':record['client_id'],'q':'%'+q.lower()+'%'}).mappings().all()
    return [dict(row) for row in rows]


@router.put('/records/{record_id}/links')
def update_links(record_id: int, payload: LinksIn, request: Request, db=Depends(get_db), current_user=Depends(get_current_user)):
    if not _is_admin_or_manager(current_user):
        raise HTTPException(403, 'Šį veiksmą gali atlikti administratorius arba vadybininkas.')
    scope(db,current_user,record_id)
    lock = ' FOR UPDATE' if db.get_bind().dialect.name == 'postgresql' else ''
    record = db.execute(text('SELECT client_id,is_archived FROM records WHERE id=:rid'+lock), {'rid':record_id}).mappings().one()
    if record['is_archived']:
        raise HTTPException(409, 'Archyvuoto įrašo keisti negalima.')
    if payload.order_id is not None:
        order = db.execute(text('SELECT id FROM orders WHERE id=:oid AND client_id=:cid'),
                           {'oid':payload.order_id,'cid':record['client_id']}).first()
        if not order:
            raise HTTPException(422, 'Užsakymas nerastas arba priklauso kitam klientui.')
    before = read_links(db,record_id)
    if before['version'] != payload.version:
        raise HTTPException(409, 'Įrašą jau pakeitė kitas naudotojas. Atnaujinkite kortelę ir peržiūrėkite pakeitimus.')
    values = payload.model_dump(exclude={'version','reason'})
    values = {key:(value or None) for key,value in values.items()}
    if all(before.get(k)==v for k,v in values.items()):
        return get_links(record_id,db,current_user)
    values.update(rid=record_id, version=payload.version+1, previous=payload.version,
                  updated_at=datetime.now(timezone.utc), updated_by_user_id=current_user.id)
    columns = ['source_lrn','source_lrn_origin','representative_name','representative_eori','representation_status','order_id','version','updated_at','updated_by_user_id']
    if payload.version == 0:
        changed = db.execute(text('INSERT INTO record_links (record_id,'+','.join(columns)+') VALUES (:rid,'+
            ','.join(':'+c for c in columns)+') ON CONFLICT (record_id) DO NOTHING'),values).rowcount
    else:
        changed = db.execute(text('UPDATE record_links SET '+','.join(c+'=:'+c for c in columns)+
            ' WHERE record_id=:rid AND version=:previous'),values).rowcount
    if changed != 1:
        raise HTTPException(409, 'Duomenys pasikeitė. Atnaujinkite kortelę.')
    log_event(db,'record.links_updated',record['client_id'],current_user.id,request,
              {'record_id':record_id,'reason':payload.reason,'before':{c:before.get(c) for c in columns if c not in ('updated_at',)},
               'after':{c:values[c] for c in columns if c not in ('updated_at',)}})
    return get_links(record_id,db,current_user)
