"""Pure FRESH-history atomic installation plan; no execution or activation.

Operator/origin/callable preflight and a real postcommit application-login check
remain required. This plan never blesses history, rotates an epoch or backfills.
"""
import hashlib
from pathlib import Path
import re
from .ingest_history_owner_plan import build_ingest_history_owner_plan
from .ingest_history_acl_gate import build_fresh_history_acl_gate


_CANDIDATE_SHA256 = '0295668fd665a679dad28189c58adcfd25d685248b10dfd4b997c3d1f4f975e6'
_OBJECTS = ('document_ingests', 'preparation_ingest_history_epoch', 'preparation_ingest_events',
            'preparation_ingest_events_revision_seq', 'preparation_ingest_history_append',
            'preparation_ingest_history_reject')


def build_ingest_history_bootstrap_plan(*, schema, owner_role, app_role):
    for value in (schema, owner_role, app_role):
        if type(value) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', value):
            raise ValueError('history_bootstrap_identifier_invalid')
    if owner_role == app_role or app_role.startswith('pg_'):
        raise ValueError('history_bootstrap_roles_invalid')
    owner = build_ingest_history_owner_plan(schema=schema, owner_role=owner_role)
    source = Path(__file__).resolve().parents[2] / 'db/preparation_schemas/ingest_history_postgresql.sql'
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != _CANDIDATE_SHA256:
        raise ValueError('history_bootstrap_candidate_changed')
    # This is ONLY the pinned known template, not an arbitrary SQL rewriting API.
    # Qualify external object references; preserve dollar-quoted function bodies.
    parts = raw.decode('utf-8').replace('\r\n', '\n').split('$$')
    if len(parts) != 5:
        raise ValueError('history_bootstrap_template_invalid')
    pattern = r'\b(' + '|'.join(_OBJECTS) + r')\b'
    prefix = '"' + schema + '".'
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(pattern, lambda match: prefix + '"' + match.group(0) + '"', parts[i])
    installation = '$$'.join(parts)
    preflight = f'''DO $bootstrap$
DECLARE source_oid oid := '{prefix}"document_ingests"'::regclass; schema_oid oid;
BEGIN
 SELECT relnamespace INTO STRICT schema_oid FROM pg_catalog.pg_class WHERE oid=source_oid;
 IF NOT (pg_catalog.current_setting('server_version_num')::integer BETWEEN 130000 AND 139999
     OR pg_catalog.current_setting('server_version_num')::integer BETWEEN 160000 AND 169999)
  OR pg_catalog.current_setting('session_replication_role') <> 'origin'
  OR NOT EXISTS(SELECT 1 FROM pg_catalog.pg_class WHERE oid=source_oid AND relkind='r'
    AND relpersistence='p' AND NOT relrowsecurity AND NOT relforcerowsecurity AND NOT relhasrules)
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_inherits WHERE inhrelid=source_oid OR inhparent=source_oid)
  OR NOT EXISTS(SELECT 1 FROM pg_catalog.pg_attribute WHERE attrelid=source_oid AND attname='id'
    AND atttypid='pg_catalog.int4'::regtype AND attnotnull AND NOT attisdropped AND attgenerated='')
  OR NOT EXISTS(SELECT 1 FROM pg_catalog.pg_attribute WHERE attrelid=source_oid AND attname='token'
    AND atttypid='pg_catalog.varchar'::regtype AND atttypmod=36 AND attnotnull
    AND NOT attisdropped AND attgenerated='')
  OR NOT EXISTS(SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid=source_oid AND contype='p'
    AND convalidated AND NOT condeferrable
    AND conkey=ARRAY[(SELECT attnum FROM pg_catalog.pg_attribute WHERE attrelid=source_oid AND attname='id')])
  OR NOT EXISTS(SELECT 1 FROM pg_catalog.pg_constraint WHERE conrelid=source_oid AND contype='u'
    AND convalidated AND NOT condeferrable
    AND conkey=ARRAY[(SELECT attnum FROM pg_catalog.pg_attribute WHERE attrelid=source_oid AND attname='token')])
 THEN RAISE EXCEPTION 'history_bootstrap_source_contract_invalid'; END IF;
 IF EXISTS(SELECT 1 FROM pg_catalog.pg_class WHERE relnamespace=schema_oid AND relname LIKE 'preparation_ingest_%')
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_proc WHERE pronamespace=schema_oid AND proname LIKE 'preparation_ingest_%')
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_type WHERE typnamespace=schema_oid AND typname LIKE 'preparation_ingest_%')
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
    WHERE c.relnamespace=schema_oid AND t.tgname LIKE 'preparation_ingest_%')
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='{owner_role}')
 THEN RAISE EXCEPTION 'history_bootstrap_requires_fresh_objects'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname='{app_role}'
    AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
    AND NOT EXISTS(SELECT 1 FROM pg_catalog.pg_roles other WHERE other.oid<>r.oid
      AND pg_catalog.pg_has_role(r.oid,other.oid,'MEMBER')))
 THEN RAISE EXCEPTION 'history_bootstrap_app_role_invalid'; END IF;
END;
$bootstrap$'''
    return {'scope': 'fresh_ingest_history_atomic_bootstrap_sql_plan_only', 'executed': False,
            'requires_single_transaction': True, 'fresh_history_only': True,
            'requires_operator_preflight': True, 'requires_postcommit_real_app_check': True,
            'installer_default_acl_isolation_verified': False,
            'checks_fresh_object_acls_before_commit': True,
            'source_writes_blocked_until_commit': True, 'existing_sources_backfilled': False,
            'statements': [f'LOCK TABLE {prefix}"document_ingests" IN ACCESS EXCLUSIVE MODE',
                           'SET LOCAL search_path=pg_catalog,pg_temp', preflight, installation,
                           *owner['statements'],
                           f'GRANT SELECT ON {prefix}"preparation_ingest_history_epoch", '
                           f'{prefix}"preparation_ingest_events" TO "{app_role}"',
                           build_fresh_history_acl_gate(schema=schema, owner_role=owner_role, app_role=app_role)],
            'protection_verified': False, 'source_change_history_verified': False,
            'approved': False, 'ready_for_submission': False}
