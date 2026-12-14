"""Current catalog shape only; synthetic fixtures retained, no destructive SQL."""
import os
from pathlib import Path
import re
import hashlib
import json
import unittest
from sqlalchemy import text
from app.domain.preparation.ingest_capture_inspection import inspect_ingest_capture_in_session as inspect
from app.domain.preparation.ingest_capture_inspection import _FUNCTIONS
import test_preparation_ingest_history_schema as fixtures


class CaptureContractTests(unittest.TestCase):
    def test_pinned_function_bodies_match_candidate(self):
        sql = (Path(__file__).resolve().parents[1] / 'app/db/preparation_schemas/ingest_history_postgresql.sql').read_text()
        bodies = re.findall(r'CREATE FUNCTION (\w+)\(\).*?AS \$\$(.*?)\$\$;', sql, re.S)
        self.assertEqual(len(bodies), 2)
        for name, body in bodies:
            self.assertEqual(hashlib.sha256(body.encode()).hexdigest(), _FUNCTIONS[name][0])

    def test_invalid_inputs_do_not_touch_connection(self):
        class NoConnection:
            new = dirty = deleted = ()
            def get_bind(self):
                raise AssertionError('must not connect')
        for schema in (True, None, '', 'a.b', 'x;sql', 'MixedCase', 'x' * 64):
            self.assertFalse(inspect(NoConnection(), schema=schema)['configuration_matches'])


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class CaptureCatalogTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.IngestHistorySchemaTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.helper.install()
        self.fixture = self.helper.fixture
        with self.fixture.engine.connect() as c:
            self.schema = c.execute(text('SELECT current_schema()')).scalar_one()

    def observe(self):
        with self.fixture.sessions() as db:
            result = inspect(db, schema=self.schema)
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
            return result

    def mutate(self, sql):
        with self.fixture.engine.begin() as c:
            c.exec_driver_sql(sql)

    def test_exact_catalog_matches_but_never_attests_history_or_roles(self):
        result = self.observe()
        self.assertTrue(result['configuration_matches'])
        self.assertEqual(result, self.observe())
        for key in ('role_privileges_attested', 'protection_verified', 'source_change_history_verified',
                    'approved', 'eligible_for_mapping'):
            self.assertFalse(result[key])

    def test_each_disabled_or_replica_trigger_is_rejected(self):
        for table, trigger in [('document_ingests', 'preparation_ingest_capture'),
                ('document_ingests', 'preparation_ingest_truncate_guard'),
                ('preparation_ingest_events', 'preparation_ingest_events_guard'),
                ('preparation_ingest_history_epoch', 'preparation_ingest_epoch_guard')]:
            for command in ('DISABLE', 'ENABLE REPLICA'):
                with self.subTest(trigger=trigger, command=command):
                    with self.fixture.engine.connect() as c:
                        transaction = c.begin()
                        c.exec_driver_sql(f'ALTER TABLE {table} {command} TRIGGER {trigger}')
                        from sqlalchemy.orm import Session
                        with Session(bind=c) as db:
                            self.assertFalse(inspect(db, schema=self.schema)['configuration_matches'])
                        transaction.rollback()
        self.assertTrue(self.observe()['configuration_matches'])

    def test_modified_function_body_or_search_path_rejected(self):
        self.mutate('ALTER FUNCTION preparation_ingest_history_append() SET search_path=public')
        self.assertFalse(self.observe()['configuration_matches'])
        self.mutate('ALTER FUNCTION preparation_ingest_history_append() SET search_path=pg_catalog,pg_temp')
        self.assertTrue(self.observe()['configuration_matches'])
        self.mutate("CREATE OR REPLACE FUNCTION preparation_ingest_history_reject() RETURNS trigger "
                    "LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END; $$")
        self.assertFalse(self.observe()['configuration_matches'])

    def test_replication_mode_and_missing_schema_rejected_without_breaking_transaction(self):
        with self.fixture.sessions() as db:
            self.assertFalse(inspect(db, schema='missing_capture_schema')['configuration_matches'])
            db.execute(text("SET LOCAL session_replication_role='replica'"))
            self.assertFalse(inspect(db, schema=self.schema)['configuration_matches'])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_additional_trigger_or_overload_rejected(self):
        self.mutate('CREATE TRIGGER unexpected_capture AFTER UPDATE ON document_ingests '
                    'FOR EACH ROW EXECUTE FUNCTION preparation_ingest_history_append()')
        self.assertFalse(self.observe()['configuration_matches'])

    def test_function_overload_rejected(self):
        self.mutate('CREATE FUNCTION preparation_ingest_history_append(integer) RETURNS integer '
                    'LANGUAGE sql AS $$ SELECT $1 $$')
        self.assertFalse(self.observe()['configuration_matches'])

    def test_conditional_capture_rejected(self):
        self.install_variant('FOR EACH ROW EXECUTE FUNCTION preparation_ingest_history_append();',
                             'FOR EACH ROW WHEN (false) EXECUTE FUNCTION preparation_ingest_history_append();')
        self.assertFalse(self.observe()['configuration_matches'])

    def test_column_limited_capture_rejected(self):
        self.install_variant('AFTER INSERT OR UPDATE OR DELETE ON document_ingests',
                             'AFTER UPDATE OF work_status ON document_ingests')
        self.assertFalse(self.observe()['configuration_matches'])

    def test_oversized_catalog_values_are_not_returned_or_hashed(self):
        from app.domain.preparation.ingest_capture_inspection import _CATALOG
        large = 'x' * 20000
        self.mutate("ALTER FUNCTION preparation_ingest_history_append() SET synthetic.large='" + large + "'")
        self.mutate('CREATE TRIGGER unexpected_large AFTER UPDATE ON document_ingests '
                    "FOR EACH ROW EXECUTE FUNCTION preparation_ingest_history_append('" + large + "')")
        self.mutate('CREATE OR REPLACE FUNCTION preparation_ingest_history_reject() RETURNS trigger '
                    'LANGUAGE plpgsql AS $$ BEGIN /*' + large + '*/ RETURN NULL; END; $$')
        with self.fixture.sessions() as db:
            catalog = db.execute(_CATALOG, {'schema': self.schema}).scalar_one()
            self.assertLess(len(json.dumps(catalog)), 6000)
            rejected = next(f for f in catalog['functions'] if f['proname'].endswith('_reject'))
            self.assertIsNone(rejected['source_sha256'])
        self.assertFalse(self.observe()['configuration_matches'])

    def install_variant(self, before, after):
        helper = fixtures.IngestHistorySchemaTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        sql = (helper.schema_dir / 'ingest_history_postgresql.sql').read_text()
        self.assertEqual(sql.count(before), 1)
        with helper.engine.begin() as c:
            with c.connection.driver_connection.cursor() as cursor:
                cursor.execute(sql.replace(before, after))
        self.fixture = helper.fixture
        with helper.engine.connect() as c:
            self.schema = c.execute(text('SELECT current_schema()')).scalar_one()
