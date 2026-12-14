"""Private EM presentation preferences in the existing list_profiles store."""
from datetime import datetime
import json
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from typing import Literal
from sqlalchemy import text
from app.services.audit import log_event

PROFILE_NAME = '__em_journal_columns_v1__'
FORMAT = 'em_journal_columns_v1'
IDS = ('open','lrn','mrn','type','created','transport','response','process','consignor','consignee','declarant','office','responseDate')
CURRENT_IDS = IDS + ('carrier',)

class Column(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: Literal['open','lrn','mrn','type','created','transport','response','process','consignor','consignee','declarant','office','responseDate','carrier']
    visible: StrictBool
    width: int = Field(strict=True,ge=30,le=640)
    wrap: StrictBool

class ColumnSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(strict=True,ge=0,le=2147483647)
    columns: list[Column] = Field(min_length=13,max_length=14)

    @model_validator(mode='after')
    def complete(self):
        ids={c.id for c in self.columns}
        if len(ids)!=len(self.columns) or ids not in (set(IDS),set(CURRENT_IDS)) or not any(c.visible for c in self.columns):
            raise ValueError('Complete unique columns with at least one visible column required')
        return self

class ColumnsPut(ColumnSettings):
    expected_revision: int = Field(strict=True,ge=0,le=2147483646)
    expected_client_id: int = Field(strict=True,ge=1)
    expected_actor_user_id: int = Field(strict=True,ge=1)

def row_for(db,client_id,user_id):
    rows=db.execute(text('SELECT id,is_shared,filters_json FROM list_profiles WHERE client_id=:cid AND owner_user_id=:uid AND name=:name'),
        {'cid':client_id,'uid':user_id,'name':PROFILE_NAME}).mappings().all()
    if len(rows)>1 or (rows and rows[0]['is_shared']):raise HTTPException(409,'journal_preferences_invalid')
    return rows[0] if rows else None

def document(row):
    if row is None:return {'format':FORMAT,'revision':0,'columns':None}
    try:
        value=row['filters_json'];value=json.loads(value) if isinstance(value,str) else value
        if set(value)!={'format','revision','columns'} or value['format']!=FORMAT:raise ValueError()
        parsed=ColumnSettings(expected_revision=value['revision'],columns=value['columns'])
        if parsed.expected_revision<1:raise ValueError()
        return {'format':FORMAT,'revision':parsed.expected_revision,'columns':[c.model_dump() for c in parsed.columns]}
    except (TypeError,ValueError):raise HTTPException(409,'journal_preferences_invalid') from None

def get_columns(db,client_id,user_id):
    return dict(client_id=client_id,actor_user_id=user_id,**document(row_for(db,client_id,user_id)))

def put_columns(db,client_id,user_id,payload,request):
    try:
        if (payload.expected_client_id,payload.expected_actor_user_id)!=(client_id,user_id):
            raise HTTPException(403,'journal_preferences_session_changed')
        row=row_for(db,client_id,user_id);old=document(row)
        if old['revision']!=payload.expected_revision:raise HTTPException(409,'journal_preferences_changed')
        value={'format':FORMAT,'revision':payload.expected_revision+1,'columns':[c.model_dump() for c in payload.columns]}
        encoded=json.dumps(value,sort_keys=True,separators=(',',':'))
        pg=db.get_bind().dialect.name=='postgresql'
        cast=lambda name:'CAST(:'+name+' AS JSONB)' if pg else ':'+name
        args={'cid':client_id,'uid':user_id,'name':PROFILE_NAME,'value':encoded,'now':datetime.utcnow()}
        if row is None:
            statement='INSERT INTO list_profiles(client_id,owner_user_id,name,is_shared,filters_json,created_at,updated_at) VALUES(:cid,:uid,:name,false,'+cast('value')+',:now,:now) ON CONFLICT(client_id,owner_user_id,name) DO NOTHING'
        else:
            stored=row['filters_json']
            args.update(id=row['id'],old=stored if isinstance(stored,str) else json.dumps(stored,sort_keys=True,separators=(',',':')))
            statement='UPDATE list_profiles SET filters_json='+cast('value')+',updated_at=:now WHERE id=:id AND client_id=:cid AND owner_user_id=:uid AND name=:name AND is_shared=false AND filters_json='+cast('old')
        if db.execute(text(statement),args).rowcount!=1:raise HTTPException(409,'journal_preferences_changed')
        # Existing logger commits both the pending preference write and audit.
        log_event(db,'em_journal.columns.updated',client_id,user_id,request,
            {'format':FORMAT,'previous_revision':payload.expected_revision,'revision':value['revision']})
        return dict(client_id=client_id,actor_user_id=user_id,**value)
    except Exception:
        db.rollback();raise
