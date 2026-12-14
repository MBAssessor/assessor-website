"""Pure final SQL gate for fresh protected-object ACLs, not global isolation."""
import re


def build_fresh_history_acl_gate(*, schema, owner_role, app_role):
    for value in (schema, owner_role, app_role):
        if type(value) is not str or not re.fullmatch('[a-z_][a-z0-9_]{0,62}', value):
            raise ValueError('history_acl_gate_identifier_invalid')
    return f'''DO $acl_gate$
DECLARE schema_oid oid; installer_oid oid; app_oid oid; definer_oid oid;
BEGIN
 SELECT oid INTO STRICT schema_oid FROM pg_catalog.pg_namespace WHERE nspname='{schema}';
 SELECT oid INTO STRICT installer_oid FROM pg_catalog.pg_roles WHERE rolname=current_user;
 SELECT oid INTO STRICT app_oid FROM pg_catalog.pg_roles WHERE rolname='{app_role}';
 SELECT oid INTO STRICT definer_oid FROM pg_catalog.pg_roles WHERE rolname='{owner_role}';
 IF installer_oid=app_oid OR installer_oid=definer_oid OR app_oid=definer_oid
  OR current_user<>session_user
 THEN RAISE EXCEPTION 'history_bootstrap_acl_principals_invalid'; END IF;
 IF (SELECT count(*) FROM pg_catalog.pg_class WHERE relnamespace=schema_oid AND relname IN
     ('preparation_ingest_history_epoch','preparation_ingest_events','preparation_ingest_events_revision_seq'))<>3
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_class c WHERE c.relnamespace=schema_oid AND c.relname IN
     ('preparation_ingest_history_epoch','preparation_ingest_events','preparation_ingest_events_revision_seq')
    AND (c.relowner<>installer_oid OR c.relkind<>
      CASE WHEN c.relname='preparation_ingest_events_revision_seq' THEN 'S'::"char" ELSE 'r'::"char" END))
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_class c CROSS JOIN LATERAL
     pg_catalog.aclexplode(coalesce(c.relacl,pg_catalog.acldefault(
      CASE WHEN c.relkind='S' THEN 's'::"char" ELSE 'r'::"char" END,c.relowner))) acl
    WHERE c.relnamespace=schema_oid AND c.relname IN
     ('preparation_ingest_history_epoch','preparation_ingest_events','preparation_ingest_events_revision_seq')
     AND acl.grantee<>c.relowner AND NOT (
      NOT acl.is_grantable AND (
       (acl.grantee=app_oid AND acl.privilege_type='SELECT' AND c.relname IN
        ('preparation_ingest_history_epoch','preparation_ingest_events')) OR
       (acl.grantee=definer_oid AND (
        (c.relname='preparation_ingest_history_epoch' AND acl.privilege_type='SELECT') OR
        (c.relname='preparation_ingest_events' AND acl.privilege_type='INSERT') OR
        (c.relname='preparation_ingest_events_revision_seq' AND acl.privilege_type='USAGE'))))))
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
    WHERE c.relnamespace=schema_oid AND c.relname IN
     ('preparation_ingest_history_epoch','preparation_ingest_events') AND a.attnum>0
     AND pg_catalog.cardinality(a.attacl)>0)
 THEN RAISE EXCEPTION 'history_bootstrap_unexpected_relation_acl'; END IF;
 IF (SELECT count(*) FROM pg_catalog.pg_proc WHERE pronamespace=schema_oid AND proname IN
    ('preparation_ingest_history_append','preparation_ingest_history_reject'))<>2
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_proc p WHERE p.pronamespace=schema_oid AND p.proname IN
    ('preparation_ingest_history_append','preparation_ingest_history_reject') AND
    (p.pronargs<>0 OR p.prokind<>'f' OR p.prorettype<>'pg_catalog.trigger'::regtype
     OR p.proowner<>CASE WHEN p.proname='preparation_ingest_history_append' THEN definer_oid ELSE installer_oid END))
  OR EXISTS(SELECT 1 FROM pg_catalog.pg_proc p CROSS JOIN LATERAL
    pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f'::"char",p.proowner))) acl
    WHERE p.pronamespace=schema_oid AND p.proname IN
     ('preparation_ingest_history_append','preparation_ingest_history_reject') AND acl.grantee<>p.proowner)
 THEN RAISE EXCEPTION 'history_bootstrap_unexpected_function_acl'; END IF;
 IF NOT pg_catalog.has_table_privilege(app_oid,pg_catalog.format('%I.preparation_ingest_events','{schema}'),'SELECT')
  OR NOT pg_catalog.has_table_privilege(app_oid,pg_catalog.format('%I.preparation_ingest_history_epoch','{schema}'),'SELECT')
  OR NOT pg_catalog.has_table_privilege(definer_oid,pg_catalog.format('%I.preparation_ingest_events','{schema}'),'INSERT')
  OR NOT pg_catalog.has_table_privilege(definer_oid,pg_catalog.format('%I.preparation_ingest_history_epoch','{schema}'),'SELECT')
  OR NOT pg_catalog.has_sequence_privilege(definer_oid,pg_catalog.format('%I.preparation_ingest_events_revision_seq','{schema}'),'USAGE')
 THEN RAISE EXCEPTION 'history_bootstrap_required_acl_missing'; END IF;
END;
$acl_gate$'''
