"""Current append-function owner's protected-object rights, not full attestation."""
import hashlib
import json
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from .ingest_role_inspection import _server_major


_OWNER = text("""
SELECT pg_catalog.json_build_object(
 'supported_version',pg_catalog.current_setting('server_version_num')::integer BETWEEN 160000 AND 169999,
 'owner_oid',r.oid::bigint,'function_oid',p.oid::bigint,
 'restricted_role',NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreatedb
   OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls),
 'no_memberships',NOT EXISTS(SELECT 1 FROM pg_catalog.pg_roles other
   WHERE other.oid<>r.oid AND pg_catalog.pg_has_role(r.oid,other.oid,'MEMBER')),
 'caller_separate',current_user=session_user AND NOT pg_catalog.pg_has_role(current_user,r.oid,'MEMBER')
   AND NOT pg_catalog.pg_has_role(session_user,r.oid,'MEMBER'),
 'no_replication_authority',NOT pg_catalog.has_parameter_privilege(r.oid,'session_replication_role','SET,ALTER SYSTEM'),
 'schema_usage_only',n.nspowner<>r.oid AND pg_catalog.has_schema_privilege(r.oid,n.oid,'USAGE')
   AND NOT pg_catalog.has_schema_privilege(r.oid,n.oid,'CREATE,USAGE WITH GRANT OPTION'),
 'database_not_owned_or_creatable',d.datdba<>r.oid AND NOT pg_catalog.has_database_privilege(r.oid,d.oid,'CREATE'),
 'tables',(SELECT pg_catalog.json_agg(x) FROM (
   SELECT c.relname,c.relkind='r' AND c.relowner<>r.oid AS ordinary_not_owned,
    pg_catalog.has_table_privilege(r.oid,c.oid,'SELECT') AS can_select,
    pg_catalog.has_table_privilege(r.oid,c.oid,'INSERT') AS can_insert,
    NOT (pg_catalog.has_table_privilege(r.oid,c.oid,'UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
      OR pg_catalog.has_any_column_privilege(r.oid,c.oid,'UPDATE,REFERENCES')) AS no_other_rights,
    NOT pg_catalog.has_any_column_privilege(r.oid,c.oid,'SELECT') AS no_column_select,
    NOT pg_catalog.has_any_column_privilege(r.oid,c.oid,'INSERT') AS no_column_insert,
    NOT (pg_catalog.has_table_privilege(r.oid,c.oid,'SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION')
      OR pg_catalog.has_any_column_privilege(r.oid,c.oid,'SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION')) AS no_delegation
   FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid AND c.relname IN
    ('document_ingests','preparation_ingest_events','preparation_ingest_history_epoch')
   ORDER BY c.relname LIMIT 4) x),
 'functions',(SELECT pg_catalog.json_agg(x) FROM (
   SELECT f.proname,f.pronargs,f.proowner=r.oid AS owned,
    pg_catalog.has_function_privilege(r.oid,f.oid,'EXECUTE') AS executable
   FROM pg_catalog.pg_proc f WHERE f.pronamespace=n.oid AND f.proname IN
    ('preparation_ingest_history_append','preparation_ingest_history_reject')
   ORDER BY f.proname,f.oid LIMIT 9) x),
 'sequence',(SELECT pg_catalog.json_build_object('not_owned',c.relowner<>r.oid,
    'usage_only',pg_catalog.has_sequence_privilege(r.oid,c.oid,'USAGE')
      AND NOT pg_catalog.has_sequence_privilege(r.oid,c.oid,'SELECT,UPDATE,USAGE WITH GRANT OPTION'))
   FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid AND c.relkind='S'
    AND c.relname='preparation_ingest_events_revision_seq'),
 'no_catalog_writes',NOT EXISTS(SELECT 1 FROM pg_catalog.pg_class c
   JOIN pg_catalog.pg_namespace cn ON cn.oid=c.relnamespace
   WHERE cn.nspname='pg_catalog' AND c.relkind='r'
    AND (pg_catalog.has_table_privilege(r.oid,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
      OR pg_catalog.has_any_column_privilege(r.oid,c.oid,'INSERT,UPDATE'))))
FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 JOIN pg_catalog.pg_roles r ON r.oid=p.proowner
 CROSS JOIN pg_catalog.pg_database d
WHERE n.nspname=:schema AND p.proname='preparation_ingest_history_append' AND p.pronargs=0
 AND d.datname=pg_catalog.current_database()
""")


_OWNER_PG13 = text(_OWNER.text.replace(
    "BETWEEN 160000 AND 169999", "BETWEEN 130000 AND 139999").replace(
    "NOT pg_catalog.has_parameter_privilege(r.oid,'session_replication_role','SET,ALTER SYSTEM')",
    "NOT r.rolsuper"))


def _query_for_major(major):
    return _OWNER_PG13 if major == 13 else _OWNER if major == 16 else None


def _matches(catalog):
    if any(catalog.get(key) is not True for key in ('supported_version', 'restricted_role', 'no_memberships', 'caller_separate',
            'no_replication_authority', 'schema_usage_only', 'database_not_owned_or_creatable', 'no_catalog_writes')):
        return False
    tables = catalog.get('tables') or []
    expected = [('document_ingests', False, False), ('preparation_ingest_events', False, True),
                ('preparation_ingest_history_epoch', True, False)]
    if len(tables) != len(expected):
        return False
    for table, (name, select, insert) in zip(tables, expected):
        if (table['relname'] != name or table['can_select'] is not select or table['can_insert'] is not insert
                or table['ordinary_not_owned'] is not True or table['no_other_rights'] is not True or table['no_delegation'] is not True
                or not select and table['no_column_select'] is not True
                or not insert and table['no_column_insert'] is not True):
            return False
    functions = catalog.get('functions') or []
    if len(functions) != 2:
        return False
    for function, name, owned in zip(functions, ['preparation_ingest_history_append', 'preparation_ingest_history_reject'], [True, False]):
        if (function['proname'] != name or function['pronargs'] != 0 or function['owned'] is not owned
                or function['executable'] is not owned):
            return False
    sequence = catalog.get('sequence') or {}
    return sequence.get('not_owned') is True and sequence.get('usage_only') is True


def inspect_ingest_definer_in_session(db, *, schema):
    result = {'scope': 'current_ingest_definer_protected_object_capabilities_only', 'state': 'unavailable',
              'definer_capabilities_match': False, 'capabilities_sha256': None,
              'all_callable_paths_attested': False, 'authenticated_origin_attested': False,
              'protection_verified': False, 'source_change_history_verified': False,
              'approved': False, 'eligible_for_mapping': False}
    if (type(schema) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', schema)
            or db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql'):
        return result
    try:
        with db.begin_nested():
            query = _query_for_major(_server_major(db))
            if query is None:
                return result
            catalog = db.execute(query, {'schema': schema}).scalar_one_or_none()
            if catalog is None or not _matches(catalog):
                return result
            sha = hashlib.sha256(json.dumps(catalog, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            return {**result, 'state': 'definer_capabilities_match_untrusted',
                    'definer_capabilities_match': True, 'capabilities_sha256': sha}
    except (SQLAlchemyError, ValueError, TypeError, KeyError, AttributeError):
        return result
