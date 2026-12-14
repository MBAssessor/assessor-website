"""One-statement CURRENT catalog observations; no protection/history attestation.

Catalog/ACL observations are not a DDL barrier or a trusted history baseline.
Pinned history structure is observed; callable paths and authenticated origin
remain unchecked. Matching structure is not historical enforcement proof.
"""
import hashlib
import json
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from . import ingest_capture_inspection as capture
from . import ingest_role_inspection as application
from . import ingest_definer_inspection as definer
from . import ingest_structure_inspection as structure


# Reuse bounded catalog projections, never call three wrappers sequentially.
# The same bind is used throughout; schema is not interpolated into SQL.
_QUERY = text("SELECT pg_catalog.json_build_object("
              "'contract_version',1,"
              "'current_role_oid',(SELECT oid::bigint FROM pg_catalog.pg_roles WHERE rolname=current_user),"
              "'session_role_oid',(SELECT oid::bigint FROM pg_catalog.pg_roles WHERE rolname=session_user),"
              "'database_oid',(SELECT oid::bigint FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database()),"
              "'schema_oid',(SELECT oid::bigint FROM pg_catalog.pg_namespace WHERE nspname=:schema),"
              "'relation_oids',(SELECT pg_catalog.json_agg(x) FROM ("
              "SELECT relname,oid::bigint AS oid FROM pg_catalog.pg_class "
              "WHERE relnamespace=(SELECT oid FROM pg_catalog.pg_namespace WHERE nspname=:schema) "
              "AND relname IN ('document_ingests','preparation_ingest_events','preparation_ingest_history_epoch',"
              "'preparation_ingest_events_revision_seq') ORDER BY relname LIMIT 5) x),"
              "'capture',(" + capture._CATALOG.text + "),"
              "'application',(" + application._CAPABILITIES.text + "),"
              "'definer',(" + definer._OWNER.text + "),"
              "'structure',(" + structure._STRUCTURE.text + "))")


# Select before parsing: PostgreSQL resolves even unreachable CASE function
# references, so the PG13 statement must not mention parameter-ACL functions.
_QUERY_PG13 = text(_QUERY.text.replace(
    application._CAPABILITIES.text, application._CAPABILITIES_PG13.text).replace(
    definer._OWNER.text, definer._OWNER_PG13.text).replace(
    structure._STRUCTURE.text, structure._STRUCTURE_PG13.text))


def _query_for_major(major):
    return _QUERY_PG13 if major == 13 else _QUERY if major == 16 else None


def inspect_ingest_protection_snapshot_in_session(db, *, schema):
    result = {'scope': 'single_statement_current_ingest_catalog_observations_only', 'state': 'unavailable',
              'checks': {'capture': False, 'application': False, 'definer': False, 'structure': False},
              'snapshot_sha256': None, 'current_checks_match': False,
              'identity_binding': None,
              'object_constraints_attested': False, 'ddl_continuity_attested': False,
              'authenticated_origin_attested': False, 'all_callable_paths_attested': False,
              'protection_verified': False, 'source_change_history_verified': False,
              'approved': False, 'eligible_for_mapping': False}
    if (type(schema) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', schema)
            or db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql'):
        return result
    try:
        with db.begin_nested():
            major = application._server_major(db)
            query = _query_for_major(major)
            if query is None:
                return result
            observed = db.execute(query, {'schema': schema}).scalar_one()
            if (observed['contract_version'] != 1 or not observed['schema_oid'] or not observed['database_oid']
                    or not observed['current_role_oid'] or observed['current_role_oid'] != observed['session_role_oid']):
                return result
            checks = {'capture': observed['capture'] is not None and capture._matches(observed['capture'], schema),
                      'application': observed['application'] is not None and application._matches(observed['application']),
                      'definer': observed['definer'] is not None and definer._matches(observed['definer']),
                      'structure': observed['structure'] is not None and structure._matches(observed['structure'], major)}
            result = {**result, 'checks': checks}
            if not all(checks.values()):
                return result
            append = next(f for f in observed['capture']['functions'] if f['proname'] == 'preparation_ingest_history_append')
            if observed['definer']['function_oid'] != append['function_oid']:
                return result
            relations = observed['relation_oids'] or []
            if len(relations) != 4 or [r['relname'] for r in relations] != [
                    'document_ingests', 'preparation_ingest_events', 'preparation_ingest_events_revision_seq',
                    'preparation_ingest_history_epoch']:
                return result
            digest = hashlib.sha256(json.dumps(observed, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            return {**result, 'state': 'current_checks_match_untrusted', 'current_checks_match': True,
                    'snapshot_sha256': digest,
                    'identity_binding': {'database_oid': observed['database_oid'], 'schema_oid': observed['schema_oid'],
                        'source_relation_oid': next(r['oid'] for r in relations if r['relname'] == 'document_ingests')}}
    except (SQLAlchemyError, ValueError, TypeError, KeyError, AttributeError):
        return result
