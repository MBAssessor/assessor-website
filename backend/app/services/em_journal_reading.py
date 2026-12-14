"""Personal message reading only; never a customs acknowledgement."""
from datetime import datetime, timezone
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text, inspect
from app.services.audit import log_event

class ReadingPut(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_client_id: int = Field(strict=True,ge=1)
    expected_actor_user_id: int = Field(strict=True,ge=1)
    expected_revision: int = Field(strict=True,ge=0,le=2147483646)
    expected_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    is_read: StrictBool

def require_reading_schema(db):
    if db.get_bind().dialect.name=='postgresql':
        schema=db.execute(text('SELECT current_schema()')).scalar_one()
        catalog=inspect(db.connection())
        if not catalog.has_table('em_journal_message_reading',schema=schema):
            raise HTTPException(503,'journal_reading_migration_required')

def readings(db,cid,uid,ids):
    if not ids:return {}
    require_reading_schema(db)
    # Bound collection (journal <=100, history <=1000); never interpolate IDs.
    from sqlalchemy import bindparam
    rows=db.execute(text('SELECT message_id,payload_sha256,is_read,revision,updated_at FROM em_journal_message_reading WHERE client_id=:cid AND user_id=:uid AND message_id IN :ids').bindparams(bindparam('ids',expanding=True)),
        dict(cid=cid,uid=uid,ids=list(set(ids)))).mappings()
    return {r['message_id']:dict(r) for r in rows}

def view(row,sha):
    # Changed content must not inherit a read acknowledgement. Keep its revision
    # so an explicit new acknowledgement can replace the old personal marker.
    return dict(is_read=bool(row and row['payload_sha256']==sha and row['is_read']),
        revision=row['revision'] if row else 0)

def put_reading(db,cid,uid,message,payload,request):
    try:
        if (payload.expected_client_id,payload.expected_actor_user_id)!=(cid,uid):
            raise HTTPException(403,'journal_reading_session_changed')
        if message.payload_sha256!=payload.expected_sha256:
            raise HTTPException(409,'journal_message_changed')
        old=readings(db,cid,uid,[message.id]).get(message.id)
        if (old['revision'] if old else 0)!=payload.expected_revision:
            raise HTTPException(409,'journal_reading_changed')
        args=dict(cid=cid,uid=uid,mid=message.id,sha=payload.expected_sha256,
            read=payload.is_read,revision=payload.expected_revision+1,
            old=payload.expected_revision,now=datetime.now(timezone.utc))
        if old is None:
            sql='INSERT INTO em_journal_message_reading(client_id,user_id,message_id,payload_sha256,is_read,revision,updated_at) VALUES(:cid,:uid,:mid,:sha,:read,:revision,:now) ON CONFLICT(client_id,user_id,message_id) DO NOTHING'
        else:
            sql='UPDATE em_journal_message_reading SET payload_sha256=:sha,is_read=:read,revision=:revision,updated_at=:now WHERE client_id=:cid AND user_id=:uid AND message_id=:mid AND revision=:old'
        if db.execute(text(sql),args).rowcount!=1:
            raise HTTPException(409,'journal_reading_changed')
        log_event(db,'em_journal.message.reading.updated',cid,uid,request,
            dict(message_id=message.id,submission_id=message.order_submission_id,
                payload_sha256=payload.expected_sha256,is_read=payload.is_read,
                previous_revision=payload.expected_revision,revision=args['revision']))
        return dict(client_id=cid,actor_user_id=uid,message_id=message.id,
            submission_id=message.order_submission_id,sha256=payload.expected_sha256,
            is_read=payload.is_read,revision=args['revision'])
    except Exception:
        db.rollback();raise
