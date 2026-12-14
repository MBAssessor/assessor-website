"""Read-only EX projection over existing Records, transports and messages.

No correlation by LRN/MRN, network calls, state transitions or payload paths in DTOs.
Journal history is visible to active staff in the same client; actor identity is
derived from the session, never from query parameters. It grants no send rights.
"""
from datetime import date, datetime, timezone
import hashlib
import json
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, Request
from sqlalchemy import select, text, inspect
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.models.order_submission import OrderSubmission
from app.domain.bap.manual_summary import load_summaries, expressions
from app.domain.submissions.order_submission_messages_repo import (
    list_submission_messages, get_submission_message, get_message_payload_bytes,
    _messages_base_dir, _backend_root,
)

router = APIRouter(prefix="/v1/admin/em_journal")

from app.services.em_journal_preferences import ColumnsPut, get_columns, put_columns
from app.services.em_journal_filter_profiles import ProfilesPut, get_profiles, put_profiles
from app.services.em_journal_reading import ReadingPut, readings, view as reading_view, put_reading, require_reading_schema



def require_owner_schema(db):
    """A model declaration cannot upgrade an existing database.

    Refuse an absent/incomplete owner schema. This is a read compatibility
    check, never a migration-ledger or PostgreSQL-version acceptance claim.
    """
    if db.get_bind().dialect.name != "postgresql":
        return
    view=inspect(db.connection())
    if not view.has_table("order_submissions"):
        raise HTTPException(503,"journal_owner_migration_required")
    columns={x['name']:x for x in view.get_columns("order_submissions")}
    fks=view.get_foreign_keys("order_submissions")
    norm=lambda value:re.sub(r'[\s()]','',str(value).lower())
    checks={x['name']:norm(x['sqltext']) for x in view.get_check_constraints("order_submissions")}
    indexes=view.get_indexes("order_submissions")
    schema=db.execute(text('SELECT current_schema()')).scalar_one()
    valid=("record_submission_id" in columns and columns['order_id']['nullable'] and
        any(x['constrained_columns']==['record_submission_id'] and
            x['referred_table']=='record_submissions' and x['referred_columns']==['id'] and
            x.get('referred_schema') in {None,schema} and
            x.get('options',{}).get('ondelete')=='RESTRICT' for x in fks) and
        checks.get('transport_exactly_one_owner')=='order_idisnotnullandrecord_submission_idisnullororder_idisnullandrecord_submission_idisnotnull' and
        checks.get('transport_archive_no_retry')=='record_submission_idisnullormax_retries=0andretry_count=0andnext_retry_atisnullandnext_poll_atisnull' and
        any(x['name']=='ux_transport_record_source' and x.get('unique') and
            x['column_names']==['record_submission_id'] and
            norm(x.get('dialect_options',{}).get('postgresql_where','')) in {
                'record_submission_idisnotnull',
                'record_submission_idisnotnullandmanual_root_submission_idisnull'} for x in indexes))
    if not valid:
        raise HTTPException(503,"journal_owner_migration_required")


def staff(user=Depends(get_current_user)):
    if not user.is_active or not user.client_id or getattr(user.role, "name", None) not in {"admin", "manager"}:
        raise HTTPException(403, "Forbidden")
    return user


@router.get('/preferences/me')
def my_columns(response: Response,db=Depends(get_db),user=Depends(staff)):
    response.headers['Cache-Control']='no-store'
    return get_columns(db,user.client_id,user.id)

@router.put('/preferences/me')
def save_my_columns(payload: ColumnsPut,request: Request,response: Response,db=Depends(get_db),user=Depends(staff)):
    response.headers['Cache-Control']='no-store'
    return put_columns(db,user.client_id,user.id,payload,request)

