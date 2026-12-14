"""Real private PG LOGIN identities; all fixtures/roles retained."""
import os
import unittest
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from app.domain.preparation.ingest_role_inspection import inspect_ingest_app_role_in_session as inspect
import test_preparation_ingest_history_owner as owners


class StrictRoleInputsTests(unittest.TestCase):
    def test_invalid_schema_rejected_before_connection(self):
        class Unconnected:
            new = dirty = deleted = ()
            def get_bind(self):
                raise AssertionError('connection forbidden')
        for value in (True, '', None, 'a.b', 'x;sql', 'MixedCase', 'x' * 64):
            self.assertFalse(inspect(Unconnected(), schema=value)['direct_capabilities_match'])


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class RoleCapabilitiesTests(unittest.TestCase):
    def setUp(self):
        self.helper = owners.IngestNarrowOwnerTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.schema = self.helper.schema
        self.app = self.helper.app
        self.engine = self.helper.fixture.engine
        self.app_engine = self.helper.app_engine

    def observe(self):
        with Session(self.app_engine) as db:
            result = inspect(db, schema=self.schema)
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
            return result

    def grant(self, sql):
        with self.engine.begin() as c:
            c.exec_driver_sql(sql)

    def test_real_login_matches_but_full_protection_remains_false(self):
        result = self.observe()
        self.assertTrue(result['direct_capabilities_match'])
        self.assertEqual(result, self.observe())
        for key in ('all_callable_paths_attested', 'authenticated_origin_attested', 'protection_verified', 'source_change_history_verified',
                    'approved', 'eligible_for_mapping'):
            self.assertFalse(result[key])
        with self.app_engine.begin() as c:
            self.assertEqual(tuple(c.execute(text('SELECT current_user,session_user')).one()), (self.app, self.app))
        for command in ("SET LOCAL session_replication_role='replica'",
                        'ALTER TABLE document_ingests DISABLE TRIGGER preparation_ingest_capture'):
            with self.assertRaises(DBAPIError) as denied:
                with self.app_engine.begin() as c:
                    c.exec_driver_sql(command)
            self.assertTrue('permission denied' in str(denied.exception) or 'must be owner' in str(denied.exception))

    def test_column_only_event_write_grant_is_rejected(self):
        self.grant(f'GRANT UPDATE(operation) ON "{self.schema}".preparation_ingest_events TO "{self.app}"')
        self.assertFalse(self.observe()['direct_capabilities_match'])

    def test_parameter_set_grant_is_rejected(self):
        self.grant(f'GRANT SET ON PARAMETER session_replication_role TO "{self.app}"')
        self.assertFalse(self.observe()['direct_capabilities_match'])

    def test_parameter_alter_system_grant_is_rejected(self):
        self.grant(f'GRANT ALTER SYSTEM ON PARAMETER session_replication_role TO "{self.app}"')
        self.assertFalse(self.observe()['direct_capabilities_match'])

    def test_column_reference_grant_is_rejected(self):
        self.grant(f'GRANT REFERENCES(id) ON "{self.schema}".document_ingests TO "{self.app}"')
        self.assertFalse(self.observe()['direct_capabilities_match'])

    def test_noinherit_membership_is_rejected(self):
        self.grant(f'GRANT "{self.helper.owner}" TO "{self.app}" WITH INHERIT FALSE')
        self.assertFalse(self.observe()['direct_capabilities_match'])

    def test_source_trigger_grant_is_rejected(self):
        self.grant(f'GRANT TRIGGER ON "{self.schema}".document_ingests TO "{self.app}"')
        self.assertFalse(self.observe()['direct_capabilities_match'])

    def test_public_event_write_is_rejected(self):
        self.grant(f'GRANT INSERT ON "{self.schema}".preparation_ingest_events TO PUBLIC')
        self.assertFalse(self.observe()['direct_capabilities_match'])

    def test_privileged_session_switched_to_app_is_rejected(self):
        with self.engine.connect() as c:
            transaction = c.begin()
            c.exec_driver_sql(f'SET LOCAL ROLE "{self.app}"')
            with Session(bind=c) as db:
                self.assertFalse(inspect(db, schema=self.schema)['direct_capabilities_match'])
            transaction.rollback()

    def test_missing_schema_is_unavailable_and_transaction_remains_usable(self):
        with Session(self.app_engine) as db:
            self.assertFalse(inspect(db, schema='missing_role_inspection')['direct_capabilities_match'])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
