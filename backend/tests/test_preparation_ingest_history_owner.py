"""Pure plan plus isolated PG role/transaction checks; fixtures never dropped."""
import os
from uuid import uuid4
import unittest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from app.domain.preparation.ingest_history_owner_plan import build_ingest_history_owner_plan as plan
import test_preparation_ingest_history_schema as fixtures


class OwnerPlanTests(unittest.TestCase):
    def test_explicit_plan_is_pure_deterministic_and_narrow(self):
        result = plan(schema='synthetic', owner_role='synthetic_owner')
        self.assertEqual(result, plan(schema='synthetic', owner_role='synthetic_owner'))
        self.assertFalse(result['executed'])
        self.assertFalse(result['approved'])
        self.assertEqual(len(result['statements']), 8)
        self.assertIn('NOLOGIN NOSUPERUSER', result['statements'][0])
        self.assertIn('REVOKE CREATE', result['statements'][-1])
        self.assertFalse(any('GRANT ALL' in sql or 'GRANT UPDATE' in sql for sql in result['statements']))

    def test_identifiers_reject_escaping_and_reserved_roles(self):
        for value in (True, '', 'a;sql', 'a"b', 'a.b', 'MixedCase', 'x' * 64):
            with self.assertRaises(ValueError):
                plan(schema=value, owner_role='owner')
            with self.assertRaises(ValueError):
                plan(schema='synthetic', owner_role=value)
        with self.assertRaises(ValueError):
            plan(schema='synthetic', owner_role='pg_reserved')


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class IngestNarrowOwnerTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.IngestHistorySchemaTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.helper.install()
        self.fixture = self.helper.fixture
        self.identity = self.helper.add_new()
        self.owner = 'wa_history_owner_' + uuid4().hex
        self.app = 'wa_history_app_' + uuid4().hex
        quote = self.fixture.engine.dialect.identifier_preparer.quote
        with self.fixture.engine.begin() as connection:
            self.schema = connection.execute(text('SELECT current_schema()')).scalar_one()
            for statement in plan(schema=self.schema, owner_role=self.owner)['statements']:
                connection.exec_driver_sql(statement)
            connection.exec_driver_sql(f'CREATE ROLE {quote(self.app)} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS')
            connection.exec_driver_sql(f'GRANT USAGE ON SCHEMA {quote(self.schema)} TO {quote(self.app)}')
            connection.exec_driver_sql(f'GRANT SELECT,UPDATE ON {quote(self.schema)}.document_ingests TO {quote(self.app)}')
        url = make_url(os.environ['DOCUMENT_PIPELINE_TEST_PG_DSN'])
        if (not str(url.query.get('host', '')).startswith('/tmp/wa-doc-pipeline-')
                or str(url.query.get('port')) != '55495' or url.database != 'postgres'):
            raise AssertionError('private local PG only')
        self.app_engine = create_engine(url.set(username=self.app),
            connect_args={'options': f'-csearch_path={self.schema} -clock_timeout=3000 -cstatement_timeout=15000'})
        self.addCleanup(self.app_engine.dispose)

    def test_function_owner_has_only_required_capabilities(self):
        with self.fixture.engine.connect() as connection:
            flags = connection.execute(text('SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolinherit,rolreplication,rolbypassrls '
                                            'FROM pg_catalog.pg_roles WHERE rolname=:role'), {'role': self.owner}).one()
            self.assertEqual(tuple(flags), (False,) * 7)
            function = connection.execute(text('SELECT r.rolname,p.prosecdef,p.proconfig FROM pg_catalog.pg_proc p '
                'JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace JOIN pg_catalog.pg_roles r ON r.oid=p.proowner '
                "WHERE n.nspname=:schema AND p.proname='preparation_ingest_history_append'"), {'schema': self.schema}).one()
            self.assertEqual(function[0], self.owner)
            self.assertTrue(function[1])
            self.assertEqual(function[2], ['search_path=pg_catalog, pg_temp'])
            for privilege, expected in [('INSERT', True), ('SELECT', False), ('UPDATE', False), ('DELETE', False), ('TRUNCATE', False)]:
                actual = connection.execute(text('SELECT pg_catalog.has_table_privilege(:role,:table,:privilege)'),
                    {'role': self.owner, 'table': self.schema + '.preparation_ingest_events', 'privilege': privilege}).scalar_one()
                self.assertIs(actual, expected)
            for privilege, expected in [('SELECT', True), ('INSERT', False), ('UPDATE', False), ('DELETE', False), ('TRUNCATE', False)]:
                actual = connection.execute(text('SELECT pg_catalog.has_table_privilege(:role,:table,:privilege)'),
                    {'role': self.owner, 'table': self.schema + '.preparation_ingest_history_epoch', 'privilege': privilege}).scalar_one()
                self.assertIs(actual, expected)
            self.assertFalse(connection.execute(text("SELECT pg_catalog.has_schema_privilege(:role,:schema,'CREATE')"),
                {'role': self.owner, 'schema': self.schema}).scalar_one())
            self.assertFalse(connection.execute(text("SELECT pg_catalog.has_table_privilege(:role,:table,'UPDATE')"),
                {'role': self.owner, 'table': self.schema + '.document_ingests'}).scalar_one())
            self.assertFalse(connection.execute(text("SELECT pg_catalog.has_sequence_privilege(:role,:sequence,'UPDATE')"),
                {'role': self.owner, 'sequence': self.schema + '.preparation_ingest_events_revision_seq'}).scalar_one())
            self.assertFalse(connection.execute(text("SELECT pg_catalog.pg_has_role(:app,:owner,'MEMBER')"),
                {'app': self.app, 'owner': self.owner}).scalar_one())
            self.assertFalse(connection.execute(text("SELECT pg_catalog.has_function_privilege(:app,:function,'EXECUTE')"),
                {'app': self.app, 'function': self.schema + '.preparation_ingest_history_append()'}).scalar_one())

    def test_real_app_session_append_works_without_event_or_owner_access(self):
        before = self.helper.events(self.identity)
        with self.app_engine.begin() as connection:
            self.assertEqual(tuple(connection.execute(text('SELECT current_user,session_user')).one()), (self.app, self.app))
            connection.execute(text('UPDATE document_ingests SET work_status=:status WHERE id=:id'),
                               {'status': 'QUEUED', 'id': self.identity})
        self.assertGreater(self.helper.events(self.identity)[-1].revision, before[-1].revision)
        with self.assertRaises(DBAPIError):
            with self.app_engine.begin() as connection:
                connection.exec_driver_sql('SET LOCAL ROLE "' + self.owner + '"')

    def test_missing_definer_permission_aborts_source_update(self):
        before = self.helper.events(self.identity)
        quote = self.fixture.engine.dialect.identifier_preparer.quote
        with self.fixture.engine.begin() as connection:
            connection.exec_driver_sql(f'REVOKE INSERT ON {quote(self.schema)}.preparation_ingest_events FROM {quote(self.owner)}')
        with self.assertRaises(DBAPIError) as denied:
            with self.app_engine.begin() as connection:
                connection.execute(text('UPDATE document_ingests SET work_status=:status WHERE id=:id'),
                                   {'status': 'QUEUED', 'id': self.identity})
        self.assertIn('permission denied for table preparation_ingest_events', str(denied.exception))
        self.assertEqual(self.helper.status(self.identity), 'COMPLETE')
        self.assertEqual(self.helper.events(self.identity), before)

    def test_failed_atomic_owner_plan_leaves_no_partial_role_or_owner_change(self):
        failed_role = 'wa_history_failed_' + uuid4().hex
        with self.assertRaises(DBAPIError):
            with self.fixture.engine.begin() as connection:
                for statement in plan(schema=self.schema, owner_role=failed_role)['statements'][:7]:
                    connection.exec_driver_sql(statement)
                connection.execute(text('SELECT 1/0'))
        with self.fixture.engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT COUNT(*) FROM pg_catalog.pg_roles WHERE rolname=:role'),
                {'role': failed_role}).scalar_one(), 0)
            actual = connection.execute(text('SELECT r.rolname FROM pg_catalog.pg_proc p '
                'JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace JOIN pg_catalog.pg_roles r ON r.oid=p.proowner '
                "WHERE n.nspname=:schema AND p.proname='preparation_ingest_history_append'"), {'schema': self.schema}).scalar_one()
            self.assertEqual(actual, self.owner)