@router.get('/print_styles')
def journal_print_styles(layout:str=Query(max_length=4096),user=Depends(staff)):
    from app.services.em_journal_print_settings import PrintSettings,print_styles
    try:settings=PrintSettings.model_validate_json(layout)
    except ValueError:raise HTTPException(422,'invalid_print_layout') from None
    return Response(print_styles(settings),media_type='text/css',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

@router.get('/filter_profiles/me')
def my_filter_profiles(response:Response,db=Depends(get_db),user=Depends(staff)):
    response.headers['Cache-Control']='no-store'
    return get_profiles(db,user.client_id,user.id)

@router.put('/filter_profiles/me')
def save_filter_profiles(payload:ProfilesPut,request:Request,response:Response,db=Depends(get_db),user=Depends(staff)):
    response.headers['Cache-Control']='no-store'
    return put_profiles(db,user.client_id,user.id,payload,request)

def obj(raw):
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def party(raw):
    name = obj(raw).get("name")
    return name[:500] if isinstance(name, str) else None


def utc_created_date_sql(dialect):
    # Legacy naive timestamps store UTC; aware timestamps need UTC conversion.
    # DATE(timestamptz) alone depends on the database session timezone.
    return "CASE WHEN pg_typeof(r.created_at) = 'timestamp with time zone'::regtype THEN DATE(r.created_at AT TIME ZONE 'UTC') ELSE DATE(r.created_at) END" if dialect=='postgresql' else 'date(r.created_at)'


def timestamp(raw):
    if raw is None:
        return None
    try:
        value = raw if isinstance(raw,datetime) else datetime.fromisoformat(str(raw).replace("Z","+00:00"))
        if value.tzinfo is None:
            value=value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    except (ValueError,TypeError):
        return None


def record(db, rid, user):
    row = db.execute(text("""SELECT id,client_id,record_type,status,lrn,mrn,
        customs_office_code,created_at,updated_at,
        declarant_snapshot_json,consignor_snapshot_json,consignee_snapshot_json
        FROM records WHERE id=:rid AND client_id=:cid AND record_type='EX'"""),
        {"rid": rid, "cid": user.client_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "journal_record_not_found")
    return dict(row)


def transport(db, rid, sid, user):
    owner = record(db, rid, user)
    row = db.execute(select(OrderSubmission).where(
        OrderSubmission.id == sid,
        OrderSubmission.record_submission_id.in_(text(
            "SELECT id FROM record_submissions WHERE record_id=:rid"
        ).bindparams(rid=rid)))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "journal_submission_not_found")
    source = db.execute(text("SELECT dataset_id FROM record_submissions WHERE id=:sid"),
        {"sid": row.record_submission_id}).scalar_one()
    return owner, row, source


def state_view(row, summary, owner, dataset_id):
    if row is None:
        return {"submission_id": None, "record_submission_id": None, "dataset_id": None,
                "status": None, "delivery": None, "binding": "absent",
                "source": "no_transport"}
    state = obj(row.last_result_json).get("record_ie515_test_v1")
    state = obj(state)
    binding = obj(state.get("binding"))
    source = obj(binding.get("source_binding"))
    canonical = hashlib.sha256(json.dumps(binding, sort_keys=True,
        separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    coherent = bool(binding and
        binding.get("submission_id") == row.id and
        binding.get("record_submission_id") == row.record_submission_id and
        binding.get("client_id") == owner["client_id"] and
        binding.get("environment") == "test" and
        source.get("record_id") == owner["id"] and
        source.get("dataset_id") == dataset_id and
        source.get("actor_user_id") == binding.get("actor_user_id") and
        type(binding.get("actor_user_id")) is int and binding["actor_user_id"] > 0 and
        binding.get("xml_sha256") == row.sha256 and
        state.get("binding_sha256") == canonical)
    # Stored state is evidence only of this transport, never customs acceptance.
    delivery = state.get("delivery") if coherent else None
    if delivery not in {"UNKNOWN", "REPOSITORY_ACKNOWLEDGED", "PROVEN_NOT_SENT"}:
        delivery = None
    if delivery == "REPOSITORY_ACKNOWLEDGED" and not summary.get("ack_proven"):
        delivery = None
    return dict(submission_id=row.id, record_submission_id=row.record_submission_id,
        dataset_id=dataset_id, status=summary.get("status", row.status),
        delivery=delivery, binding="coherent" if coherent else "unverified",
        source=summary.get("summary_source", "stored_transport_columns"))


def message_view(msg):
    return dict(id=msg.id, submission_id=msg.order_submission_id,
        direction=msg.direction, system=msg.system, message_type=msg.message_type,
        created_at=timestamp(msg.created_at), sha256=msg.payload_sha256,
        size_bytes=msg.payload_size_bytes)


def summaries_for(db,rows):
    summaries=load_summaries(db,rows)
    if rows:
        # Reuse the existing conservative ACK/attempt proof instead of accepting
        # an arbitrary delivery label from last_result_json.
        ack=expressions()["ack"]
        for sid,proven in db.execute(select(OrderSubmission.id,ack).where(
            OrderSubmission.id.in_([t.id for t in rows]))):
            summaries[sid]["ack_proven"]=proven is True
    return summaries


@router.get("")
def journal(response: Response, q: str = Query("", max_length=200),
    status: str = Query("", max_length=64),
    reading: Literal['all','unread','read'] = 'all',
    record_window: Literal['first','last'] = 'first',
    date_from: date | None = None, date_to: date | None = None,
    sort: Literal["created_at", "updated_at", "lrn", "mrn", "last_message_at"] = "last_message_at",
    direction: Literal["asc", "desc"] = "desc",
    limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
    db: Session = Depends(get_db), user: User = Depends(staff)):
    response.headers["Cache-Control"] = "no-store"
    require_owner_schema(db)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "invalid_date_range")
    where = ["r.client_id=:cid", "r.record_type='EX'"]
    params = {"cid": user.client_id, "limit": limit, "offset": offset}
    if reading!='all':
        require_reading_schema(db)
        # Filter the same latest inbound message shown in this row. Records
        # without a bound response have no reading state, so only appear in all.
        read_exists="""EXISTS (SELECT 1 FROM em_journal_message_reading pr
            WHERE pr.client_id=:cid AND pr.user_id=:reader_uid AND pr.message_id=m.id
              AND pr.payload_sha256=m.payload_sha256 AND pr.is_read=true)"""
        where.append('m.id IS NOT NULL AND '+('NOT ' if reading=='unread' else '')+read_exists)
        params['reader_uid']=user.id
    if q.strip():
        where.append("(LOWER(COALESCE(r.lrn,'')) LIKE :q ESCAPE '\\' OR "
                     "LOWER(COALESCE(r.mrn,'')) LIKE :q ESCAPE '\\')")
        params["q"] = "%" + q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    if status:
        where.append("r.status=:status")
        params["status"] = status
    if date_from:
        utc_date=utc_created_date_sql(db.get_bind().dialect.name)
        where.append(utc_date+">=:date_from")
        params["date_from"] = date_from.isoformat()
    if date_to:
        utc_date=utc_created_date_sql(db.get_bind().dialect.name)
        where.append(utc_date+"<=:date_to")
        params["date_to"] = date_to.isoformat()
    # Latest transport is deterministic by stored creation time then ID. The
    # message subquery follows that exact FK, not record.last_message_type.
    base = """FROM records r
      LEFT JOIN order_submissions os ON os.id=(
        SELECT t.id FROM order_submissions t JOIN record_submissions rs
        ON rs.id=t.record_submission_id WHERE rs.record_id=r.id
        ORDER BY t.created_at DESC,t.id DESC LIMIT 1)
      LEFT JOIN order_submission_messages m ON m.id=(
        SELECT x.id FROM order_submission_messages x
        WHERE x.order_submission_id=os.id AND x.direction='inbound'
        ORDER BY x.created_at DESC,x.id DESC LIMIT 1)
      WHERE """ + " AND ".join(where)
    total = db.execute(text("SELECT COUNT(*) " + base), params).scalar_one()
    if record_window=='last':
        params['offset']=max(total-offset-limit,0)
        params['limit']=min(limit,max(total-offset,0))
    column = {"created_at":"r.created_at", "updated_at":"r.updated_at",
        "lrn":"r.lrn", "mrn":"r.mrn", "last_message_at":"m.created_at"}[sort]
    # Older local/test schemas may predate the existing Records carrier field.
    # Read compatibility only: never create or repair a schema from this GET.
    if db.get_bind().dialect.name=='sqlite':
        carrier_available='carrier_snapshot_json' in db.execute(text("SELECT name FROM pragma_table_info('records')")).scalars().all()
    else:
        carrier_available=any(c['name']=='carrier_snapshot_json' for c in inspect(db.connection()).get_columns('records'))
    carrier_expression='r.carrier_snapshot_json' if carrier_available else 'NULL'
    rows = db.execute(text("""SELECT r.id,r.client_id,r.record_type,r.status,r.lrn,r.mrn,
        r.created_at,r.updated_at,r.customs_office_code,r.declarant_snapshot_json,
        r.consignor_snapshot_json,r.consignee_snapshot_json,os.id AS transport_id,
        m.id AS message_id,m.message_type,m.created_at AS last_message_at,m.payload_sha256,
        """ + carrier_expression + " AS carrier_snapshot_json " + base + f" ORDER BY CASE WHEN {column} IS NULL THEN 1 ELSE 0 END,"
        f"{column} {direction},r.id {direction} LIMIT :limit OFFSET :offset"), params).mappings().all()
    ids = [r["transport_id"] for r in rows if r["transport_id"] is not None]
    transports = {t.id: t for t in db.execute(select(OrderSubmission).where(
        OrderSubmission.id.in_(ids))).scalars()} if ids else {}
    summaries = summaries_for(db, list(transports.values()))
    personal=readings(db,user.client_id,user.id,[r['message_id'] for r in rows if r['message_id']])
    out = []
    for raw in rows:
        r = dict(raw)
        t = transports.get(r["transport_id"])
        ds = db.execute(text("SELECT dataset_id FROM record_submissions WHERE id=:id"),
            {"id":t.record_submission_id}).scalar_one() if t else None
        out.append(dict(id=r["id"], client_id=r["client_id"], record_type=r["record_type"],
            process_status=r["status"], lrn=r["lrn"], mrn=r["mrn"],
            created_at=timestamp(r["created_at"]), updated_at=timestamp(r["updated_at"]),
            customs_office_code=r["customs_office_code"],
            declarant=party(r["declarant_snapshot_json"]),
            consignor=party(r["consignor_snapshot_json"]),
            consignee=party(r["consignee_snapshot_json"]),
            carrier=party(r['carrier_snapshot_json']),
            carrier_source='record_snapshot' if carrier_available else 'schema_unavailable',
            transport=state_view(t, summaries.get(t.id,{}) if t else {}, r, ds),
            response=dict(id=r["message_id"], message_type=r["message_type"],
                reading=reading_view(personal.get(r['message_id']),r['payload_sha256']) if r['message_id'] else None,
                created_at=timestamp(r["last_message_at"]),
                source="order_submission_messages" if r["message_id"] else "no_bound_response")))
    return dict(items=out,total=total,limit=limit,offset=offset,client_id=user.client_id,
        actor_user_id=user.id,sort=sort,direction=direction,reading=reading,record_window=record_window)


@router.get('/print_rows')
def journal_print_rows(response:Response,q:str=Query('',max_length=200),status:str=Query('',max_length=64),
    reading:Literal['all','unread','read']='all',date_from:date|None=None,date_to:date|None=None,
    sort:Literal['created_at','updated_at','lrn','mrn','last_message_at']='last_message_at',
    direction:Literal['asc','desc']='desc',db:Session=Depends(get_db),user:User=Depends(staff)):
    # A single RR snapshot covers count, ordered rows, transport and personal
    # reading projection. Do not concatenate mutable HTTP offset pages.
    response.headers['Cache-Control']='private, no-store'
    with db.get_bind().connect().execution_options(isolation_level='REPEATABLE READ' if db.get_bind().dialect.name=='postgresql' else 'SERIALIZABLE') as connection:
        with Session(bind=connection) as snapshot:
            if connection.dialect.name=='postgresql':snapshot.execute(text('SET TRANSACTION READ ONLY'))
            first=journal(Response(),q=q,status=status,reading=reading,record_window='first',date_from=date_from,date_to=date_to,
                sort=sort,direction=direction,limit=1,offset=0,db=snapshot,user=user)
            if first['total']>5000:raise HTTPException(413,'journal_print_limit_5000_refine_filter')
            value=journal(Response(),q=q,status=status,reading=reading,record_window='first',date_from=date_from,date_to=date_to,
                sort=sort,direction=direction,limit=5001,offset=0,db=snapshot,user=user)
            if value['total']>5000:raise HTTPException(413,'journal_print_limit_5000_refine_filter')
            if len(value['items'])!=value['total'] or len({r['id'] for r in value['items']})!=value['total']:
                raise HTTPException(409,'journal_print_snapshot_incomplete')
            return dict(scope='filtered_all',consistency='repeatable_read' if connection.dialect.name=='postgresql' else 'single_transaction',
                items=value['items'],total=value['total'],client_id=user.client_id,actor_user_id=user.id,
                filters=dict(q=q,status=status,reading=reading,date_from=date_from.isoformat() if date_from else '',
                    date_to=date_to.isoformat() if date_to else '',sort=sort,direction=direction))

@router.get('/print_rows_stream')
def journal_print_stream(q:str=Query('',max_length=200),status:str=Query('',max_length=64),
    reading:Literal['all','unread','read']='all',date_from:date|None=None,date_to:date|None=None,
    sort:Literal['created_at','updated_at','lrn','mrn','last_message_at']='last_message_at',
    direction:Literal['asc','desc']='desc',db:Session=Depends(get_db),user:User=Depends(staff)):
    from fastapi.responses import StreamingResponse
    from types import SimpleNamespace
    from time import monotonic
    if date_from and date_to and date_from>date_to:raise HTTPException(422,'invalid_date_range')
    actor=SimpleNamespace(id=user.id,client_id=user.client_id);bind=db.get_bind()
    filters=dict(q=q,status=status,reading=reading,date_from=date_from.isoformat() if date_from else '',date_to=date_to.isoformat() if date_to else '',sort=sort,direction=direction)
    def line(value):return (json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
    def generate():
        started=monotonic();ids=[];seen=set();sent_bytes=0
        try:
            with bind.connect().execution_options(isolation_level='REPEATABLE READ' if bind.dialect.name=='postgresql' else 'SERIALIZABLE') as connection:
                with Session(bind=connection) as snapshot:
                    if bind.dialect.name=='postgresql':snapshot.execute(text('SET TRANSACTION READ ONLY'))
                    total=None;offset=0
                    while True:
                        if monotonic()-started>120:raise ValueError('journal_print_time_limit')
                        page=journal(Response(),q=q,status=status,reading=reading,record_window='first',date_from=date_from,date_to=date_to,sort=sort,direction=direction,limit=250,offset=offset,db=snapshot,user=actor)
                        if total is None:
                            total=page['total']
                            if total>50000:raise ValueError('journal_print_limit_50000')
                            yield line(dict(type='start',scope='filtered_all',client_id=actor.client_id,actor_user_id=actor.id,filters=filters,total=total,
                                consistency='repeatable_read' if bind.dialect.name=='postgresql' else 'single_transaction'))
                        if page['total']!=total or len(page['items'])!=min(250,total-offset):raise ValueError('journal_print_snapshot_incomplete')
                        for row in page['items']:
                            if row['id'] in seen:raise ValueError('journal_print_duplicate')
                            seen.add(row['id']);ids.append(row['id'])
                        if page['items']:
                            data=line(dict(type='rows',offset=offset,items=page['items']));sent_bytes+=len(data)
                            if sent_bytes>64*1024*1024:raise ValueError('journal_print_byte_limit')
                            yield data
                        offset+=len(page['items'])
                        if offset==total:break
                    if len(ids)!=total:raise ValueError('journal_print_snapshot_incomplete')
                    yield line(dict(type='complete',rows=total,id_sha256=hashlib.sha256(','.join(map(str,ids)).encode('ascii')).hexdigest()))
        except Exception:
            # Never mark a partial snapshot complete or expose DB exception text.
            yield line(dict(type='error',message='journal_print_incomplete_or_resource_limit'))
    return StreamingResponse(generate(),media_type='application/x-ndjson',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','X-Accel-Buffering':'no'})

@router.get("/{record_id}/submissions")
def history(record_id: int, response: Response, db: Session=Depends(get_db), user: User=Depends(staff)):
    response.headers["Cache-Control"] = "no-store"
    require_owner_schema(db)
    owner = record(db,record_id,user)
    sources = {r["id"]:r["dataset_id"] for r in db.execute(text(
        "SELECT id,dataset_id FROM record_submissions WHERE record_id=:rid"),
        {"rid":record_id}).mappings()}
    rows = list(db.execute(select(OrderSubmission).where(
        OrderSubmission.record_submission_id.in_(sources)).order_by(
        OrderSubmission.created_at.desc(),OrderSubmission.id.desc()).limit(129)).scalars()) if sources else []
    if len(rows)>128:
        raise HTTPException(409,"journal_history_review_required")
    count=db.execute(text("""SELECT COUNT(*) FROM order_submission_messages m
        JOIN order_submissions t ON t.id=m.order_submission_id
        JOIN record_submissions rs ON rs.id=t.record_submission_id
        WHERE rs.record_id=:rid"""),{"rid":record_id}).scalar_one()
    if count>1000:
        raise HTTPException(409,"journal_message_history_review_required")
    summaries = summaries_for(db,rows)
    messages={t.id:list_submission_messages(db,order_submission_id=t.id) for t in rows}
    personal=readings(db,user.client_id,user.id,[m.id for group in messages.values() for m in group])
    return dict(record_id=record_id,client_id=user.client_id,actor_user_id=user.id,
        items=[dict(**state_view(t,summaries.get(t.id,{}),owner,sources[t.record_submission_id]),
            created_at=timestamp(t.created_at), messages=[dict(**message_view(m),
                reading=reading_view(personal.get(m.id),m.payload_sha256)) for m in messages[t.id]]) for t in rows])


@router.put('/{record_id}/submissions/{submission_id}/messages/{message_id}/reading')
def save_reading(record_id:int,submission_id:int,message_id:int,payload:ReadingPut,
    request:Request,response:Response,db:Session=Depends(get_db),user:User=Depends(staff)):
    response.headers['Cache-Control']='no-store'
    require_owner_schema(db)
    transport(db,record_id,submission_id,user)
    msg=get_submission_message(db,message_id=message_id)
    if msg is None or msg.order_submission_id!=submission_id:
        raise HTTPException(404,'journal_message_not_found')
    return dict(record_id=record_id,**put_reading(db,user.client_id,user.id,msg,payload,request))


@router.get("/{record_id}/submissions/{submission_id}/messages/{message_id}")
def content(record_id:int,submission_id:int,message_id:int,response:Response,
    db:Session=Depends(get_db),user:User=Depends(staff)):
    response.headers["Cache-Control"]="no-store"
    require_owner_schema(db)
    transport(db,record_id,submission_id,user)
    msg=get_submission_message(db,message_id=message_id)
    if msg is None or msg.order_submission_id != submission_id:
        raise HTTPException(404,"journal_message_not_found")
    # Reuse the existing repository, permitting only its own payload directory.
    p=Path(msg.payload_path or "")
    if not p.is_absolute():
        p=_backend_root()/p
    root=_messages_base_dir().resolve()
    if not p.resolve().is_relative_to(root) or any(x.is_symlink() for x in [p,*p.parents]):
        raise HTTPException(409,"journal_payload_location_invalid")
    if not p.is_file():
        raise HTTPException(404,"journal_payload_missing")
    if p.stat().st_size > 4_000_000:
        raise HTTPException(413,"journal_payload_too_large")
    data=get_message_payload_bytes(db,message_id=message_id)
    if data is None:
        raise HTTPException(404,"journal_payload_missing")
    if (len(data)!=msg.payload_size_bytes or
        hashlib.sha256(data).hexdigest()!=msg.payload_sha256):
        raise HTTPException(409,"journal_payload_integrity_mismatch")
    try:
        value=data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422,"journal_payload_encoding_unsupported")
    return dict(record_id=record_id,client_id=user.client_id,actor_user_id=user.id,
        **message_view(msg),payload_text=value)
