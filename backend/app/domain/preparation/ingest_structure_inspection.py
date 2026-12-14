"""Pinned PG13/PG16 history structure observations only; never learns a live baseline."""
import hashlib
import json
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from .ingest_role_inspection import _server_major


_EXPECTED_SHA256 = 'd78b7482c544c7ddc80479f2d056ad0b40bcac200833dde33a8485c50f44c687'
_STRUCTURE = text("""
WITH objects AS (
 SELECT c.oid,c.relname,c.relkind,c.relpersistence,c.relrowsecurity,c.relforcerowsecurity,c.relhasrules
 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname=:schema AND c.relname IN
 ('preparation_ingest_history_epoch','preparation_ingest_events','preparation_ingest_events_revision_seq')
), bounded AS (SELECT * FROM objects ORDER BY relname LIMIT 4)
SELECT pg_catalog.json_build_object(
 'pg16',pg_catalog.current_setting('server_version_num')::integer BETWEEN 160000 AND 169999,
 'objects',(SELECT pg_catalog.json_agg(x) FROM (
  SELECT b.relname,b.relkind,b.relpersistence,b.relrowsecurity,b.relforcerowsecurity,b.relhasrules,
   EXISTS(SELECT 1 FROM pg_catalog.pg_inherits i WHERE i.inhrelid=b.oid OR i.inhparent=b.oid) AS inherited
  FROM bounded b ORDER BY b.relname) x),
 'columns',(SELECT pg_catalog.json_agg(x) FROM (
  SELECT b.relname,a.attnum,a.attname,a.attnotnull,a.attisdropped,a.attidentity,a.attgenerated,
   a.atttypmod,a.attndims,a.attcollation::bigint AS collation,tn.nspname AS type_schema,t.typname,
   CASE WHEN ad.oid IS NULL THEN NULL
    WHEN pg_catalog.octet_length(ad.adbin::text)>8192 THEN 'oversized_default'
    WHEN b.relname='preparation_ingest_events' AND a.attname='revision'
     AND pg_catalog.octet_length(ad.adbin::text)<=8192
     AND ad.adbin::text LIKE ('{FUNCEXPR ' || pg_catalog.chr(58) || 'funcid ' || 'pg_catalog.nextval(regclass)'::regprocedure::oid::text || ' %')
     AND pg_catalog.pg_get_expr(ad.adbin,ad.adrelid) IN
       ('nextval(''preparation_ingest_events_revision_seq''::regclass)',
        'nextval(''' || :schema || '.preparation_ingest_events_revision_seq''::regclass)')
     AND (SELECT count(*) FROM pg_catalog.pg_depend dep WHERE dep.classid='pg_catalog.pg_attrdef'::regclass
       AND dep.objid=ad.oid AND dep.refclassid='pg_catalog.pg_class'::regclass AND dep.deptype='n')=1
     AND EXISTS(SELECT 1 FROM pg_catalog.pg_depend dep JOIN objects seq ON seq.oid=dep.refobjid
       WHERE dep.classid='pg_catalog.pg_attrdef'::regclass AND dep.objid=ad.oid
       AND dep.refclassid='pg_catalog.pg_class'::regclass AND dep.deptype='n'
       AND seq.relname='preparation_ingest_events_revision_seq') THEN 'bound_revision_sequence'
    WHEN pg_catalog.octet_length(ad.adbin::text)<=8192 THEN
      pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
       pg_catalog.regexp_replace(ad.adbin::text,pg_catalog.chr(58)||'location -?[0-9]+',pg_catalog.chr(58)||'location -1','g'),'UTF8')),'hex')
    ELSE 'oversized_default' END AS default_shape
  FROM bounded b JOIN pg_catalog.pg_attribute a ON a.attrelid=b.oid
   JOIN pg_catalog.pg_type t ON t.oid=a.atttypid JOIN pg_catalog.pg_namespace tn ON tn.oid=t.typnamespace
   LEFT JOIN pg_catalog.pg_attrdef ad ON ad.adrelid=b.oid AND ad.adnum=a.attnum
  WHERE b.relkind='r' AND a.attnum>0 ORDER BY b.relname,a.attnum LIMIT 17) x),
 'constraints',(SELECT pg_catalog.json_agg(x) FROM (
  SELECT b.relname,c.conname,c.contype,c.conkey,c.confkey,c.convalidated,c.condeferrable,c.condeferred,
   c.connoinherit,c.conislocal,c.coninhcount,c.conparentid=0 AS no_parent,
   c.confupdtype,c.confdeltype,c.confmatchtype,
   CASE WHEN c.confrelid=0 THEN 'none' WHEN c.confrelid=(SELECT oid FROM objects
     WHERE relname='preparation_ingest_history_epoch') THEN 'bound_epoch' ELSE 'other' END AS target,
   CASE WHEN c.conbin IS NULL THEN NULL WHEN pg_catalog.octet_length(c.conbin::text)<=16384 THEN
     pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
      pg_catalog.regexp_replace(c.conbin::text,pg_catalog.chr(58)||'location -?[0-9]+',pg_catalog.chr(58)||'location -1','g'),'UTF8')),'hex')
    ELSE 'oversized_check' END AS check_shape
  FROM bounded b JOIN pg_catalog.pg_constraint c ON c.conrelid=b.oid
  ORDER BY b.relname,c.conname LIMIT 33) x),
 'indexes',(SELECT pg_catalog.json_agg(x) FROM (
  SELECT b.relname,ic.relname AS index_name,am.amname,i.indisunique,i.indisprimary,i.indisvalid,
   i.indisready,i.indislive,i.indimmediate,i.indisexclusion,i.indnullsnotdistinct,
   i.indnkeyatts,i.indnatts,i.indkey::text AS keys,i.indclass::text AS opclasses,
   i.indcollation::text AS collations,i.indoption::text AS options,
   i.indexprs IS NULL AS no_expressions,i.indpred IS NULL AS no_predicate,
   ic.relpersistence,ic.relkind
  FROM bounded b JOIN pg_catalog.pg_index i ON i.indrelid=b.oid
   JOIN pg_catalog.pg_class ic ON ic.oid=i.indexrelid JOIN pg_catalog.pg_am am ON am.oid=ic.relam
  ORDER BY b.relname,ic.relname LIMIT 17) x),
 'foreign_key_triggers',(SELECT pg_catalog.json_agg(x) FROM (
  SELECT b.relname,c.conname,fn.nspname AS function_schema,p.proname,t.tgtype,t.tgenabled,
   t.tgdeferrable,t.tginitdeferred,t.tgnargs,
   pg_catalog.octet_length(t.tgargs)=0 AS no_args,t.tgattr::text='' AS no_attrs,
   t.tgqual IS NULL AS no_qualifier,t.tgoldtable IS NULL AS no_oldtable,t.tgnewtable IS NULL AS no_newtable,
   other.relname AS other_table,c.conrelid=(SELECT oid FROM objects WHERE relname='preparation_ingest_events') AS bound_constraint,
   c.confrelid=(SELECT oid FROM objects WHERE relname='preparation_ingest_history_epoch') AS bound_target
  FROM bounded b JOIN pg_catalog.pg_trigger t ON t.tgrelid=b.oid
   LEFT JOIN pg_catalog.pg_constraint c ON c.oid=t.tgconstraint
   JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid JOIN pg_catalog.pg_namespace fn ON fn.oid=p.pronamespace
   LEFT JOIN objects other ON other.oid=t.tgconstrrelid
  WHERE t.tgisinternal ORDER BY b.relname,p.proname,t.tgtype LIMIT 9) x),
 'sequence',(SELECT pg_catalog.json_build_object('type',s.seqtypid::bigint,'start',s.seqstart,
  'increment',s.seqincrement,'max',s.seqmax,'min',s.seqmin,'cache',s.seqcache,'cycle',s.seqcycle,
  'owned_by_revision',(SELECT count(*)=1 AND bool_and(dep.deptype='a' AND dep.refobjsubid=1
     AND dep.refobjid=(SELECT oid FROM objects WHERE relname='preparation_ingest_events'))
   FROM pg_catalog.pg_depend dep WHERE dep.classid='pg_catalog.pg_class'::regclass
    AND dep.objid=s.seqrelid AND dep.refclassid='pg_catalog.pg_class'::regclass))
  FROM bounded b JOIN pg_catalog.pg_sequence s ON s.seqrelid=b.oid
  WHERE b.relname='preparation_ingest_events_revision_seq'))
""")


