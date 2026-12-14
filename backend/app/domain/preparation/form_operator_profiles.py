"""Tenant/owner-scoped form preferences, deliberately separate from customs auth."""
from __future__ import annotations
from hashlib import sha256
import json
from typing import Literal
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from app.services.audit import log_event
from app.schemas.form_operator_binding import OperatorBinding as Binding
from app.schemas.party_registry import PartySnapshot


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)


class Company(Strict):
    name: str = Field(min_length=1, max_length=200)
    eori: str = Field(pattern=r'^[A-Z]{2}[!-~]{1,15}$')
    country: str = Field(default='', pattern=r'^(?:[A-Z]{2})?$')
    city: str = Field(default='', max_length=100)
    street: str = Field(default='', max_length=200)
    postcode: str = Field(default='', max_length=35)


class Operator(Strict):
    name: str = Field(min_length=1, max_length=70)
    email: str = Field(pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$', max_length=256)
    phone: str = Field(default='', max_length=50)


class Evidence(Strict):
    label: str = Field(min_length=1, max_length=255)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class Profile(Strict):
    label: str = Field(min_length=1, max_length=120)
    company: Company
    operator: Operator
    source_kind: Literal['user_evidence', 'operator_entry']
    evidence: list[Evidence] = Field(default_factory=list, max_length=10)


class SaveProfile(Strict):
    request_id: str = Field(pattern=r'^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$')
    expected_actor_id: int = Field(gt=0)
    expected_client_id: int = Field(gt=0)
    environment: Literal['test', 'prod']
    expected_version: int = Field(ge=0)
    active: bool = False
    profile: Profile


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def staff(actor):
    if not actor or not actor.is_active or not actor.role or actor.role.name not in {'admin', 'manager'}:
        raise HTTPException(403, 'form_operator_access_denied')


def ready(db):
    return db.execute(text("SELECT to_regclass('form_operator_profiles') IS NOT NULL")).scalar_one()


def _row(db, actor, key, lock=False):
    staff(actor)
    try: key=str(UUID(str(key)))
    except ValueError: raise HTTPException(404, 'form_operator_not_found') from None
    row=db.execute(text('SELECT * FROM form_operator_profiles WHERE id=cast(:id as uuid) AND client_id=:cid AND owner_user_id=:uid'+(' FOR UPDATE' if lock else '')),
        {'id':key,'cid':actor.client_id,'uid':actor.id}).mappings().first()
    if not row: raise HTTPException(404, 'form_operator_not_found')
    return row


def public(row):
    raw=row['profile_json'];raw=json.loads(raw) if isinstance(raw,str) else raw
    profile=Profile.model_validate(raw).model_dump(mode='json')
    if digest(profile)!=row['profile_sha256']:raise HTTPException(409,'form_operator_integrity_failed')
    missing=[f'company.{key}' for key in ['country','city','street','postcode'] if not profile['company'][key]]
    if not profile['operator']['phone']:missing.append('operator.phone')
    snapshot=PartySnapshot.model_validate({**profile['company'],'registry_kind':'lt' if profile['company']['country']=='LT' else 'foreign',
        'details':{'representative_name':profile['operator']['name'],'representative_phone':profile['operator']['phone'],'representative_email':profile['operator']['email']}}).model_dump()
    return {'id':str(row['id']),'environment':row['environment'],'version':row['version'],'sha256':row['profile_sha256'],'party_snapshot':snapshot,
            'active':row['active'],'profile':profile,'missing':missing,'authenticated_to_customs':False,'can_sign':False,'can_send':False}


def list_profiles(db, actor, environment):
    staff(actor)
    if environment not in {'test','prod'}:raise HTTPException(422,'form_operator_environment_required')
    if not ready(db):return {'environment':environment,'actor_id':actor.id,'client_id':actor.client_id,'items':[],'issue':'form_operator_migration_required','can_sign':False,'can_send':False}
    rows=db.execute(text('SELECT * FROM form_operator_profiles WHERE client_id=:cid AND owner_user_id=:uid AND environment=:env ORDER BY updated_at DESC,id LIMIT 101'),
                    {'cid':actor.client_id,'uid':actor.id,'env':environment}).mappings().all()
    return {'environment':environment,'actor_id':actor.id,'client_id':actor.client_id,'items':[public(r) for r in rows[:100]],'has_more':len(rows)>100,'can_sign':False,'can_send':False}


def save_profile(db, actor, payload, request, key=None):
    staff(actor)
    if (payload.expected_actor_id,payload.expected_client_id)!=(actor.id,actor.client_id):
        raise HTTPException(409,'form_operator_actor_changed')
    if not ready(db):raise HTTPException(409,'form_operator_migration_required')
    profile=payload.profile.model_dump(mode='json');signature=digest(profile)
    if key is None:
        if payload.expected_version!=0:raise HTTPException(409,'form_operator_version_changed')
        key=payload.request_id
        exists=db.execute(text('SELECT id FROM form_operator_profiles WHERE id=cast(:id as uuid)'),{'id':key}).first()
        if exists:
            previous=_row(db,actor,key,lock=True)
            if (previous['environment'],previous['version'],previous['active'],previous['profile_sha256'])!=(payload.environment,1,payload.active,signature):
                raise HTTPException(409,'form_operator_request_changed')
            return public(previous)
        db.execute(text('''INSERT INTO form_operator_profiles(id,client_id,owner_user_id,environment,version,active,profile_json,profile_sha256,updated_by_user_id)
          VALUES(cast(:id as uuid),:cid,:uid,:env,1,:active,cast(:data as jsonb),:sha,:uid)'''),
          {'id':key,'cid':actor.client_id,'uid':actor.id,'env':payload.environment,'active':payload.active,'data':json.dumps(profile,ensure_ascii=False),'sha':signature})
        version=1
    else:
        previous=_row(db,actor,key,lock=True)
        if previous['environment']!=payload.environment:raise HTTPException(409,'form_operator_environment_immutable')
        if previous['version']!=payload.expected_version:raise HTTPException(409,'form_operator_version_changed')
        key=str(previous['id']);version=previous['version']+1
        db.execute(text('''UPDATE form_operator_profiles SET version=:ver,active=:active,profile_json=cast(:data as jsonb),
          profile_sha256=:sha,updated_at=now(),updated_by_user_id=:uid WHERE id=cast(:id as uuid)'''),
          {'id':key,'ver':version,'active':payload.active,'data':json.dumps(profile,ensure_ascii=False),'sha':signature,'uid':actor.id})
    log_event(db,'form_operator.profile_saved',actor.client_id,actor.id,request,
              {'profile_id':key,'environment':payload.environment,'version':version,'profile_sha256':signature,'source_kind':profile['source_kind'],'form_entry_only':True},commit=False)
    result=public(_row(db,actor,key));db.commit();return result


def binding(tree):
    return (tree or {}).get('paper_data',{}).get('operator_binding')


def validate_binding(db, actor, tree, before=None):
    """Validate a newly selected profile; an unchanged historical receipt stays historical."""
    value=binding(tree)
    if value==binding(before):return None
    if value is None:return {'before':binding(before),'after':None}
    try:b=Binding.model_validate(value)
    except ValueError:raise HTTPException(422,'form_operator_binding_invalid') from None
    if not ready(db):raise HTTPException(409,'form_operator_migration_required')
    row=_row(db,actor,b.profile_id,lock=True);p=public(row)
    if not p['active'] or (p['environment'],p['version'],p['sha256'])!=(b.environment,b.profile_version,b.profile_sha256):
        raise HTTPException(409,'form_operator_profile_changed')
    participants=[n for n in tree.get('children',[]) if n['tag']==b.target_role]
    if len(participants)!=1:raise HTTPException(422,'form_operator_target_missing')
    node=participants[0]
    eori=[n.get('text','') for n in node.get('children',[]) if n['tag']=='identificationNumber']
    if eori!=[p['profile']['company']['eori']]:raise HTTPException(422,'form_operator_identity_mismatch')
    snapshot=node.get('registry_snapshot') or {}
    if any(snapshot.get(k,'')!=v for k,v in p['profile']['company'].items()):
        raise HTTPException(422,'form_operator_snapshot_mismatch')
    contacts=[n for n in node.get('children',[]) if n['tag']=='ContactPerson']
    if len(contacts)!=1:raise HTTPException(422,'form_operator_contact_mismatch')
    fields={n['tag']:n.get('text','') for n in contacts[0].get('children',[])}
    if any(fields.get(k,'')!=p['profile']['operator'][v] for k,v in [('name','name'),('eMailAddress','email'),('phoneNumber','phone')]):
        raise HTTPException(422,'form_operator_contact_mismatch')
    return {'before':binding(before),'after':value}


def audit_binding(db,actor,request,tree,before=None,record_id=None):
    change=validate_binding(db,actor,tree,before)
    if change is not None:
        log_event(db,'form_operator.binding_changed',actor.client_id,actor.id,request,{**change,'record_id':record_id,'form_entry_only':True,'can_sign':False,'can_send':False},commit=False)
