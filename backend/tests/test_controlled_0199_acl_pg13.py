"""Opt-in fresh private PG13 cluster only: never a production DB/schema.

The fixture launcher must initialise its own postgres-only cluster, mark its
private directory, and export the explicit socket/port. Tests recreate assessor
ONLY within that guarded, disposable cluster to exercise actual target ACLs.
"""
import os
from pathlib import Path
import tempfile
import unittest
import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from app.db.migrations import controlled_0199 as m


@unittest.skipUnless(os.environ.get('PREP0199_ACL_PRIVATE_SOCKET'), 'explicit disposable PG13 cluster required')
class Controlled0199AclTests(unittest.TestCase):
    def setUp(self):
        socket = Path(os.environ['PREP0199_ACL_PRIVATE_SOCKET']).resolve()
        self.assertEqual(socket.parent.parent, Path('/home/assessor-test'))
        self.assertTrue(socket.parent.name.startswith('controlled0199-acl-'))
        self.assertEqual((socket.parent / '.private-test-cluster').read_text(), '0199-acl-fixture-only')
        port = os.environ['PREP0199_ACL_PRIVATE_PORT']
        def engine(database):
            return create_engine(URL.create('postgresql+psycopg2', username='postgres', database=database,
                query={'host': str(socket), 'port': port}))
        control = engine('postgres')
        with control.connect().execution_options(isolation_level='AUTOCOMMIT') as c:
            self.assertEqual(c.exec_driver_sql("SELECT current_setting('server_version_num')::int").scalar(), 130023)
            c.exec_driver_sql('DROP DATABASE IF EXISTS assessor')
            for role in ('assessor_preparation_history_definer', 'acl_extra', 'assessor'):
                c.exec_driver_sql('DROP ROLE IF EXISTS ' + role)
            c.exec_driver_sql('CREATE ROLE assessor LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS')
            c.exec_driver_sql('CREATE DATABASE assessor OWNER postgres')
        control.dispose()
        self.e = engine('assessor'); self.addCleanup(self.e.dispose)
        with self.e.begin() as c:
            c.exec_driver_sql('GRANT CONNECT,TEMPORARY ON DATABASE assessor TO PUBLIC')
            c.exec_driver_sql('GRANT CONNECT,CREATE,TEMPORARY ON DATABASE assessor TO assessor')
            c.exec_driver_sql('ALTER SCHEMA public OWNER TO postgres')
            for table in m.SOURCES:
                c.exec_driver_sql(f'CREATE TABLE {table}(id SERIAL PRIMARY KEY,token VARCHAR(32) NOT NULL UNIQUE,description TEXT)')
                c.exec_driver_sql(f'ALTER TABLE {table} OWNER TO assessor')
                c.exec_driver_sql(f"INSERT INTO {table}(token,description) VALUES(repeat('a',32),'historic original')")
            c.exec_driver_sql('CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,checksum TEXT NOT NULL,applied_at TIMESTAMP NOT NULL)')
            c.exec_driver_sql("INSERT INTO schema_migrations VALUES('0198',repeat('a',64),'2026-10-24 12:00:00')")
            c.exec_driver_sql('ALTER TABLE schema_migrations OWNER TO assessor')
            c.exec_driver_sql('CREATE TABLE list_profiles(id INT PRIMARY KEY,payload TEXT)')
            c.exec_driver_sql("INSERT INTO list_profiles VALUES(1,'existing profile')")
            c.exec_driver_sql('CREATE TABLE em_journal_message_reading(id INT PRIMARY KEY,read BOOLEAN)')
            c.exec_driver_sql('INSERT INTO em_journal_message_reading VALUES(1,true)')
            system, oid, schema = c.execute(text("SELECT system_identifier::text,(SELECT oid FROM pg_database WHERE datname=current_database()),'public'::regnamespace::oid FROM pg_control_system()")).one()
            self.bound = m.BoundTarget(system, oid, schema, m.ledger_digest(c))
        self.journal = tempfile.TemporaryDirectory(prefix='0199-acl-intents-')
        os.chmod(self.journal.name, 0o700); self.addCleanup(self.journal.cleanup)

    def sql(self, statement):
        with self.e.begin() as c:
            return c.exec_driver_sql(statement).all() if statement.lstrip().upper().startswith('SELECT') else c.exec_driver_sql(statement)

    def state(self):
        return m.execute(self.e, self.bound)['snapshot']

    def execute(self, **kwargs):
        return m.execute(self.e, self.bound, self.journal.name, str(uuid.uuid4()), dry_run=False, **kwargs)

    def acl(self):
        return self.sql("SELECT grantee,grantor,privilege_type,is_grantable FROM pg_database d CROSS JOIN LATERAL aclexplode(d.datacl) a WHERE datname=current_database() ORDER BY 1,2,3")

    def assert_preflight_blocked(self, error):
        before = self.acl()
        with self.assertRaisesRegex(Exception, error):
            self.state()
        self.assertEqual(self.acl(), before)
        self.assertFalse(self.sql("SELECT to_regclass('public.preparation_ingest_history_epoch') IS NOT NULL")[0][0])
        self.assertFalse(list(Path(self.journal.name).glob('*.intent.json')))

    def test_readonly_preflight_exact_observed_acl(self):
        before = self.acl()
        result = m.execute(self.e, self.bound)
        self.assertFalse(result['execution_authorized'])
        self.assertEqual(result['snapshot']['state'], 'FRESH')
        self.assertEqual(len(before), 8)
        self.assertEqual(self.acl(), before)

    def test_apply_and_rollback_retain_both_create_protections(self):
        before = self.state()['preserved']; original_acl = self.acl()
        self.assertEqual(self.execute()['state'], 'COMMITTED')
        self.assertEqual(self.state()['preserved'], before)
        restricted = self.acl()
        removed = [row for row in original_acl if row not in restricted]
        self.assertEqual(len(removed), 1); self.assertEqual(removed[0][2], 'CREATE')
        self.assertTrue(self.sql("SELECT NOT has_database_privilege('assessor',current_database(),'CREATE') AND has_database_privilege('assessor',current_database(),'CONNECT') AND has_database_privilege('assessor',current_database(),'TEMP') AND NOT has_schema_privilege('assessor','public','CREATE')")[0][0])
        with self.e.begin() as c:
            c.exec_driver_sql("INSERT INTO public.document_ingests(token,description) VALUES(repeat('b',32),'captured')")
        captured = self.sql('SELECT count(*) FROM public.preparation_ingest_events')[0][0]
        self.assertEqual(captured, 1)
        self.assertEqual(self.execute(action='rollback')['state'], 'COMMITTED')
        self.assertEqual(self.state()['state'], 'ROLLED_BACK')
        self.assertEqual(self.acl(), restricted)
        self.assertEqual(self.sql('SELECT count(*) FROM public.preparation_ingest_events')[0][0], captured)
        self.assertEqual(self.sql("SELECT count(*) FROM pg_trigger WHERE tgrelid='public.document_ingests'::regclass AND tgname='preparation_ingest_capture'")[0][0], 0)
        for ddl in ('CREATE TABLE public.forbidden(id INT)', 'CREATE SCHEMA forbidden'):
            with self.assertRaises(Exception):
                with self.e.begin() as c:
                    c.exec_driver_sql('SET LOCAL ROLE assessor'); c.exec_driver_sql(ddl)
        self.assertTrue(self.sql("SELECT (SELECT datdba FROM pg_database WHERE datname=current_database())=(SELECT oid FROM pg_roles WHERE rolname='postgres') AND (SELECT nspowner FROM pg_namespace WHERE nspname='public')=(SELECT oid FROM pg_roles WHERE rolname='postgres')")[0][0])
        with self.assertRaisesRegex(Exception, 'ingest_history_immutable'):
            self.sql("UPDATE public.preparation_ingest_events SET operation='DELETE'")
        self.assertEqual(self.execute(action='rollback')['state'], 'ALREADY_ROLLED_BACK')

    def test_failure_after_ddl_is_atomic_including_database_acl(self):
        before = self.state(); acl = self.acl()
        def fault(c):
            self.assertFalse(c.exec_driver_sql("SELECT has_database_privilege('assessor',current_database(),'CREATE')").scalar())
            raise RuntimeError('injected after DDL')
        with self.assertRaisesRegex(RuntimeError, 'injected after DDL'):
            self.execute(_after_ddl=fault)
        self.assertEqual(self.state(), before); self.assertEqual(self.acl(), acl)
        self.assertFalse(list(Path(self.journal.name).glob('*.intent.json')))

    def test_public_database_create_is_unsupported(self):
        self.sql('GRANT CREATE ON DATABASE assessor TO PUBLIC')
        self.assert_preflight_blocked('database_acl_prestate_conflict')

    def test_database_grant_option_is_unsupported(self):
        self.sql('GRANT CREATE ON DATABASE assessor TO assessor WITH GRANT OPTION')
        self.assert_preflight_blocked('database_acl_prestate_conflict')

    def test_missing_database_temp_is_unsupported(self):
        self.sql('REVOKE TEMPORARY ON DATABASE assessor FROM assessor')
        self.assert_preflight_blocked('database_acl_prestate_conflict')

    def test_unexpected_database_grantee_is_unsupported(self):
        self.sql('CREATE ROLE acl_extra NOLOGIN'); self.sql('GRANT CONNECT ON DATABASE assessor TO acl_extra')
        self.assert_preflight_blocked('database_acl_prestate_conflict')

    def test_unexpected_database_grantor_is_unsupported(self):
        # Synthetic private catalog shape unavailable via normal owner GRANT.
        self.sql('CREATE ROLE acl_extra NOLOGIN')
        self.sql("UPDATE pg_catalog.pg_database SET datacl=ARRAY['=Tc/postgres','postgres=CTc/postgres','assessor=CTc/acl_extra']::aclitem[] WHERE datname='assessor'")
        self.assert_preflight_blocked('database_acl_prestate_conflict')

    def test_unexpected_schema_create_grantee_is_unsupported(self):
        self.sql('GRANT CREATE ON SCHEMA public TO assessor')
        self.assert_preflight_blocked('schema_acl_prestate_conflict')

    def test_unexpected_database_owner_is_unsupported(self):
        self.sql('ALTER DATABASE assessor OWNER TO assessor')
        self.assert_preflight_blocked('target_acl_conflict')

    def test_role_membership_is_unsupported(self):
        self.sql('CREATE ROLE acl_extra NOLOGIN'); self.sql('GRANT acl_extra TO assessor')
        self.assert_preflight_blocked('target_acl_conflict')

    def test_privileged_runtime_role_is_unsupported(self):
        self.sql('ALTER ROLE assessor CREATEDB')
        self.assert_preflight_blocked('target_acl_conflict')

    def test_explicit_source_acl_is_unsupported(self):
        self.sql('GRANT SELECT ON public.document_ingests TO PUBLIC')
        self.assert_preflight_blocked('source_contract_conflict')

    def test_sql_itself_rejects_unsupported_database_acl_atomically(self):
        self.sql('GRANT CREATE ON DATABASE assessor TO PUBLIC')
        before = self.acl()
        with self.assertRaisesRegex(Exception, 'database_acl_prestate_conflict'):
            with self.e.begin() as c:
                m.identity(c, self.bound)
                with c.connection.driver_connection.cursor() as cursor:
                    cursor.execute(m.body('apply'))
        self.assertEqual(self.acl(), before)
        self.assertFalse(self.sql("SELECT to_regclass('public.preparation_ingest_history_epoch') IS NOT NULL")[0][0])

    def test_readonly_target_mismatch_rejected(self):
        from dataclasses import replace
        with self.assertRaisesRegex(m.GuardBlocked, 'BOUND_TARGET_MISMATCH'):
            m.execute(self.e, replace(self.bound, database_oid=self.bound.database_oid + 1))


if __name__ == '__main__':
    unittest.main()