# PG13 has ordinary NULL-distinct indexes only. Keep the JSON shape while
# recording truthful pg16=False evidence and checking a separate pinned digest.
# The PG13 baseline is from the exact candidate installed in an isolated test
# schema; six CHECK node serializations differ across majors. No runtime learning.
_EXPECTED_PG13_SHA256 = '14b483402a81437afbedf965f8fee9bd25abcd8449bd7f15ddc3875f9680eb9e'
_STRUCTURE_PG13 = text(_STRUCTURE.text.replace(
    "i.indnullsnotdistinct,", "false AS indnullsnotdistinct,"))


def _query_for_major(major):
    return _STRUCTURE_PG13 if major == 13 else _STRUCTURE if major == 16 else None


def _matches(observed, major):
    expected = _EXPECTED_PG13_SHA256 if major == 13 else _EXPECTED_SHA256 if major == 16 else None
    return expected is not None and _digest(observed) == expected


def _digest(observed):
    return hashlib.sha256(json.dumps(observed, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def inspect_ingest_structure_in_session(db, *, schema):
    result = {'scope': 'current_ingest_history_structure_only', 'state': 'unavailable',
              'structure_matches': False, 'structure_sha256': None, 'protection_verified': False,
              'source_change_history_verified': False, 'approved': False, 'eligible_for_mapping': False}
    if (type(schema) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', schema)
            or db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql'):
        return result
    try:
        with db.begin_nested():
            major = _server_major(db)
            query = _query_for_major(major)
            if query is None:
                return result
            result = {**result, 'scope': f'current_pg{major}_ingest_history_structure_only'}
            observed = db.execute(query, {'schema': schema}).scalar_one()
            digest = _digest(observed)
            if not _matches(observed, major):
                return result
            return {**result, 'state': 'structure_matches_untrusted', 'structure_matches': True,
                    'structure_sha256': digest}
    except (SQLAlchemyError, ValueError, TypeError, KeyError, AttributeError):
        return result
