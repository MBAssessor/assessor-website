"""Real private PG catalogs observed from a separate restricted application login."""
import os
import unittest
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.domain.preparation.ingest_definer_inspection import inspect_ingest_definer_in_session as inspect
import test_preparation_ingest_history_owner as owners


class StrictDefinerInputTests(unittest.TestCase):
    def test_invalid_schema_does_not_connect(self):
        class Unconnected:
            new = dirty = deleted = ()
            def get_bind(self):
                raise AssertionError('must not connect')
        for value in (None, True, '', 'a.b', 'x;sql', 'MixedCase', 'x' * 64):
            self.assertFalse(inspect(Unconnected(), schema=value)['definer_capabilities_match'])


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class DefinerCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.helper = owners.IngestNarrowOwnerTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.schema, self.owner = self.helper.schema, self.helper.owner
        self.engine, self.app_engine = self.helper.fixture.engine, self.helper.app_engine

    def observe(self):
        with Session(self.app_engine) as db:
            result = inspect(db, schema=self.schema)
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
            return result

    def change(self, sql):
        with self.engine.begin() as c:
            c.exec_driver_sql(sql)

    def test_actual_owner_matches_minimal_policy_but_not_history_attestation(self):
        result = self.observe()
        self.assertTrue(result['definer_capabilities_match'])
        self.assertEqual(result, self.observe())
        for key in ('all_callable_paths_attested', 'authenticated_origin_attested', 'protection_verified',
                    'source_change_history_verified', 'approved', 'eligible_for_mapping'):
            self.assertFalse(result[key])

    def test_owner_login_is_rejected(self):
        self.change(f'ALTER ROLE "{self.owner}" LOGIN')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_column_event_select_is_rejected(self):
        self.change(f'GRANT SELECT(operation) ON "{self.schema}".preparation_ingest_events TO "{self.owner}"')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_public_source_column_write_is_rejected(self):
        self.change(f'GRANT UPDATE(work_status) ON "{self.schema}".document_ingests TO PUBLIC')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_sequence_reset_permission_is_rejected(self):
        self.change(f'GRANT UPDATE ON SEQUENCE "{self.schema}".preparation_ingest_events_revision_seq TO "{self.owner}"')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_missing_required_insert_is_rejected(self):
        self.change(f'REVOKE INSERT ON "{self.schema}".preparation_ingest_events FROM "{self.owner}"')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_schema_create_is_rejected(self):
        self.change(f'GRANT CREATE ON SCHEMA "{self.schema}" TO "{self.owner}"')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_permitted_insert_grant_option_is_rejected(self):
        self.change(f'GRANT INSERT ON "{self.schema}".preparation_ingest_events TO "{self.owner}" WITH GRANT OPTION')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_permitted_column_select_grant_option_is_rejected(self):
        self.change(f'GRANT SELECT(epoch) ON "{self.schema}".preparation_ingest_history_epoch TO "{self.owner}" WITH GRANT OPTION')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_sequence_usage_grant_option_is_rejected(self):
        self.change(f'GRANT USAGE ON SEQUENCE "{self.schema}".preparation_ingest_events_revision_seq TO "{self.owner}" WITH GRANT OPTION')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_other_function_owner_is_rejected(self):
        # Owner is resolved from pg_proc, never trusted from a caller-supplied role.
        with self.engine.begin() as c:
            c.exec_driver_sql(f'GRANT CREATE ON SCHEMA "{self.schema}" TO "{self.helper.app}"')
            c.exec_driver_sql(f'ALTER FUNCTION "{self.schema}".preparation_ingest_history_append() OWNER TO "{self.helper.app}"')
            c.exec_driver_sql(f'REVOKE CREATE ON SCHEMA "{self.schema}" FROM "{self.helper.app}"')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_noinherit_membership_is_rejected(self):
        role = 'wa_extra_' + uuid4().hex
        with self.engine.begin() as c:
            c.exec_driver_sql(f'CREATE ROLE "{role}" NOLOGIN')
            c.exec_driver_sql(f'GRANT "{role}" TO "{self.owner}" WITH INHERIT FALSE')
        self.assertFalse(self.observe()['definer_capabilities_match'])

    def test_missing_schema_keeps_transaction_usable(self):
        with Session(self.app_engine) as db:
            self.assertFalse(inspect(db, schema='missing_definer_schema')['definer_capabilities_match'])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
