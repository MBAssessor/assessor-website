"""Explicit local 0198 executor. No CLI, startup hook or deployment authority.

Original SQL is pinned and its outer transaction is replaced by one transaction
containing both DDL and the existing migration ledger write. Unknown COMMIT
outcomes require reconciliation; execute never retries an operation.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid

from sqlalchemy import text
from .guard_0198 import ACTIVE, ARCHIVE, UP_SHA, Target, check, GuardBlocked

DOWN_SHA = '6c1fd100893a2b8e10f94eed059afee2d5a334e68af10809ea06acf2cae8cfd6'
LOCK = int.from_bytes(hashlib.sha256(b'assessor_migrations').digest()[:8], 'big', signed=True)


class CommitUnknown(RuntimeError):
    """Only reconcile the durable operation; do not retry it."""


@dataclass(frozen=True)
class BoundTarget:
    target: Target
    system_identifier: str
    schema_oid: int
    role: str


def identity(c, bound):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}', bound.target.schema):
        raise GuardBlocked('INVALID_EXPLICIT_SCHEMA')
    # Put pg_temp last explicitly, preventing pooled temporary tables from
    # shadowing the bound schema's ledger, profiles or reading markers.
    c.exec_driver_sql('SET LOCAL search_path="' + bound.target.schema + '",pg_catalog,pg_temp')
    c.info['controlled0198_schema'] = bound.target.schema
    row = c.execute(text("SELECT system_identifier::text, "
        "(SELECT oid FROM pg_namespace WHERE nspname=current_schema()), "
        "current_user, session_user FROM pg_control_system()")).one()
    if tuple(row) != (bound.system_identifier, bound.schema_oid, bound.role, bound.role):
        raise GuardBlocked('BOUND_TARGET_MISMATCH')


def body(action):
    name = '0198_em_journal_message_reading' + ('__rollback' if action == 'archive' else '') + '.sql'
    raw = (Path(__file__).parent / 'postgresql' / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != (DOWN_SHA if action == 'archive' else UP_SHA):
        raise GuardBlocked('SQL_PIN_MISMATCH')
    match = re.fullmatch(r'(?:--[^\n]*\n)*BEGIN;\n(DO \$(?:migration|rollback)\$\n.*\nEND \$(?:migration|rollback)\$;)\nCOMMIT;\n?', raw.decode().replace('\r\n', '\n'), re.S)
    if not match:
        raise GuardBlocked('SQL_ENVELOPE_MISMATCH')
    return match[1]


def qualified(c, name):
    return '"' + c.info['controlled0198_schema'] + '"."' + name + '"'


def metadata(c):
    if c.execute(text("SELECT EXISTS(SELECT FROM pg_event_trigger WHERE evtenabled<>'D')")).scalar():
        raise GuardBlocked('DDL_EVENT_TRIGGER_PRESENT')
    rows = c.execute(text("SELECT c.oid,c.relname,c.relkind,c.relpersistence,c.relrowsecurity,c.relforcerowsecurity, "
        "pg_get_userbyid(c.relowner)=current_user AS owned, "
        "EXISTS(SELECT FROM pg_inherits WHERE inhrelid=c.oid OR inhparent=c.oid) AS inherited, "
        "EXISTS(SELECT FROM pg_trigger WHERE tgrelid=c.oid AND NOT tgisinternal) AS triggered, "
        "EXISTS(SELECT FROM pg_rewrite WHERE ev_class=c.oid) AS ruled "
        "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname=current_schema() AND c.relname IN "
        "('clients','users','order_submission_messages','list_profiles','schema_migrations',:active,:archive)"),
        {'active': ACTIVE, 'archive': ARCHIVE}).mappings().all()
    if not any(r['relname'] == 'list_profiles' for r in rows):
        raise GuardBlocked('PROFILE_TABLE_REQUIRED')
    for r in rows:
        if (r['relkind'], r['relpersistence'], r['relrowsecurity'], r['relforcerowsecurity'],
                r['owned'], r['inherited'], r['triggered'], r['ruled']) != ('r', 'p', False, False, True, False, False, False):
            raise GuardBlocked('UNSUPPORTED_RELATION_METADATA')
    if any(r['relname'] == 'schema_migrations' for r in rows):
        columns = c.execute(text("SELECT attname,format_type(atttypid,atttypmod),attnotnull,atthasdef "
            "FROM pg_attribute WHERE attrelid=CAST(:table AS regclass) AND attnum>0 AND NOT attisdropped ORDER BY attnum"), {'table': qualified(c, 'schema_migrations')}).all()
        if [tuple(r) for r in columns] != [('version','text',True,False),('checksum','text',True,False),('applied_at','timestamp without time zone',True,False)]:
            raise GuardBlocked('STRICT_LEDGER_COLUMNS_REQUIRED')
        constraints = c.execute(text("SELECT contype FROM pg_constraint WHERE conrelid=CAST(:table AS regclass)"), {'table': qualified(c, 'schema_migrations')}).scalars().all()
        if constraints != ['p']:
            raise GuardBlocked('STRICT_LEDGER_CONSTRAINTS_REQUIRED')
    return rows


def fingerprint(c, target, writer=False):
    state = check(c, target, _writer=writer).state
    metadata(c)
    result = {'state': state, 'tables': {}}
    for name in ['list_profiles', ACTIVE, ARCHIVE, 'schema_migrations']:
        found = c.execute(text("SELECT oid::bigint,xmin::text FROM pg_class WHERE relnamespace=current_schema()::regnamespace AND relname=:name"), {'name': name}).first()
        if found:
            rows = c.execute(text('SELECT to_jsonb(t)::text FROM ' + qualified(c, name) + ' t ORDER BY to_jsonb(t)::text')).scalars().all()
            result['tables'][name] = {'oid': found[0], 'xmin': found[1], 'count': len(rows),
                'sha256': hashlib.sha256(json.dumps(rows).encode()).hexdigest()}
            if name == 'schema_migrations':
                result['tables'][name]['version_xmin'] = c.execute(text('SELECT xmin::text FROM ' + qualified(c, name) + " WHERE version='0198'")).scalar()
    return result


def durable(directory, name, value):
    directory = Path(directory)
    if not directory.is_absolute() or not directory.is_dir() or any(p.is_symlink() for p in [directory, *directory.parents]):
        raise GuardBlocked('PRIVATE_JOURNAL_REQUIRED')
    if os.name == 'posix' and (directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077):
        raise GuardBlocked('PRIVATE_JOURNAL_REQUIRED')
    fd = os.open(directory / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(value, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    if os.name == 'posix':
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def lock(c):
    if not c.execute(text('SELECT pg_try_advisory_lock(:key)'), {'key': LOCK}).scalar():
        raise GuardBlocked('MIGRATION_LOCK_BUSY')
    c.commit()


def unlock(c):
    c.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': LOCK})
    c.commit()


def release(c, operation=None):
    primary_exception = sys.exc_info()[0] is not None
    try:
        unlock(c)
    except Exception as exc:
        c.invalidate()
        if primary_exception:
            return  # Preserve the original error, especially CommitUnknown(UUID).
        if operation:
            raise CommitUnknown(operation) from exc
        raise


def unresolved(journal, bound):
    for path in Path(journal).glob('*.intent.json'):
        intent = json.loads(path.read_text())
        if intent['target'] == asdict(bound):
            resolution = path.with_name(intent['operation'] + '.resolution.json')
            if not resolution.exists():
                raise GuardBlocked('UNRESOLVED_OPERATION_RECONCILE_FIRST:' + intent['operation'])
            receipt = json.loads(resolution.read_text())
            if receipt.get('operation') != intent['operation'] or receipt.get('verdict') not in {'COMMITTED', 'ROLLED_BACK'}:
                raise GuardBlocked('INVALID_OPERATION_RESOLUTION')


def snapshot(c, bound):
    c.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    c.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    identity(c, bound)
    return fingerprint(c, bound.target)


def reconcile(engine, bound, journal, operation):
    operation = str(uuid.UUID(operation))
    intent = json.loads((Path(journal) / (operation + '.intent.json')).read_text())
    if intent['target'] != asdict(bound):
        raise GuardBlocked('INTENT_TARGET_MISMATCH')
    with engine.connect() as control:
        lock(control)
        try:
            with engine.connect() as c:
                actual = snapshot(c, bound)
                status = c.execute(text('SELECT txid_status(:txid)'), {'txid': intent['txid']}).scalar()
                current_epoch = c.execute(text('SELECT txid_snapshot_xmax(txid_current_snapshot())')).scalar() >> 32
                post_table = actual['tables'].get(ACTIVE if intent['action'] == 'apply' else ARCHIVE, {})
                witness_xmin = (actual['tables'].get('schema_migrations', {}).get('version_xmin')
                    if intent['action'] == 'apply' else post_table.get('xmin'))
                verdict = 'UNKNOWN'
                if (status == 'committed' and actual == intent['post']
                        and current_epoch == intent['txid'] >> 32
                        and witness_xmin == str(intent['txid'] & 0xffffffff)):
                    verdict = 'COMMITTED'
                elif status == 'aborted' and actual == intent['pre']:
                    verdict = 'ROLLED_BACK'
            durable(journal, operation + '.' + uuid.uuid4().hex + '.observation.json', {'verdict': verdict, 'txid_status': status, 'actual': actual})
            if verdict in {'COMMITTED', 'ROLLED_BACK'}:
                resolution = Path(journal) / (operation + '.resolution.json')
                if not resolution.exists():
                    durable(journal, resolution.name, {'verdict': verdict, 'operation': operation})
            return verdict
        finally:
            release(control, operation)


def execute(engine, bound, journal=None, operation=None, *, action='apply', dry_run=True, _commit=None, _after_ddl=None):
    if action not in {'apply', 'archive'}:
        raise GuardBlocked('EXPLICIT_ACTION_REQUIRED')
    sql = body(action)
    if dry_run:
        with engine.connect() as c:
            return {'execution_authorized': False, 'snapshot': snapshot(c, bound)}
    operation = str(uuid.UUID(operation))
    if (Path(journal) / (operation + '.intent.json')).exists():
        raise GuardBlocked('OPERATION_ALREADY_EXISTS_RECONCILE_ONLY')
    with engine.connect() as control:
        lock(control)
        attempted = False
        try:
            unresolved(journal, bound)
            with engine.connect().execution_options(isolation_level='SERIALIZABLE') as c:
                tx = c.begin()
                attempted = False
                try:
                    c.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
                    c.exec_driver_sql("SET LOCAL lock_timeout='2s'")
                    identity(c, bound)
                    relations = metadata(c)
                    for r in sorted(relations, key=lambda r: r['relname']):
                        c.exec_driver_sql('LOCK TABLE ' + qualified(c, r['relname']) + ' IN ACCESS EXCLUSIVE MODE')
                    pre = fingerprint(c, bound.target, True)
                    if pre['state'] not in ({'UP_CANDIDATE','ARCHIVED'} if action == 'apply' else {'APPLIED'}):
                        raise GuardBlocked('UNEXPECTED_PRE_STATE')
                    if action == 'apply':
                        c.exec_driver_sql('CREATE TABLE IF NOT EXISTS ' + qualified(c, 'schema_migrations') + '(version TEXT PRIMARY KEY,checksum TEXT NOT NULL,applied_at TIMESTAMP NOT NULL)')
                    with c.connection.driver_connection.cursor() as cursor:
                        cursor.execute(sql)
                    if _after_ddl:
                        _after_ddl(c)
                    if action == 'apply':
                        c.execute(text('INSERT INTO ' + qualified(c, 'schema_migrations') + " VALUES('0198',:sha,CURRENT_TIMESTAMP AT TIME ZONE 'UTC')"), {'sha': UP_SHA})
                    else:
                        result = c.execute(text('DELETE FROM ' + qualified(c, 'schema_migrations') + " WHERE version='0198' AND checksum=:sha"), {'sha': UP_SHA})
                        if result.rowcount != 1:
                            raise GuardBlocked('LEDGER_DELETE_MISMATCH')
                    post = fingerprint(c, bound.target, True)
                    if pre['tables']['list_profiles'] != post['tables']['list_profiles']:
                        raise GuardBlocked('PROFILE_CHANGED')
                    source = pre['tables'].get(ACTIVE) or pre['tables'].get(ARCHIVE)
                    dest = post['tables'].get(ACTIVE) or post['tables'].get(ARCHIVE)
                    if source and any(source[k] != dest[k] for k in ('oid','count','sha256')):
                        raise GuardBlocked('READING_MARKERS_CHANGED')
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
            release(control, operation if attempted else None)
    return reconcile(engine, bound, journal, operation)
