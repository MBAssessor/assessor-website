"""One composed catalog observation, real local restricted session, no deployment."""
import os
import unittest
from unittest.mock import patch
from sqlalchemy import event, text
from sqlalchemy.orm import Session
from app.domain.preparation import ingest_protection_snapshot as combined
from app.models.document_ingest import DocumentIngest
import test_preparation_ingest_history_owner as owners


class StrictSnapshotInputTests(unittest.TestCase):
    def test_invalid_schema_never_connects(self):
        class Unconnected:
            new = dirty = deleted = ()
            def get_bind(self):
                raise AssertionError('must not connect')
        for schema in (None, True, '', 'a.b', 'MixedCase', 'x' * 64, 'x;sql'):
            result = combined.inspect_ingest_protection_snapshot_in_session(Unconnected(), schema=schema)
            self.assertFalse(result['current_checks_match'])


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ProtectionSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.helper = owners.IngestNarrowOwnerTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.engine, self.app_engine = self.helper.fixture.engine, self.helper.app_engine
        self.schema, self.app = self.helper.schema, self.helper.app

    def observe(self):
        with Session(self.app_engine) as db:
            return combined.inspect_ingest_protection_snapshot_in_session(db, schema=self.schema)

    def change(self, sql):
        with self.engine.begin() as c:
            c.exec_driver_sql(sql)

    def test_all_checks_in_one_select_do_not_claim_source_continuity(self):
        statements = []
        def record(connection, cursor, statement, parameters, context, executemany):
            statements.append(statement)
        event.listen(self.app_engine, 'before_cursor_execute', record)
        self.addCleanup(event.remove, self.app_engine, 'before_cursor_execute', record)
        result = self.observe()
        selects = [sql for sql in statements if sql.lstrip().upper().startswith('SELECT')]
        self.assertEqual(len(selects), 1)
        self.assertTrue(result['current_checks_match'])
        self.assertEqual(result['checks'], dict(capture=True, application=True, definer=True, structure=True))
        for key in ('object_constraints_attested', 'ddl_continuity_attested', 'authenticated_origin_attested',
                    'all_callable_paths_attested', 'protection_verified', 'source_change_history_verified',
                    'approved', 'eligible_for_mapping'):
            self.assertFalse(result[key])
        self.assertTrue(all(sql.lstrip().upper().startswith(('SELECT', 'SAVEPOINT', 'RELEASE SAVEPOINT')) for sql in statements))
        # Identical catalog digest after actual source change proves this is NOT a source receipt.
        with self.app_engine.begin() as c:
            c.execute(text('UPDATE document_ingests SET work_status=:status WHERE id=:id'),
                      {'status': 'QUEUED', 'id': self.helper.identity})
        self.assertEqual(self.observe()['snapshot_sha256'], result['snapshot_sha256'])

    def test_disabled_capture_is_rejected_even_with_matching_roles(self):
        self.change(f'ALTER TABLE "{self.schema}".document_ingests DISABLE TRIGGER preparation_ingest_capture')
        result = self.observe()
        self.assertEqual(result['checks'], dict(capture=False, application=True, definer=True, structure=True))
        self.assertFalse(result['current_checks_match'])

    def test_public_event_insert_is_rejected_by_application_policy(self):
        self.change(f'GRANT INSERT ON "{self.schema}".preparation_ingest_events TO PUBLIC')
        result = self.observe()
        self.assertFalse(result['checks']['application'])
        self.assertFalse(result['current_checks_match'])

    def test_definer_sequence_update_is_rejected(self):
        self.change(f'GRANT UPDATE ON SEQUENCE "{self.schema}".preparation_ingest_events_revision_seq TO "{self.helper.owner}"')
        result = self.observe()
        self.assertEqual(result['checks'], dict(capture=True, application=True, definer=False, structure=True))
        self.assertFalse(result['current_checks_match'])

    def test_missing_schema_is_unavailable(self):
        with Session(self.app_engine) as db:
            result = combined.inspect_ingest_protection_snapshot_in_session(db, schema='missing_protection_schema')
            self.assertFalse(result['current_checks_match'])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_real_sql_error_rolls_back_only_inspection_savepoint(self):
        with Session(self.app_engine) as db:
            with patch.object(combined, '_QUERY', text('SELECT 1/0')):
                result = combined.inspect_ingest_protection_snapshot_in_session(db, schema=self.schema)
            self.assertFalse(result['current_checks_match'])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_mismatched_function_identity_is_rejected(self):
        sql = "SELECT pg_catalog.jsonb_set((" + combined._QUERY.text + ")::jsonb,'{definer,function_oid}','0'::jsonb)"
        with Session(self.app_engine) as db:
            with patch.object(combined, '_QUERY', text(sql)):
                result = combined.inspect_ingest_protection_snapshot_in_session(db, schema=self.schema)
            self.assertEqual(result['checks'], dict(capture=True, application=True, definer=True, structure=True))
            self.assertFalse(result['current_checks_match'])
            self.assertIsNone(result['snapshot_sha256'])

    def test_pending_caller_state_is_preserved_without_flush(self):
        with Session(self.app_engine) as db:
            pending = DocumentIngest()
            db.add(pending)
            result = combined.inspect_ingest_protection_snapshot_in_session(db, schema=self.schema)
            self.assertFalse(result['current_checks_match'])
            self.assertIn(pending, db.new)
