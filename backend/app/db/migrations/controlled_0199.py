"""Explicit 0199 operator executor; no CLI, startup hook or automatic activation.

DDL and existing schema_migrations row share one COMMIT. A private durable
intent is written first. An uncertain COMMIT permits reconciliation only.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import uuid

from sqlalchemy import text
from .controlled_0198 import CommitUnknown, durable, lock, release
from .guard_0198 import GuardBlocked

UP_SHA = 'f595628457bd126d1ea0913c8a25709ad9c65eb23a1209d516739d3bfcd9afcf'
DOWN_SHA = 'c5625acf86f6ca057eaa0fb451a19fd01ad4e1ab12625d472a0d541f691e37e2'
SOURCES = ('document_ingests', 'draft_documents', 'inbound_message_attachments', 'order_documents')


@dataclass(frozen=True)
class BoundTarget:
    system_identifier: str
    database_oid: int
    schema_oid: int
    prior_ledger_sha256: str
    database: str = 'assessor'
    schema: str = 'public'
    role: str = 'postgres'
    pg_version_num: int = 130023


def body(action):
    name = '0199_preparation_source_history' + ('__rollback' if action == 'rollback' else '') + '.sql'
    raw = (Path(__file__).parent / 'postgresql' / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != (DOWN_SHA if action == 'rollback' else UP_SHA):
        raise GuardBlocked('SQL_PIN_MISMATCH')
    value = raw.decode('utf8')
    start = value.find('\nBEGIN;\n')
    if start < 0 or not value.endswith('\nCOMMIT;\n'):
        raise GuardBlocked('SQL_ENVELOPE_MISMATCH')
    return value[start + len('\nBEGIN;\n'):-len('\nCOMMIT;\n')]


def identity(c, bound):
    if (c.dialect.name != 'postgresql' or bound.database != 'assessor' or bound.schema != 'public'
            or bound.role != 'postgres' or bound.pg_version_num != 130023
            or not re.fullmatch('[0-9]+', bound.system_identifier)
            or not re.fullmatch('[a-f0-9]{64}', bound.prior_ledger_sha256)
            or type(bound.database_oid) is not int or type(bound.schema_oid) is not int):
        raise GuardBlocked('EXPLICIT_BOUND_PG13_TARGET_REQUIRED')
    c.exec_driver_sql('SET LOCAL search_path=pg_catalog,pg_temp')
    row = c.execute(text("SELECT current_database(),(SELECT oid FROM pg_database WHERE datname=current_database()),"
        "(SELECT oid FROM pg_namespace WHERE nspname='public'),current_user,session_user,"
        "current_setting('server_version_num')::int,system_identifier::text FROM pg_control_system()")).one()
    if tuple(row) != (bound.database, bound.database_oid, bound.schema_oid, bound.role, bound.role,
                      bound.pg_version_num, bound.system_identifier):
        raise GuardBlocked('BOUND_TARGET_MISMATCH')
    if c.execute(text("SELECT EXISTS(SELECT FROM pg_event_trigger WHERE evtenabled<>'D')")).scalar():
        raise GuardBlocked('DDL_EVENT_TRIGGER_PRESENT')
    c.execute(text("SELECT set_config('assessor.preparation.expected_system_identifier',:system,true),"
        "set_config('assessor.preparation.expected_database_oid',:database,true)"),
        {'system': bound.system_identifier, 'database': str(bound.database_oid)})


def ledger_digest(c):
    rows = c.execute(text("SELECT version,checksum,applied_at::text FROM public.schema_migrations WHERE version<>'0199' ORDER BY version")).all()
    if any(not re.fullmatch('[0-9]{4}', r[0]) or not re.fullmatch('[a-f0-9]{64}', r[1]) for r in rows):
        raise GuardBlocked('PRIOR_LEDGER_VALUES_INVALID')
    return hashlib.sha256(json.dumps([list(r) for r in rows], separators=(',', ':')).encode()).hexdigest()


def ledger(c, bound):
    meta = c.execute(text("SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=to_regclass('public.schema_migrations')")).first()
    if meta is None or tuple(meta) != ('r', 'p', False, False):
        raise GuardBlocked('EXISTING_EXACT_LEDGER_REQUIRED')
    if c.execute(text("SELECT EXISTS(SELECT FROM pg_trigger WHERE tgrelid='public.schema_migrations'::regclass AND NOT tgisinternal) OR EXISTS(SELECT FROM pg_rewrite WHERE ev_class='public.schema_migrations'::regclass) OR EXISTS(SELECT FROM pg_inherits WHERE inhrelid='public.schema_migrations'::regclass OR inhparent='public.schema_migrations'::regclass)")).scalar():
        raise GuardBlocked('LEDGER_HOOK_OR_INHERITANCE_PRESENT')
    columns = c.execute(text("SELECT attname,format_type(atttypid,atttypmod),attnotnull,atthasdef FROM pg_attribute WHERE attrelid='public.schema_migrations'::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum")).all()
    if [tuple(r) for r in columns] != [('version','text',True,False),('checksum','text',True,False),('applied_at','timestamp without time zone',True,False)]:
        raise GuardBlocked('STRICT_LEDGER_COLUMNS_REQUIRED')
    constraints = c.execute(text("SELECT contype,convalidated,pg_get_constraintdef(oid,true) FROM pg_constraint WHERE conrelid='public.schema_migrations'::regclass")).all()
    if [tuple(r) for r in constraints] != [('p', True, 'PRIMARY KEY (version)')]:
        raise GuardBlocked('STRICT_LEDGER_CONSTRAINTS_REQUIRED')
    if ledger_digest(c) != bound.prior_ledger_sha256:
        raise GuardBlocked('PRIOR_LEDGER_PIN_MISMATCH')
    entry = c.execute(text("SELECT checksum,xmin::text FROM public.schema_migrations WHERE version='0199'")).first()
    if entry is not None and entry[0] != UP_SHA:
        raise GuardBlocked('LEDGER_0199_PIN_MISMATCH')
    return entry


def _catalog_fingerprint(c):
    # Extract only the identical read-only expression from the pinned known SQL.
    expressions = re.findall(r"SELECT \((WITH target AS \(.*?FROM items)\) INTO current_fingerprint;", body('apply'), re.S)
    if len(expressions) != 2 or expressions[0] != expressions[1]:
        raise GuardBlocked('FINGERPRINT_QUERY_ENVELOPE_MISMATCH')
    with c.connection.driver_connection.cursor() as cursor:
        cursor.execute(expressions[0])
        return cursor.fetchone()[0]


def _fresh_prestate(c):
    # Run the pinned migration's SELECT/IF-only prefix in the same read-only
    # snapshot. Unsupported ACLs/roles/sources fail before operator quiescence.
    sql = body('apply')
    start = sql.index('DO $migration$')
    marker = ' -- END READ-ONLY FRESH PRESTATE\n'
    if sql.count(marker) != 1:
        raise GuardBlocked('FRESH_PRESTATE_ENVELOPE_MISMATCH')
    prefix = sql[start:sql.index(marker)]
    with c.connection.driver_connection.cursor() as cursor:
        cursor.execute(prefix + 'END;\n$migration$;')


def _stable(snapshot):
    # Business rows may legitimately change after our COMMIT. Their preservation
    # is checked atomically PRE/POST; reconciliation uses txid+ledger+live catalog.
    return {key: value for key, value in snapshot.items() if key != 'preserved'}


def snapshot(c, bound):
    identity(c, bound)
    entry = ledger(c, bound)
    marker = c.execute(text("SELECT obj_description(to_regclass('public.preparation_ingest_history_epoch'),'pg_class')")).scalar()
    if marker is None:
        if entry is not None or c.execute(text("SELECT to_regclass('public.preparation_document_context_epoch') IS NOT NULL OR to_regclass('public.preparation_ingest_events') IS NOT NULL OR to_regclass('public.preparation_document_context_events') IS NOT NULL")).scalar():
            raise GuardBlocked('PARTIAL_HISTORY_OR_LEDGER')
        _fresh_prestate(c)
        state = 'FRESH'
    elif marker.startswith('preparation0199/v1/ROLLED_BACK_CAPTURE_DETACHED/'):
        if entry is not None:
            raise GuardBlocked('ROLLED_BACK_LEDGER_CONFLICT')
        state = 'ROLLED_BACK'
    elif entry is None:
        raise GuardBlocked('HISTORY_WITHOUT_LEDGER')
    else:
        state = 'APPLIED'
    if marker is not None:
        prefix = 'preparation0199/v1/ROLLED_BACK_CAPTURE_DETACHED/' if state == 'ROLLED_BACK' else 'preparation0199/v1/'
        context_marker = c.execute(text("SELECT obj_description(to_regclass('public.preparation_document_context_epoch'),'pg_class')")).scalar()
        if marker != prefix + _catalog_fingerprint(c) or context_marker != marker:
            raise GuardBlocked('CURRENT_HISTORY_CATALOG_CHANGED')
    preserved = {}
    for name in SOURCES + ('list_profiles', 'em_journal_message_reading'):
        if c.execute(text('SELECT to_regclass(:name)'), {'name': 'public.' + name}).scalar() is not None:
            rows = c.exec_driver_sql('SELECT to_jsonb(t)::text FROM public."' + name + '" t ORDER BY to_jsonb(t)::text').scalars().all()
            preserved[name] = {'count': len(rows), 'sha256': hashlib.sha256(json.dumps(rows).encode()).hexdigest()}
    return {'state': state, 'marker': marker, 'ledger_entry': list(entry) if entry else None,
            'prior_ledger_sha256': ledger_digest(c), 'preserved': preserved}


def _unresolved(journal, bound):
    for path in Path(journal).glob('*.intent.json'):
        intent = json.loads(path.read_text())
        if intent.get('target') == asdict(bound):
            resolution = path.with_name(intent['operation'] + '.resolution.json')
            if not resolution.is_file():
                raise GuardBlocked('UNRESOLVED_OPERATION_RECONCILE_FIRST:' + intent['operation'])
            value = json.loads(resolution.read_text())
            if value.get('operation') != intent['operation'] or value.get('verdict') not in {'COMMITTED', 'ROLLED_BACK'}:
                raise GuardBlocked('INVALID_OPERATION_RESOLUTION')


def execute(engine, bound, journal=None, operation=None, *, action='apply', dry_run=True,
            _commit=None, _after_ddl=None):
    if action not in {'apply', 'rollback'}:
        raise GuardBlocked('EXPLICIT_ACTION_REQUIRED')
    sql = body(action)
    if dry_run:
        with engine.connect().execution_options(isolation_level='REPEATABLE READ') as c:
            c.exec_driver_sql('SET TRANSACTION READ ONLY')
            return {'execution_authorized': False, 'snapshot': snapshot(c, bound)}
    operation = str(uuid.UUID(operation))
    if (Path(journal) / (operation + '.intent.json')).exists():
        raise GuardBlocked('OPERATION_ALREADY_EXISTS_RECONCILE_ONLY')
    with engine.connect() as control:
        lock(control)
        try:
            _unresolved(journal, bound)
            with engine.connect().execution_options(isolation_level='SERIALIZABLE') as c:
                tx = c.begin(); attempted = False
                try:
                    identity(c, bound)
                    c.exec_driver_sql("SET LOCAL lock_timeout='5s'")
                    c.exec_driver_sql('LOCK TABLE public.schema_migrations IN ACCESS EXCLUSIVE MODE')
                    c.exec_driver_sql('LOCK TABLE public.document_ingests,public.draft_documents,public.inbound_message_attachments,public.order_documents IN ACCESS EXCLUSIVE MODE')
                    pre = snapshot(c, bound)
                    if (action == 'apply' and pre['state'] == 'APPLIED'):
                        with c.connection.driver_connection.cursor() as cursor:
                            cursor.execute(sql)  # Exact catalog fingerprint must still match.
                        tx.rollback()
                        return {'state': 'ALREADY_APPLIED', 'operation': operation}
                    if action == 'rollback' and pre['state'] == 'ROLLED_BACK':
                        tx.rollback()
                        return {'state': 'ALREADY_ROLLED_BACK', 'operation': operation}
                    if pre['state'] != ('FRESH' if action == 'apply' else 'APPLIED'):
                        raise GuardBlocked('UNEXPECTED_PRE_STATE')
                    with c.connection.driver_connection.cursor() as cursor:
                        cursor.execute(sql)
                    if _after_ddl:
                        _after_ddl(c)
                    if action == 'apply':
                        c.execute(text("INSERT INTO public.schema_migrations VALUES('0199',:sha,CURRENT_TIMESTAMP AT TIME ZONE 'UTC')"), {'sha': UP_SHA})
                    else:
                        changed = c.execute(text("DELETE FROM public.schema_migrations WHERE version='0199' AND checksum=:sha"), {'sha': UP_SHA})
                        if changed.rowcount != 1:
                            raise GuardBlocked('LEDGER_DELETE_MISMATCH')
                    post = snapshot(c, bound)
                    if pre['preserved'] != post['preserved']:
                        raise GuardBlocked('ORIGINALS_OR_PROFILES_CHANGED')
                    intent = {'operation': operation, 'target': asdict(bound), 'action': action,
                        'txid': c.execute(text('SELECT txid_current()')).scalar(), 'pre': pre, 'post': post,
                        'up_sha256': UP_SHA, 'down_sha256': DOWN_SHA}
                    durable(journal, operation + '.intent.json', intent)
                    attempted = True
                    (_commit or (lambda transaction: transaction.commit()))(tx)
                except Exception as exc:
                    if attempted:
                        c.invalidate()
                        raise CommitUnknown(operation) from exc
                    tx.rollback()
                    raise
        finally:
            release(control, operation)
    verdict = reconcile(engine, bound, journal, operation)
    if verdict != 'COMMITTED':
        raise CommitUnknown(operation)
    return {'state': 'COMMITTED', 'operation': operation, 'action': action}


def reconcile(engine, bound, journal, operation):
    operation = str(uuid.UUID(operation))
    intent = json.loads((Path(journal) / (operation + '.intent.json')).read_text())
    if intent.get('target') != asdict(bound) or intent.get('up_sha256') != UP_SHA or intent.get('down_sha256') != DOWN_SHA:
        raise GuardBlocked('INTENT_TARGET_OR_PIN_MISMATCH')
    with engine.connect() as control:
        lock(control)
        try:
            with engine.connect().execution_options(isolation_level='REPEATABLE READ') as c:
                c.exec_driver_sql('SET TRANSACTION READ ONLY')
                actual = snapshot(c, bound)
                status = c.execute(text('SELECT txid_status(:txid)'), {'txid': intent['txid']}).scalar()
                current_epoch = c.execute(text('SELECT txid_snapshot_xmax(txid_current_snapshot())')).scalar() >> 32
                verdict = 'UNKNOWN'
                if status == 'committed' and _stable(actual) == _stable(intent['post']) and current_epoch == intent['txid'] >> 32:
                    if intent['action'] != 'apply' or actual['ledger_entry'][1] == str(intent['txid'] & 0xffffffff):
                        verdict = 'COMMITTED'
                elif status == 'aborted' and _stable(actual) == _stable(intent['pre']):
                    verdict = 'ROLLED_BACK'
            durable(journal, operation + '.' + uuid.uuid4().hex + '.observation.json',
                    {'verdict': verdict, 'txid_status': status, 'actual': actual})
            resolution = Path(journal) / (operation + '.resolution.json')
            if verdict in {'COMMITTED', 'ROLLED_BACK'} and not resolution.exists():
                durable(journal, resolution.name, {'operation': operation, 'verdict': verdict})
            return verdict
        finally:
            release(control, operation)
