"""Current direct application-role capabilities only, not a security attestation.

Conservatively rejects all memberships and switched identities. Does not inspect
arbitrary callable functions/extensions or establish past/future DDL continuity.
"""
import hashlib
import json
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


_CAPABILITIES = text("""
SELECT pg_catalog.json_build_object(
 'same_identity',current_user=session_user,
 'ordinary_role',NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls),
 'no_memberships',NOT EXISTS(SELECT 1 FROM pg_catalog.pg_roles other
   WHERE other.oid<>r.oid AND pg_catalog.pg_has_role(r.oid,other.oid,'MEMBER')),
 'origin_mode',pg_catalog.current_setting('session_replication_role')='origin',
 'cannot_set_replication',NOT pg_catalog.has_parameter_privilege(r.oid,'session_replication_role','SET,ALTER SYSTEM'),
 'cannot_create_schema',NOT pg_catalog.has_schema_privilege(r.oid,n.oid,'CREATE') AND n.nspowner<>r.oid,
 'cannot_create_database_objects',NOT pg_catalog.has_database_privilege(r.oid,d.oid,'CREATE') AND d.datdba<>r.oid,
 'tables',(SELECT pg_catalog.json_agg(x) FROM (
   SELECT c.relname,c.relowner<>r.oid AS not_owner,c.relkind='r' AS ordinary_table,
    NOT pg_catalog.has_table_privilege(r.oid,c.oid,'TRIGGER') AS cannot_trigger,
    NOT pg_catalog.has_table_privilege(r.oid,c.oid,'TRUNCATE') AS cannot_truncate,
    NOT (pg_catalog.has_table_privilege(r.oid,c.oid,'REFERENCES')
      OR pg_catalog.has_any_column_privilege(r.oid,c.oid,'REFERENCES')) AS cannot_reference,
    NOT (pg_catalog.has_table_privilege(r.oid,c.oid,'INSERT,UPDATE,DELETE')
      OR pg_catalog.has_any_column_privilege(r.oid,c.oid,'INSERT,UPDATE')) AS cannot_write
   FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid AND c.relname IN
    ('document_ingests','preparation_ingest_events','preparation_ingest_history_epoch')
   ORDER BY c.relname LIMIT 4) x),
 'functions',(SELECT pg_catalog.json_agg(x) FROM (
   SELECT p.proname,p.pronargs,p.proowner<>r.oid AS not_owner,
    NOT pg_catalog.has_function_privilege(r.oid,p.oid,'EXECUTE') AS cannot_execute
   FROM pg_catalog.pg_proc p WHERE p.pronamespace=n.oid AND p.proname IN
    ('preparation_ingest_history_append','preparation_ingest_history_reject')
   ORDER BY p.proname,p.oid LIMIT 9) x),
 'sequence',(SELECT pg_catalog.json_build_object('not_owner',c.relowner<>r.oid,
    'cannot_allocate_or_reset',NOT pg_catalog.has_sequence_privilege(r.oid,c.oid,'USAGE,UPDATE'))
   FROM pg_catalog.pg_class c WHERE c.relnamespace=n.oid AND c.relkind='S'
    AND c.relname='preparation_ingest_events_revision_seq'),
 'cannot_write_catalogs',NOT EXISTS(SELECT 1 FROM pg_catalog.pg_class c
   JOIN pg_catalog.pg_namespace cn ON cn.oid=c.relnamespace
   WHERE cn.nspname='pg_catalog' AND c.relkind='r'
    AND (pg_catalog.has_table_privilege(r.oid,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
      OR pg_catalog.has_any_column_privilege(r.oid,c.oid,'INSERT,UPDATE'))))
FROM pg_catalog.pg_roles r CROSS JOIN pg_catalog.pg_namespace n CROSS JOIN pg_catalog.pg_database d
WHERE r.rolname=current_user AND n.nspname=:schema AND d.datname=pg_catalog.current_database()
""")


# PG13 has no parameter ACLs or has_parameter_privilege. Only superusers may
# change session_replication_role; the existing no-membership check also rejects
# any SET ROLE path to a privileged identity. Keep PG16's parameter ACL check.
_CAPABILITIES_PG13 = text(_CAPABILITIES.text.replace(
    "NOT pg_catalog.has_parameter_privilege(r.oid,'session_replication_role','SET,ALTER SYSTEM')",
    "NOT r.rolsuper"))


def _server_major(db):
    version = db.connection().dialect.server_version_info
    if (type(version) is not tuple or not version or type(version[0]) is not int
            or version[0] not in (13, 16)):
        return None
    return version[0]


def _query_for_major(major):
    return _CAPABILITIES_PG13 if major == 13 else _CAPABILITIES if major == 16 else None


def _matches(catalog):
    scalar_checks = ('same_identity', 'ordinary_role', 'no_memberships', 'origin_mode',
                     'cannot_set_replication', 'cannot_create_schema', 'cannot_create_database_objects',
                     'cannot_write_catalogs')
    if any(catalog.get(key) is not True for key in scalar_checks):
        return False
    tables = catalog.get('tables') or []
    if (len(tables) != 3 or [t['relname'] for t in tables] !=
            ['document_ingests', 'preparation_ingest_events', 'preparation_ingest_history_epoch']):
        return False
    for table in tables:
        if any(table[key] is not True for key in ('not_owner', 'ordinary_table', 'cannot_trigger', 'cannot_truncate', 'cannot_reference')):
            return False
        if table['relname'] != 'document_ingests' and table['cannot_write'] is not True:
            return False
    functions = catalog.get('functions') or []
    if len(functions) != 2 or [f['proname'] for f in functions] != [
            'preparation_ingest_history_append', 'preparation_ingest_history_reject']:
        return False
    if any(f['pronargs'] != 0 or f['not_owner'] is not True or f['cannot_execute'] is not True for f in functions):
        return False
    sequence = catalog.get('sequence') or {}
    return sequence.get('not_owner') is True and sequence.get('cannot_allocate_or_reset') is True


def inspect_ingest_app_role_in_session(db, *, schema):
    result = {'scope': 'current_direct_ingest_app_role_capabilities_only', 'state': 'unavailable',
              'direct_capabilities_match': False, 'capabilities_sha256': None,
              'all_callable_paths_attested': False, 'authenticated_origin_attested': False, 'protection_verified': False,
              'source_change_history_verified': False, 'approved': False, 'eligible_for_mapping': False}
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
            return {**result, 'state': 'direct_capabilities_match_untrusted',
                    'direct_capabilities_match': True, 'capabilities_sha256': sha}
    except (SQLAlchemyError, ValueError, TypeError, KeyError, AttributeError):
        return result
