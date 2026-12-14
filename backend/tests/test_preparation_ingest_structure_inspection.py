"""Known candidate reference and deliberately altered retained synthetic schemas."""
import os
import hashlib
from pathlib import Path
import unittest
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.domain.preparation import ingest_structure_inspection as structure
import test_preparation_ingest_history_owner as owners
import test_preparation_ingest_history_schema as fixtures


class StructureContractTests(unittest.TestCase):
    def test_reference_candidate_has_not_changed(self):
        candidate = Path(__file__).resolve().parents[1] / 'app/db/preparation_schemas/ingest_history_postgresql.sql'
        self.assertEqual(hashlib.sha256(candidate.read_bytes()).hexdigest(),
                         '0295668fd665a679dad28189c58adcfd25d685248b10dfd4b997c3d1f4f975e6')

    def test_invalid_input_does_not_connect(self):
        class Unconnected:
            new = dirty = deleted = ()
            def get_bind(self):
                raise AssertionError('must not connect')
        for value in (None, True, '', 'a.b', 'MixedCase', 'x;sql', 'x' * 64):
            self.assertFalse(structure.inspect_ingest_structure_in_session(Unconnected(), schema=value)['structure_matches'])


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class HistoryStructureTests(unittest.TestCase):
    def setUp(self):
        self.helper = owners.IngestNarrowOwnerTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.engine, self.app_engine, self.schema = self.helper.fixture.engine, self.helper.app_engine, self.helper.schema

    def observe(self):
        with Session(self.app_engine) as db:
            return structure.inspect_ingest_structure_in_session(db, schema=self.schema)

    def change(self, sql):
        with self.engine.begin() as c:
            c.exec_driver_sql(sql)

    def test_same_contract_across_independent_schemas_and_role_visibility(self):
        result = self.observe()
        self.assertTrue(result['structure_matches'])
        self.assertEqual(result['structure_sha256'], structure._EXPECTED_SHA256)
        with self.helper.fixture.sessions() as db:
            self.assertEqual(structure.inspect_ingest_structure_in_session(db, schema=self.schema), result)
        for key in ('protection_verified', 'source_change_history_verified', 'approved', 'eligible_for_mapping'):
            self.assertFalse(result[key])

    def test_sequence_increment_change_rejected(self):
        self.change(f'ALTER SEQUENCE "{self.schema}".preparation_ingest_events_revision_seq INCREMENT BY 2')
        self.assertFalse(self.observe()['structure_matches'])

    def test_extra_column_rejected(self):
        self.change(f'ALTER TABLE "{self.schema}".preparation_ingest_events ADD COLUMN unexpected integer')
        self.assertFalse(self.observe()['structure_matches'])

    def test_shadow_nextval_with_correct_sequence_dependency_rejected(self):
        self.change(f'CREATE FUNCTION "{self.schema}".nextval(regclass) RETURNS bigint '
                    'LANGUAGE sql AS $$ SELECT 0::bigint $$')
        self.change(f'ALTER TABLE "{self.schema}".preparation_ingest_events ALTER COLUMN revision '
                    f'SET DEFAULT "{self.schema}".nextval(\'{self.schema}.preparation_ingest_events_revision_seq\'::regclass)')
        self.assertFalse(self.observe()['structure_matches'])

    def test_wrong_timestamp_function_rejected(self):
        self.change(f'ALTER TABLE "{self.schema}".preparation_ingest_events ALTER COLUMN recorded_at SET DEFAULT now()')
        self.assertFalse(self.observe()['structure_matches'])

    def test_disabled_internal_fk_trigger_rejected(self):
        with self.engine.begin() as c:
            trigger = c.execute(text('SELECT t.tgname FROM pg_catalog.pg_trigger t '
                'JOIN pg_catalog.pg_class r ON r.oid=t.tgrelid JOIN pg_catalog.pg_namespace n ON n.oid=r.relnamespace '
                "WHERE n.nspname=:schema AND r.relname='preparation_ingest_events' AND t.tgisinternal ORDER BY t.tgname LIMIT 1"),
                {'schema': self.schema}).scalar_one()
            c.exec_driver_sql(f'ALTER TABLE "{self.schema}".preparation_ingest_events DISABLE TRIGGER "{trigger}"')
        self.assertFalse(self.observe()['structure_matches'])

    def test_weak_check_in_new_schema_rejected(self):
        self.install_variant('CHECK (ingest_id > 0)', 'CHECK (ingest_id >= 0)')

    def test_nullable_operation_in_new_schema_rejected(self):
        self.install_variant('operation TEXT NOT NULL CHECK', 'operation TEXT CHECK')

    def test_different_index_keys_in_new_schema_rejected(self):
        self.install_variant('preparation_ingest_events(ingest_id, token, epoch, operation, revision)',
                             'preparation_ingest_events(token, ingest_id, epoch, operation, revision)')

    def test_missing_schema_leaves_transaction_usable(self):
        with Session(self.app_engine) as db:
            self.assertFalse(structure.inspect_ingest_structure_in_session(db, schema='missing_structure_schema')['structure_matches'])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def install_variant(self, before, after):
        helper = fixtures.IngestHistorySchemaTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        sql = (helper.schema_dir / 'ingest_history_postgresql.sql').read_text()
        self.assertEqual(sql.count(before), 1)
        with helper.engine.begin() as c:
            with c.connection.driver_connection.cursor() as cursor:
                cursor.execute(sql.replace(before, after))
        with helper.fixture.sessions() as db:
            schema = db.execute(text('SELECT current_schema()')).scalar_one()
            self.assertFalse(structure.inspect_ingest_structure_in_session(db, schema=schema)['structure_matches'])
