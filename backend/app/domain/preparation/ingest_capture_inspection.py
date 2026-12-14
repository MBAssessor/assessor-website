"""Read-only CURRENT catalog shape inspection, never historical attestation.

Internal only. No authorization, role attestation, baseline or receipt integration.
One statement observes a catalog snapshot; concurrent/future DDL remains possible.
"""
import hashlib
import json
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


_FUNCTIONS = {
    'preparation_ingest_history_reject': (
        'ead58d580976595975a82cfb42b16e075c3f7413279884c547d3632431167339', False, None),
    'preparation_ingest_history_append': (
        '5b6f3468a36ebc5c63a7e8be9643fd8a447aed3b19a1663517271741cd5b8cf4',
        True, ['search_path=pg_catalog, pg_temp']),
}
_TABLES = ['document_ingests', 'preparation_ingest_events', 'preparation_ingest_history_epoch']
_TRIGGERS = {
    'preparation_ingest_capture': ('document_ingests', 29, 'preparation_ingest_history_append'),
    'preparation_ingest_truncate_guard': ('document_ingests', 34, 'preparation_ingest_history_reject'),
    'preparation_ingest_epoch_guard': ('preparation_ingest_history_epoch', 58, 'preparation_ingest_history_reject'),
    'preparation_ingest_events_guard': ('preparation_ingest_events', 58, 'preparation_ingest_history_reject'),
}

_CATALOG = text("""
SELECT pg_catalog.json_build_object(
 'tables', (SELECT pg_catalog.json_agg(x) FROM (
   SELECT c.relname,c.relkind,c.relpersistence,c.relrowsecurity,c.relforcerowsecurity,c.relhasrules,
    EXISTS(SELECT 1 FROM pg_catalog.pg_inherits i WHERE i.inhrelid=c.oid OR i.inhparent=c.oid) AS inherited
   FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname=:schema AND c.relname IN
    ('document_ingests','preparation_ingest_events','preparation_ingest_history_epoch')
   ORDER BY c.relname LIMIT 4) x),
 'functions', (SELECT pg_catalog.json_agg(x) FROM (
   SELECT p.oid::bigint AS function_oid,p.proname,p.pronargs,
    CASE WHEN pg_catalog.octet_length(p.prosrc)<=8192 THEN
     pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex') END AS source_sha256,
    p.prosecdef,p.proconfig IS NULL AS no_config,
    p.proconfig=ARRAY['search_path=pg_catalog, pg_temp']::text[] AS fixed_config,p.prokind,p.provolatile,
    p.proparallel,p.proisstrict,p.proleakproof,p.proretset,
    p.proargmodes IS NULL AS no_argmodes,p.proallargtypes IS NULL AS no_allargtypes,
    l.lanname,rt.typname AS return_type,rn.nspname AS return_schema
   FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    JOIN pg_catalog.pg_language l ON l.oid=p.prolang
    JOIN pg_catalog.pg_type rt ON rt.oid=p.prorettype
    JOIN pg_catalog.pg_namespace rn ON rn.oid=rt.typnamespace
   WHERE n.nspname=:schema AND p.proname IN
    ('preparation_ingest_history_append','preparation_ingest_history_reject')
   ORDER BY p.proname,p.oid LIMIT 9) x),
 'triggers', (SELECT pg_catalog.json_agg(x) FROM (
   SELECT t.tgname,c.relname,t.tgtype,t.tgenabled,p.proname,t.tgfoid::bigint AS function_oid,fn.nspname AS function_schema,
    t.tgisinternal,t.tgconstraint::bigint AS tgconstraint,t.tgparentid::bigint AS tgparentid,t.tgdeferrable,t.tginitdeferred,
    t.tgnargs,pg_catalog.octet_length(t.tgargs)=0 AS no_args,t.tgattr::text='' AS no_attrs,
    t.tgqual IS NULL AS no_qualifier,t.tgoldtable IS NULL AS no_oldtable,t.tgnewtable IS NULL AS no_newtable
   FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
    JOIN pg_catalog.pg_namespace fn ON fn.oid=p.pronamespace
   WHERE n.nspname=:schema AND NOT t.tgisinternal AND c.relname IN
    ('document_ingests','preparation_ingest_events','preparation_ingest_history_epoch')
   ORDER BY t.tgname LIMIT 33) x),
 'replication_role', pg_catalog.current_setting('session_replication_role'))
""")


def _matches(catalog, schema):
    tables, functions, triggers = (catalog.get(key) or [] for key in ('tables', 'functions', 'triggers'))
    if len(tables) != 3 or len(functions) != 2 or len(triggers) != 4:
        return False
    if sorted(t['relname'] for t in tables) != _TABLES:
        return False
    if any(t['relkind'] != 'r' or t['relpersistence'] != 'p' or t['relrowsecurity']
           or t['relforcerowsecurity'] or t['relhasrules'] or t['inherited'] for t in tables):
        return False
    if {f['proname'] for f in functions} != set(_FUNCTIONS):
        return False
    for f in functions:
        sha, definer, config = _FUNCTIONS[f['proname']]
        if (f['source_sha256'] != sha
                or f['prosecdef'] is not definer
                or f['no_config' if config is None else 'fixed_config'] is not True
                or f['pronargs'] != 0 or f['lanname'] != 'plpgsql'
                or f['return_type'] != 'trigger' or f['return_schema'] != 'pg_catalog'
                or f['prokind'] != 'f' or f['provolatile'] != 'v' or f['proparallel'] != 'u'
                or f['proisstrict'] or f['proleakproof'] or f['proretset']
                or not f['no_argmodes'] or not f['no_allargtypes']):
            return False
    if {t['tgname'] for t in triggers} != set(_TRIGGERS):
        return False
    for t in triggers:
        expected_oid = {f['proname']: f['function_oid'] for f in functions}.get(t['proname'])
        if ((t['relname'], t['tgtype'], t['proname']) != _TRIGGERS[t['tgname']]
                or t['function_oid'] != expected_oid
                or t['function_schema'] != schema or t['tgenabled'] != 'O'
                or t['tgisinternal'] or t['tgconstraint'] != 0 or t['tgparentid'] != 0
                or t['tgdeferrable'] or t['tginitdeferred'] or t['tgnargs'] != 0
                or not all(t[key] for key in ('no_args', 'no_attrs', 'no_qualifier', 'no_oldtable', 'no_newtable'))):
            return False
    return catalog.get('replication_role') == 'origin'


def inspect_ingest_capture_in_session(db, *, schema):
    result = {'scope': 'current_ingest_capture_catalog_shape_only', 'state': 'unavailable',
              'catalog_sha256': None, 'configuration_matches': False,
              'role_privileges_attested': False, 'protection_verified': False,
              'source_change_history_verified': False, 'approved': False,
              'eligible_for_mapping': False}
    if (type(schema) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', schema)
            or db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql'):
        return result
    try:
        with db.begin_nested():
            catalog = db.execute(_CATALOG, {'schema': schema}).scalar_one()
            if not _matches(catalog, schema):
                return result
            digest = hashlib.sha256(json.dumps(catalog, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            return {**result, 'state': 'configuration_matches_untrusted',
                    'configuration_matches': True, 'catalog_sha256': digest}
    except (SQLAlchemyError, ValueError, TypeError, KeyError, AttributeError):
        return result
