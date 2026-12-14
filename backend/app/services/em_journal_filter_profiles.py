"""Private named filter collections in list_profiles; no customs state."""
from datetime import date,datetime
import json
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictStr,StrictBool,model_validator,model_serializer
from app.services.em_journal_print_settings import PrintSettings
from app.services.em_journal_preferences import Column,ColumnSettings
from sqlalchemy import text
from app.services.audit import log_event

PROFILE_NAME='__em_journal_filters_v1__'
FORMAT='em_journal_filters_v1'
ID_PATTERN=r'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'

class Filters(BaseModel):
    model_config=ConfigDict(extra='forbid')
    q: StrictStr=Field(max_length=200)
    status: Literal['','draft','validated','frozen','submitted','accepted','rejected','closed']
    date_from: StrictStr=Field(max_length=10)
    date_to: StrictStr=Field(max_length=10)
    sort: Literal['created_at','updated_at','lrn','mrn','last_message_at']
    direction: Literal['asc','desc']
    reading: Literal['all','unread','read']
    @model_validator(mode='after')
    def valid_dates(self):
        for value in (self.date_from,self.date_to):
            if value and date.fromisoformat(value).isoformat()!=value:raise ValueError('ISO date required')
        if self.date_from and self.date_to and self.date_from>self.date_to:raise ValueError('Invalid date range')
        if any(ord(c)<32 for c in self.q):raise ValueError('Single-line search required')
        return self

class ProfileSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    show_count: StrictBool=True
    unique_records: StrictBool=False
    max_records: int=Field(default=50,strict=True,ge=1,le=100)
    record_window: Literal['first','last']='first'
    private: Literal[True]=True
    print_settings: PrintSettings|None=None
    @model_serializer(mode='wrap')
    def preserve_legacy(self,handler):
        value=handler(self)
        if self.print_settings is None:value.pop('print_settings',None)
        return value
    @model_validator(mode='before')
    @classmethod
    def private_boolean(cls,value):
        if isinstance(value,dict) and 'private' in value and value['private'] is not True:raise ValueError('Private boolean required')
        return value

class FilterProfile(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id: StrictStr=Field(pattern=ID_PATTERN)
    name: StrictStr=Field(min_length=1,max_length=80)
    filters: Filters
    settings: ProfileSettings=Field(default_factory=ProfileSettings)
    columns: list[Column]|None=None
    @model_validator(mode='after')
    def clean_name(self):
        if self.name!=self.name.strip() or any(ord(c)<32 for c in self.name):raise ValueError('Trimmed single-line name required')
        if self.columns is not None:ColumnSettings(expected_revision=0,columns=self.columns)
        return self

class ProfileSet(BaseModel):
    model_config=ConfigDict(extra='forbid')
    profiles: list[FilterProfile]=Field(max_length=20)
    active_profile_id: StrictStr|None
    @model_validator(mode='after')
    def unique_and_bound(self):
        if len({p.id for p in self.profiles})!=len(self.profiles) or len({p.name.lower() for p in self.profiles})!=len(self.profiles):
            raise ValueError('Unique IDs and names required')
        if self.active_profile_id is not None and self.active_profile_id not in {p.id for p in self.profiles}:raise ValueError('Unknown active profile')
        return self

class ProfilesPut(ProfileSet):
    expected_revision: int=Field(strict=True,ge=0,le=2147483646)
    expected_client_id: int=Field(strict=True,ge=1)
    expected_actor_user_id: int=Field(strict=True,ge=1)

def row_for(db,cid,uid):
    rows=db.execute(text('SELECT id,is_shared,filters_json FROM list_profiles WHERE client_id=:cid AND owner_user_id=:uid AND name=:name'),dict(cid=cid,uid=uid,name=PROFILE_NAME)).mappings().all()
    if len(rows)>1 or (rows and rows[0]['is_shared']):raise HTTPException(409,'journal_filter_profiles_invalid')
    return rows[0] if rows else None

def document(row):
    if row is None:return dict(format=FORMAT,revision=0,profiles=[],active_profile_id=None)
    try:
        value=row['filters_json'];value=json.loads(value) if isinstance(value,str) else value
        if set(value)!={'format','revision','profiles','active_profile_id'} or value['format']!=FORMAT or type(value['revision']) is not int or not 1<=value['revision']<=2147483647:raise ValueError()
        parsed=ProfileSet(profiles=value['profiles'],active_profile_id=value['active_profile_id'])
        return dict(format=FORMAT,revision=value['revision'],**parsed.model_dump())
    except (ValueError,TypeError):raise HTTPException(409,'journal_filter_profiles_invalid') from None

def get_profiles(db,cid,uid):return dict(client_id=cid,actor_user_id=uid,**document(row_for(db,cid,uid)))

def put_profiles(db,cid,uid,payload,request):
    try:
        if (payload.expected_client_id,payload.expected_actor_user_id)!=(cid,uid):raise HTTPException(403,'journal_filter_profiles_session_changed')
        row=row_for(db,cid,uid);old=document(row)
        if payload.expected_revision!=old['revision']:raise HTTPException(409,'journal_filter_profiles_changed')
        value=dict(format=FORMAT,revision=old['revision']+1,profiles=[p.model_dump() for p in payload.profiles],active_profile_id=payload.active_profile_id)
        encoded=json.dumps(value,sort_keys=True,separators=(',',':'));pg=db.get_bind().dialect.name=='postgresql'
        cast=lambda x:'CAST(:'+x+' AS JSONB)' if pg else ':'+x
        args=dict(cid=cid,uid=uid,name=PROFILE_NAME,value=encoded,now=datetime.utcnow())
        if row is None:
            sql='INSERT INTO list_profiles(client_id,owner_user_id,name,is_shared,filters_json,created_at,updated_at) VALUES(:cid,:uid,:name,false,'+cast('value')+',:now,:now) ON CONFLICT(client_id,owner_user_id,name) DO NOTHING'
        else:
            # CAS against exact stored JSON, including legacy entries without
            # newly optional settings/columns. GET adds defaults without writes.
            stored=row['filters_json']
            args.update(id=row['id'],old=stored if isinstance(stored,str) else json.dumps(stored,sort_keys=True,separators=(',',':')))
            sql='UPDATE list_profiles SET filters_json='+cast('value')+',updated_at=:now WHERE id=:id AND client_id=:cid AND owner_user_id=:uid AND name=:name AND is_shared=false AND filters_json='+cast('old')
        if db.execute(text(sql),args).rowcount!=1:raise HTTPException(409,'journal_filter_profiles_changed')
        log_event(db,'em_journal.filter_profiles.updated',cid,uid,request,dict(format=FORMAT,previous_revision=old['revision'],revision=value['revision'],profile_count=len(value['profiles']),active_profile_id=value['active_profile_id']))
        return dict(client_id=cid,actor_user_id=uid,**value)
    except Exception:
        db.rollback();raise
