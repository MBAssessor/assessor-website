"""Immutable release/source-change feed and durable, per-staff delivery.

Feed changes never activate legal rules. DB receipt is written only after the
browser reports visible display; a short lease prevents parallel tabs showing
the same notice. Undelivered claims can be recovered after expiry.
"""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID
import json

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from app.services.audit import log_event

FEED = Path(__file__).resolve().parents[1]/'customs/reference/instruction-notices-v1.json'
HOSTS = {'www.e-tar.lt','eur-lex.europa.eu','publications.europa.eu','mano.muitine.lt'}

class Notice(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    id:str=Field(pattern=r'^[a-f0-9]{64}$')
    kind:Literal['release','source_change']
    title:str=Field(min_length=1,max_length=160)
    message:str=Field(min_length=1,max_length=2500)
    published_at:str=Field(max_length=40)
    source_url:str=Field(default='',max_length=2000)
    source_sha256:str=Field(default='',pattern=r'^(?:[a-f0-9]{64})?$')
    review_state:Literal['release_information','pending_review']

def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def validate_notice(raw):
    notice=Notice.model_validate(raw).model_dump()
    identity={k:v for k,v in notice.items() if k!='id'}
    if digest(identity)!=notice['id']:raise ValueError('instruction_notice_integrity_mismatch')
    stamp=datetime.fromisoformat(notice['published_at'].replace('Z','+00:00'))
    if stamp.tzinfo is None:raise ValueError('instruction_notice_timezone_required')
    if notice['source_url']:
        parts=urlsplit(notice['source_url'])
        if parts.scheme!='https' or parts.hostname not in HOSTS or parts.username or parts.password or parts.port not in (None,443):
            raise ValueError('instruction_notice_source_invalid')
    if notice['kind']=='source_change' and (not notice['source_url'] or not notice['source_sha256'] or notice['review_state']!='pending_review'):
        raise ValueError('instruction_notice_source_evidence_required')
    return notice

def load_feed():
    raw=FEED.read_bytes()
    if len(raw)>2_000_000:raise ValueError('instruction_notice_feed_too_large')
    feed=json.loads(raw)
    if set(feed)!={'contract_version','items'} or feed['contract_version']!=1 or not isinstance(feed['items'],list) or len(feed['items'])>500:
        raise ValueError('instruction_notice_feed_invalid')
    values=[validate_notice(v) for v in feed['items']]
    if len({v['id'] for v in values})!=len(values):raise ValueError('instruction_notice_duplicate_id')
    return sorted(values,key=lambda v:(v['published_at'],v['id']))

class Claim(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    delivery_id:str=Field(pattern=r'^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$')
    expected_actor_id:int=Field(gt=0)
    expected_client_id:int=Field(gt=0)

class Displayed(Claim):
    notice_ids:list[str]=Field(min_length=1,max_length=20)

def guard(db,actor,payload):
    if not actor.is_active or not actor.role or actor.role.name not in {'admin','manager'}:
        raise HTTPException(403,'instruction_notice_staff_required')
    if (actor.id,actor.client_id)!=(payload.expected_actor_id,payload.expected_client_id):
        raise HTTPException(409,'instruction_notice_actor_changed')
    if db.bind.dialect.name!='postgresql':raise HTTPException(503,'instruction_notice_postgresql_required')
    if not db.execute(text("SELECT to_regclass('instruction_notice_receipts') IS NOT NULL")).scalar_one():
        raise HTTPException(503,'instruction_notice_migration_required')
    db.execute(text('SELECT pg_advisory_xact_lock(hashtext(:namespace),hashtext(:owner))'),
               {'namespace':'instruction_notice_receipts','owner':str(actor.client_id)+':'+str(actor.id)})

def _feed():
    try:return load_feed()
    except (OSError,ValueError,TypeError,KeyError) as exc:
        raise HTTPException(503,'instruction_notice_feed_unavailable') from exc

def claim(db,actor,payload,request):
    guard(db,actor,payload);items=[]
    for notice in _feed():
        if datetime.fromisoformat(notice['published_at'].replace('Z','+00:00'))>datetime.now(timezone.utc):continue
        row=db.execute(text('''INSERT INTO instruction_notice_receipts
            (client_id,user_id,notice_id,delivery_id,leased_until)
            VALUES(:cid,:uid,:nid,cast(:delivery as uuid),now()+interval '2 minutes')
            ON CONFLICT(client_id,user_id,notice_id) DO UPDATE
            SET delivery_id=excluded.delivery_id,leased_until=excluded.leased_until
            WHERE instruction_notice_receipts.displayed_at IS NULL
              AND (instruction_notice_receipts.leased_until<now()
                   OR instruction_notice_receipts.delivery_id=excluded.delivery_id)
            RETURNING notice_id'''),{'cid':actor.client_id,'uid':actor.id,'nid':notice['id'],'delivery':payload.delivery_id}).first()
        if row:items.append(notice)
        if len(items)==20:break
    if items:
        log_event(db=db,event_type='instruction_notice.delivery_claimed',client_id=actor.client_id,user_id=actor.id,
                  request=request,meta_dict={'notice_ids':[n['id'] for n in items],'delivery_id':payload.delivery_id},commit=False)
    db.commit()
    return {'contract_version':1,'actor_id':actor.id,'client_id':actor.client_id,'delivery_id':payload.delivery_id,
            'items':items,'displayed':False,'rules_changed':False}

def displayed(db,actor,payload,request):
    guard(db,actor,payload)
    notices={n['id']:n for n in _feed()}
    ids=payload.notice_ids
    if len(set(ids))!=len(ids) or any(n not in notices for n in ids):raise HTTPException(422,'instruction_notice_unknown_id')
    changed=[]
    for notice_id in ids:
        row=db.execute(text('''SELECT delivery_id,displayed_at,leased_until>now() AS live
            FROM instruction_notice_receipts WHERE client_id=:cid AND user_id=:uid AND notice_id=:nid FOR UPDATE'''),
            {'cid':actor.client_id,'uid':actor.id,'nid':notice_id}).mappings().first()
        if not row or str(row['delivery_id'])!=payload.delivery_id:
            raise HTTPException(409,'instruction_notice_claim_changed')
        if row['displayed_at'] is not None:continue
        if not row['live']:raise HTTPException(409,'instruction_notice_claim_expired')
        db.execute(text('''UPDATE instruction_notice_receipts SET displayed_at=now()
                          WHERE client_id=:cid AND user_id=:uid AND notice_id=:nid'''),
                   {'cid':actor.client_id,'uid':actor.id,'nid':notice_id})
        changed.append(notice_id)
    if changed:
        log_event(db=db,event_type='instruction_notice.displayed',client_id=actor.client_id,user_id=actor.id,
                  request=request,meta_dict={'notice_ids':changed,'delivery_id':payload.delivery_id},commit=False)
    db.commit()
    return {'actor_id':actor.id,'client_id':actor.client_id,'displayed':True,'notice_ids':ids,'rules_changed':False}
