"""Explicit, locally testable 0195 executor. No CLI/startup/deploy authority.

Only the pinned original UP body can run. Its destructive original rollback is
verified but never executed: application rollback retains the table and ledger.
The caller must bind an independently reviewed target and prior-ledger digest.
Unknown COMMIT requires same-UUID reconciliation, never execution retry.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid

from sqlalchemy import text
from .controlled_0198 import CommitUnknown, durable, lock, release
from .guard_0198 import GuardBlocked, Target

UP_SHA = 'b739320d310b79f3a7480ff14729f55fd8fdd0f77535afaaa609aa48edfd5e69'
DOWN_SHA = '16f0aa3cafea61324f4e1f0da9a1022f2c297d0cec586e4b376039f78010d380'
SUPPORT = {'controlled_0198.py':'9d80020ede0062648b82e085080847c7d62b2de27dceea82f7a5fbb94f4b4e6f',
           'guard_0198.py':'4ab5b8bc990594372046bbe9e3f4c9d66a3c4c0b341e1531c7cac38863561f8f'}
ACTIVE = 'document_ingests'
SEQUENCE = ACTIVE + '_id_seq'


@dataclass(frozen=True)
class BoundTarget:
    target: Target
    system_identifier: str
    schema_oid: int
    role: str
    prior_ledger_sha256: str


def _pins():
    directory = Path(__file__).parent
    for name, pin in SUPPORT.items():
        if hashlib.sha256((directory/name).read_bytes()).hexdigest() != pin:
            raise GuardBlocked('SUPPORT_SOURCE_PIN_MISMATCH')
    raw = (directory/'postgresql/0195_document_ingests.sql').read_bytes()
    down = (directory/'postgresql/0195_document_ingests__rollback.sql').read_bytes()
    if hashlib.sha256(raw).hexdigest() != UP_SHA or hashlib.sha256(down).hexdigest() != DOWN_SHA:
        raise GuardBlocked('SQL_PIN_MISMATCH')
    value = raw.decode('utf-8').replace('\r\n','\n')
    match = re.fullmatch(r'BEGIN;\n(CREATE TABLE document_ingests \(.*\);\nCREATE INDEX ix_document_ingests_work_status ON document_ingests \(work_status\);)\nCOMMIT;\n?',value,re.S)
    if not match:
        raise GuardBlocked('SQL_ENVELOPE_MISMATCH')
    return match[1]


def _qualified(bound, name):
    return '"'+bound.target.schema+'"."'+name+'"'


def _canonical(value):
    # Preserve literal contents AND parentheses: AND/OR regrouping is semantic.
    parts=re.split(r"('(?:''|[^'])*')",str(value))
    return ''.join(part if index%2 else re.sub(r'\s','',part.lower()) for index,part in enumerate(parts))


def _identity(c, bound, writer=False):
    if c.dialect.name != 'postgresql' or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}',bound.target.schema) or not re.fullmatch(r'[a-f0-9]{64}',bound.prior_ledger_sha256):
        raise GuardBlocked('EXPLICIT_PG_TARGET_REQUIRED')
    # Omit pg_catalog from the explicit list: PostgreSQL searches its builtins
    # first implicitly, while CREATE/current_schema still use the bound schema.
    # Explicit pg_temp last also prevents temporary relation shadowing.
    c.exec_driver_sql('SET LOCAL search_path="'+bound.target.schema+'",pg_temp')
    row = c.execute(text("SELECT current_database(),(SELECT oid FROM pg_database WHERE datname=current_database()),"
        "current_schema(),current_setting('server_version_num')::int,system_identifier::text,"
        "current_schema()::regnamespace::oid,current_user,session_user,(SELECT rolsuper FROM pg_roles WHERE rolname=current_user),"
        "current_setting('transaction_read_only'),current_setting('transaction_isolation') FROM pg_control_system()")).one()
    expected = (bound.target.database,bound.target.database_oid,bound.target.schema,bound.target.pg_version_num,bound.system_identifier,bound.schema_oid,bound.role,bound.role,False)
    if tuple(row[:9]) != expected or bound.target.pg_version_num != 130023:
        raise GuardBlocked('BOUND_TARGET_MISMATCH')
    if (writer and tuple(row[9:]) != ('off','serializable')) or (not writer and (row[9]!='on' or row[10] not in {'repeatable read','serializable'})):
        raise GuardBlocked('EXPLICIT_STABLE_TRANSACTION_REQUIRED')
    if c.execute(text("SELECT EXISTS(SELECT FROM pg_event_trigger WHERE evtenabled<>'D')")).scalar():
        raise GuardBlocked('DDL_EVENT_TRIGGER_PRESENT')


def _relation(c, bound, name, kind='r'):
    value = c.execute(text("SELECT c.oid,c.relkind,c.relpersistence,c.relrowsecurity,c.relforcerowsecurity,pg_get_userbyid(c.relowner)=current_user,"
        "EXISTS(SELECT FROM pg_inherits WHERE inhrelid=c.oid OR inhparent=c.oid),"
        "EXISTS(SELECT FROM pg_trigger WHERE tgrelid=c.oid AND NOT tgisinternal),"
        "EXISTS(SELECT FROM pg_rewrite WHERE ev_class=c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=:schema AND c.relname=:name"),
        dict(schema=bound.target.schema,name=name)).first()
    if value and tuple(value[1:]) != (kind,'p',False,False,True,False,False,False):
        raise GuardBlocked('UNSUPPORTED_RELATION_METADATA:'+name)
    return value[0] if value else None


def ledger_digest(c, schema):
    """Caller collects/reviews this prior-ledger pin in a stable read snapshot."""
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}',schema):
        raise GuardBlocked('INVALID_EXPLICIT_SCHEMA')
    rows = c.execute(text('SELECT version,checksum,applied_at::text FROM "'+schema+'".schema_migrations WHERE version<>\'0195\' ORDER BY version')).all()
    if any(not re.fullmatch(r'[0-9]{4}',r[0]) or not re.fullmatch(r'[a-f0-9]{64}',r[1]) for r in rows):
        raise GuardBlocked('PRIOR_LEDGER_PINS_INVALID')
    return hashlib.sha256(json.dumps([list(r) for r in rows],separators=(',',':')).encode()).hexdigest()


def _ledger(c, bound):
    if not _relation(c,bound,'schema_migrations'):
        raise GuardBlocked('EXISTING_EXACT_LEDGER_REQUIRED')
    table = _qualified(bound,'schema_migrations')
    columns = c.execute(text('SELECT attname,format_type(atttypid,atttypmod),attnotnull,atthasdef FROM pg_attribute WHERE attrelid=CAST(:table AS regclass) AND attnum>0 AND NOT attisdropped ORDER BY attnum'),dict(table=table)).all()
    if [tuple(row) for row in columns] != [('version','text',True,False),('checksum','text',True,False),('applied_at','timestamp without time zone',True,False)]:
        raise GuardBlocked('STRICT_LEDGER_COLUMNS_REQUIRED')
    constraints = c.execute(text('SELECT contype,convalidated,pg_get_constraintdef(oid,true) FROM pg_constraint WHERE conrelid=CAST(:table AS regclass)'),dict(table=table)).all()
    if [tuple(row) for row in constraints] != [('p',True,'PRIMARY KEY (version)')]:
        raise GuardBlocked('STRICT_LEDGER_CONSTRAINTS_REQUIRED')
    indexes=c.execute(text("SELECT i.indisprimary,i.indisunique,i.indisvalid,i.indisready,i.indnkeyatts,i.indnatts,am.amname,i.indexprs IS NULL,i.indpred IS NULL,ARRAY(SELECT a.attname FROM unnest(i.indkey) k(attnum) JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum) FROM pg_index i JOIN pg_class ci ON ci.oid=i.indexrelid JOIN pg_am am ON am.oid=ci.relam WHERE i.indrelid=CAST(:table AS regclass)"),dict(table=table)).all()
    if len(indexes)!=1 or tuple(indexes[0][:9])!=(True,True,True,True,1,1,'btree',True,True) or list(indexes[0][9])!=['version']:
        raise GuardBlocked('STRICT_LEDGER_INDEX_REQUIRED')
    if ledger_digest(c,bound.target.schema) != bound.prior_ledger_sha256:
        raise GuardBlocked('PRIOR_LEDGER_PIN_MISMATCH')
    entries = c.execute(text('SELECT checksum,xmin::text FROM '+table+" WHERE version='0195'")).all()
    if len(entries)>1 or (entries and entries[0][0]!=UP_SHA):
        raise GuardBlocked('LEDGER_0195_PIN_MISMATCH')
    return entries[0] if entries else None


_COLUMNS = [('id','integer',True),('token','character varying(32)',True),('source','character varying(32)',True),
    ('client_id','integer',False),('actor_user_id','integer',False),('draft_document_id','integer',False),('inbound_attachment_id','integer',False),('order_id','integer',False),('order_document_id','integer',False),
    ('doc_type','character varying(32)',True),('filename','character varying(255)',True),('mime','character varying(255)',True),('storage_path','character varying(1024)',True),('sha256','character varying(64)',True),
    ('size_bytes','integer',True),('scan_status','character varying(16)',True),('work_status','character varying(16)',True),('claim_token','character varying(32)',False),('worker_slot','integer',False),
    ('lease_until','timestamp without time zone',False),('scanner_version','character varying(255)',False),('error_code','character varying(80)',False),('extraction','json',False),('upload_options','json',False),
    ('created_at','timestamp without time zone',True),('updated_at','timestamp without time zone',True)]
_CHECKS = {
    "CHECK (scan_status::text = ANY (ARRAY['TEMP'::character varying, 'CLEAN'::character varying, 'INFECTED'::character varying, 'FAILED'::character varying]::text[]))",
    "CHECK (work_status::text = ANY (ARRAY['QUEUED'::character varying, 'RUNNING'::character varying, 'COMPLETE'::character varying, 'BLOCKED'::character varying, 'FAILED'::character varying]::text[]))",
    'CHECK (size_bytes > 0 AND size_bytes <= 26214400)', 'CHECK (worker_slot IS NULL OR (worker_slot = ANY (ARRAY[0, 1])))',
    "CHECK (work_status::text = 'RUNNING'::text AND worker_slot IS NOT NULL OR work_status::text <> 'RUNNING'::text AND worker_slot IS NULL)"}


def _table(c, bound, oid):
    columns = c.execute(text('SELECT a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,pg_get_expr(d.adbin,d.adrelid) FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE a.attrelid=:oid AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum'),dict(oid=oid)).all()
    if [tuple(row[:3]) for row in columns] != _COLUMNS or any(row[3] is not None for row in columns[1:]):
        raise GuardBlocked('REGISTRY_COLUMNS_MISMATCH')
    sequence = _relation(c,bound,SEQUENCE,'S')
    actual_sequence = c.execute(text('SELECT pg_get_serial_sequence(:table,\'id\')::regclass::oid'),dict(table=_qualified(bound,ACTIVE))).scalar()
    if sequence is None or sequence != actual_sequence:
        raise GuardBlocked('REGISTRY_SEQUENCE_MISMATCH')
    default = c.execute(text("SELECT 'nextval(' || quote_literal(CAST(:sequence AS regclass)::text) || '::regclass)'"),dict(sequence=_qualified(bound,SEQUENCE))).scalar()
    if columns[0][3] != default:
        raise GuardBlocked('REGISTRY_ID_DEFAULT_MISMATCH')
    sequence_meta = c.execute(text('SELECT format_type(seqtypid,NULL),seqstart,seqincrement,seqmax,seqmin,seqcache,seqcycle FROM pg_sequence WHERE seqrelid=:oid'),dict(oid=sequence)).one()
    if tuple(sequence_meta) != ('integer',1,1,2147483647,1,1,False):
        raise GuardBlocked('REGISTRY_SEQUENCE_ATTRIBUTES_MISMATCH')
    dependencies = c.execute(text("SELECT refobjid,refobjsubid,deptype FROM pg_depend WHERE classid='pg_class'::regclass AND objid=:oid AND refclassid='pg_class'::regclass"),dict(oid=sequence)).all()
    if [tuple(row) for row in dependencies] != [(oid,1,'a')]:
        raise GuardBlocked('REGISTRY_SEQUENCE_OWNERSHIP_MISMATCH')
    constraints = c.execute(text('SELECT contype,convalidated,pg_get_constraintdef(oid,true) FROM pg_constraint WHERE conrelid=:oid'),dict(oid=oid)).all()
    checks={_canonical(row[2]) for row in constraints if row[0]=='c'}
    if checks!={_canonical(value) for value in _CHECKS} or not all(row[1] for row in constraints):
        raise GuardBlocked('REGISTRY_CHECK_CONSTRAINT_MISMATCH')
    unique={_canonical(row[2]) for row in constraints if row[0]=='u'}
    if unique!={_canonical('UNIQUE ('+key+')') for key in ['token','draft_document_id','inbound_attachment_id','storage_path','worker_slot']} or [row[2] for row in constraints if row[0]=='p'] != ['PRIMARY KEY (id)'] or any(row[0] not in {'p','u','c'} for row in constraints) or len(constraints)!=11:
        raise GuardBlocked('REGISTRY_KEY_CONSTRAINT_MISMATCH')
    indexes=c.execute(text("SELECT ci.relname,i.indisunique,i.indisprimary,i.indisvalid,i.indisready,am.amname,pg_get_expr(i.indexprs,i.indrelid),pg_get_expr(i.indpred,i.indrelid),ARRAY(SELECT a.attname FROM unnest(i.indkey) WITH ORDINALITY k(attnum,pos) JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum ORDER BY k.pos) FROM pg_index i JOIN pg_class ci ON ci.oid=i.indexrelid JOIN pg_am am ON am.oid=ci.relam WHERE i.indrelid=:oid"),dict(oid=oid)).all()
    expected={(ACTIVE+'_pkey',True,True,('id',)),('ix_document_ingests_work_status',False,False,('work_status',))}|{(ACTIVE+'_'+name+'_key',True,False,(name,)) for name in ['token','draft_document_id','inbound_attachment_id','storage_path','worker_slot']}
    if {(r[0],r[1],r[2],tuple(r[8])) for r in indexes}!=expected or any(tuple(r[3:8])!=(True,True,'btree',None,None) for r in indexes) or len(indexes)!=7:
        raise GuardBlocked('REGISTRY_INDEX_MISMATCH')
    if c.execute(text('SELECT EXISTS(SELECT FROM pg_constraint WHERE confrelid=:oid)'),dict(oid=oid)).scalar():
        raise GuardBlocked('UNEXPECTED_REGISTRY_DEPENDENT')
    digest=hashlib.sha256();count=0
    for row in c.execute(text('SELECT to_jsonb(t)::text FROM '+_qualified(bound,ACTIVE)+' t ORDER BY id').execution_options(stream_results=True)):
        digest.update(row[0].encode());digest.update(b'\n');count+=1
    sequence_value=c.execute(text('SELECT last_value,is_called FROM '+_qualified(bound,SEQUENCE))).one()
    return dict(oid=oid,count=count,sha256=digest.hexdigest(),sequence_oid=sequence,sequence_value=list(sequence_value))


def snapshot(c, bound, writer=False):
    if not writer:
        c.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    c.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    c.exec_driver_sql("SET LOCAL DateStyle='ISO, YMD'")
    _identity(c,bound,writer)
    entry=_ledger(c,bound)
    oid=_relation(c,bound,ACTIVE)
    if bool(oid)!=bool(entry):
        raise GuardBlocked('DDL_LEDGER_GAP')
    if not oid:
        reserved=[SEQUENCE,ACTIVE+'_pkey','ix_document_ingests_work_status']+[ACTIVE+'_'+name+'_key' for name in ['token','draft_document_id','inbound_attachment_id','storage_path','worker_slot']]
        if c.execute(text('SELECT EXISTS(SELECT FROM pg_class WHERE relnamespace=current_schema()::regnamespace AND relname=ANY(:names))'),dict(names=reserved)).scalar():
            raise GuardBlocked('RESERVED_RELATION_COLLISION')
        return dict(state='UP_CANDIDATE',prior_ledger_sha256=bound.prior_ledger_sha256)
    return dict(state='APPLIED',table=_table(c,bound,oid),ledger_xmin=entry[1],prior_ledger_sha256=bound.prior_ledger_sha256)


def _journal(directory):
    path=Path(directory)
    if not path.is_absolute() or not path.is_dir() or any(p.is_symlink() for p in [path,*path.parents]):
        raise GuardBlocked('PRIVATE_JOURNAL_REQUIRED')
    if os.name=='posix' and (path.stat().st_uid!=os.getuid() or path.stat().st_mode&0o077):
        raise GuardBlocked('PRIVATE_JOURNAL_REQUIRED')
    return path


def _record(path):
    try:
        with os.fdopen(os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)),encoding='utf-8') as source:
            metadata=os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size>1024*1024 or (os.name=='posix' and (metadata.st_uid!=os.getuid() or metadata.st_mode&0o077)):
                raise GuardBlocked('PRIVATE_JOURNAL_RECORD_REQUIRED')
            value=json.loads(source.read(1024*1024+1))
            if not isinstance(value,dict):raise GuardBlocked('INVALID_OPERATION_RECORD')
            return value
    except (OSError,ValueError):
        raise GuardBlocked('INVALID_OPERATION_RECORD') from None


def _unresolved(journal,bound):
    identity=asdict(bound);identity.pop('prior_ledger_sha256')
    for path in Path(journal).glob('*.intent.json'):
        value=_record(path);target=dict(value['target']);target.pop('prior_ledger_sha256',None)
        if target==identity:
            receipt=path.with_name(value['operation']+'.resolution.json')
            result=_record(receipt) if receipt.exists() else {}
            if result.get('operation')!=value['operation'] or result.get('verdict') not in {'COMMITTED','ROLLED_BACK'}:
                raise GuardBlocked('UNRESOLVED_OPERATION_RECONCILE_FIRST')


def reconcile(engine,bound,journal,operation):
    _pins();operation=str(uuid.UUID(operation))
    journal=_journal(journal)
    intent=_record(journal/(operation+'.intent.json'))
    if intent.get('target')!=asdict(bound) or intent.get('up_sha256')!=UP_SHA or intent.get('down_sha256')!=DOWN_SHA or intent.get('migration')!='0195':
        raise GuardBlocked('INTENT_BINDING_MISMATCH')
    with engine.connect() as control:
        lock(control)
        try:
            with engine.connect() as c:
                actual=snapshot(c,bound)
                status=c.execute(text('SELECT txid_status(:txid)'),dict(txid=intent['txid'])).scalar()
                epoch=c.execute(text('SELECT txid_snapshot_xmax(txid_current_snapshot())')).scalar()>>32
                verdict='UNKNOWN'
                if status=='committed' and actual==intent['post'] and epoch==intent['txid']>>32 and actual.get('ledger_xmin')==str(intent['txid']&0xffffffff):
                    verdict='COMMITTED'
                elif status=='aborted' and actual==intent['pre']:
                    verdict='ROLLED_BACK'
            durable(journal,operation+'.'+uuid.uuid4().hex+'.observation.json',dict(operation=operation,verdict=verdict,txid_status=status,actual=actual))
            resolution=Path(journal)/(operation+'.resolution.json')
            if verdict!='UNKNOWN' and not resolution.exists():
                durable(journal,resolution.name,dict(operation=operation,verdict=verdict))
            elif verdict!='UNKNOWN' and resolution.exists() and _record(resolution)!=dict(operation=operation,verdict=verdict):
                raise GuardBlocked('OPERATION_RESOLUTION_CONFLICT')
            return verdict
        finally:
            release(control,operation)


def execute(engine,bound,journal=None,operation=None,*,action='apply',dry_run=True,_commit=None,_after_ddl=None):
    sql=_pins()
    if action not in {'apply','retain'}:
        raise GuardBlocked('DESTRUCTIVE_ROLLBACK_NOT_SUPPORTED')
    if dry_run:
        with engine.connect() as c:
            return dict(execution_authorized=False,snapshot=snapshot(c,bound))
    operation=str(uuid.UUID(operation))
    journal=_journal(journal)
    if (journal/(operation+'.intent.json')).exists() or (journal/(operation+'.resolution.json')).exists():
        raise GuardBlocked('OPERATION_ALREADY_EXISTS_RECONCILE_ONLY')
    with engine.connect() as control:
        lock(control);attempted=False
        try:
            _unresolved(journal,bound)
            with engine.connect().execution_options(isolation_level='SERIALIZABLE') as c:
                transaction=c.begin()
                try:
                    c.exec_driver_sql("SET LOCAL lock_timeout='2s'")
                    _identity(c,bound,True)
                    c.exec_driver_sql('LOCK TABLE '+_qualified(bound,'schema_migrations')+' IN ACCESS EXCLUSIVE MODE')
                    if _relation(c,bound,ACTIVE):
                        c.exec_driver_sql('LOCK TABLE '+_qualified(bound,ACTIVE)+' IN ACCESS EXCLUSIVE MODE')
                    pre=snapshot(c,bound,True)
                    if action=='retain' and pre['state']!='APPLIED':
                        raise GuardBlocked('APPLIED_REGISTRY_REQUIRED_FOR_RETAIN')
                    if action=='retain' or pre['state']=='APPLIED':
                        transaction.rollback()
                        return 'RETAINED' if action=='retain' else 'MATCHING_NOOP'
                    with c.connection.driver_connection.cursor() as cursor:
                        cursor.execute(sql)
                    if _after_ddl:
                        _after_ddl(c)
                    c.execute(text('INSERT INTO '+_qualified(bound,'schema_migrations')+"(version,checksum,applied_at) VALUES('0195',:sha,CURRENT_TIMESTAMP AT TIME ZONE 'UTC')"),dict(sha=UP_SHA))
                    post=snapshot(c,bound,True)
                    intent=dict(migration='0195',operation=operation,target=asdict(bound),action='apply',up_sha256=UP_SHA,down_sha256=DOWN_SHA,txid=c.execute(text('SELECT txid_current()')).scalar(),pre=pre,post=post)
                    durable(journal,operation+'.intent.json',intent)
                    attempted=True
                    (_commit or (lambda tx:tx.commit()))(transaction)
                except Exception as error:
                    if attempted:
                        c.invalidate();raise CommitUnknown(operation) from error
                    transaction.rollback();raise
        finally:
            release(control,operation if attempted else None)
    return reconcile(engine,bound,journal,operation)
