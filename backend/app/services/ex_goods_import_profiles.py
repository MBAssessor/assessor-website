"""Private import configurations in the existing profile store, never goods data."""
from datetime import datetime, timezone
import json
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator
from sqlalchemy import text
from app.services.ex_goods_import import FIELDS
from app.services.ex_goods_groups import group_field
from app.services.audit import log_event

NAME='__ex_goods_import_v1__'
class ImportProfile(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    name:str=Field(min_length=1,max_length=80)
    mapping:dict[str,StrictInt]
    constants:dict[str,str]=Field(default_factory=dict,max_length=60)
    first_row_is_header:StrictBool=True
    encoding:Literal['utf-8-sig','cp1257']='utf-8-sig'
    @model_validator(mode='after')
    def valid(self):
        if not self.name.strip() or self.name!=self.name.strip() or any(ord(c)<32 for c in self.name):raise ValueError('Invalid name')
        if any(k not in FIELDS and not group_field(k) for k in (set(self.mapping)|set(self.constants))) or set(self.mapping)&set(self.constants):raise ValueError('Unknown or conflicting field')
        if any(not 0<=v<60 for v in self.mapping.values()) or len(set(self.mapping.values()))!=len(self.mapping):raise ValueError('Invalid columns')
        if any(not v.strip() or len(v)>512 for v in self.constants.values()):raise ValueError('Invalid constant')
        return self
class ProfilesPut(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    expected_revision:int=Field(ge=0,le=2147483646)
    expected_client_id:int=Field(ge=1)
    expected_actor_user_id:int=Field(ge=1)
    profiles:list[ImportProfile]=Field(max_length=20)
    @model_validator(mode='after')
    def unique(self):
        if len({p.name.casefold() for p in self.profiles})!=len(self.profiles):raise ValueError('Duplicate profile names')
        return self
def row_for(db,cid,uid):
    rows=db.execute(text('SELECT id,is_shared,filters_json FROM list_profiles WHERE client_id=:cid AND owner_user_id=:uid AND name=:name'),dict(cid=cid,uid=uid,name=NAME)).mappings().all()
    if len(rows)>1 or rows and rows[0]['is_shared']:raise HTTPException(409,'Importo profilių saugyklos konfliktas.')
    return rows[0] if rows else None
def document(row):
    if row is None:return dict(format='ex_goods_import_v1',revision=0,profiles=[])
    try:
        data=row['filters_json'];data=json.loads(data) if isinstance(data,str) else data
        if set(data)!={'format','revision','profiles'} or data['format']!='ex_goods_import_v1' or type(data['revision']) is not int or not 1<=data['revision']<=2147483647:raise ValueError()
        parsed=ProfilesPut(expected_revision=data['revision']-1,expected_client_id=1,expected_actor_user_id=1,profiles=data['profiles'])
        return dict(format=data['format'],revision=data['revision'],profiles=[p.model_dump() for p in parsed.profiles])
    except (ValueError,TypeError,KeyError):raise HTTPException(409,'Importo profilių duomenys netinkami; jie neperrašyti.') from None
def get_profiles(db,cid,uid):return dict(client_id=cid,actor_user_id=uid,**document(row_for(db,cid,uid)))
def put_profiles(db,cid,uid,payload,request):
    try:
        if (payload.expected_client_id,payload.expected_actor_user_id)!=(cid,uid):raise HTTPException(403,'Pasikeitė naudotojo aplinka.')
        row=row_for(db,cid,uid);old=document(row)
        if old['revision']!=payload.expected_revision:raise HTTPException(409,'Importo profilį pakeitė kita sesija. Atnaujinkite profilius.')
        value=dict(format='ex_goods_import_v1',revision=old['revision']+1,profiles=[p.model_dump() for p in payload.profiles])
        args=dict(cid=cid,uid=uid,name=NAME,value=json.dumps(value,sort_keys=True,separators=(',',':')),now=datetime.now(timezone.utc))
        cast=lambda key:'CAST(:'+key+' AS JSONB)' if db.get_bind().dialect.name=='postgresql' else ':'+key
        if row is None:
            sql='INSERT INTO list_profiles(client_id,owner_user_id,name,is_shared,filters_json,created_at,updated_at) VALUES(:cid,:uid,:name,false,'+cast('value')+',:now,:now) ON CONFLICT(client_id,owner_user_id,name) DO NOTHING'
        else:
            stored=row['filters_json'];args.update(id=row['id'],old=stored if isinstance(stored,str) else json.dumps(stored,sort_keys=True,separators=(',',':')))
            sql='UPDATE list_profiles SET filters_json='+cast('value')+',updated_at=:now WHERE id=:id AND client_id=:cid AND owner_user_id=:uid AND name=:name AND is_shared=false AND filters_json='+cast('old')
        if db.execute(text(sql),args).rowcount!=1:raise HTTPException(409,'Importo profilį pakeitė kita sesija; pakeitimai neperrašyti.')
        log_event(db,'ex_goods_import.profiles.updated',cid,uid,request,dict(previous_revision=old['revision'],revision=value['revision'],profile_count=len(value['profiles'])))
        return dict(client_id=cid,actor_user_id=uid,**value)
    except Exception:db.rollback();raise
