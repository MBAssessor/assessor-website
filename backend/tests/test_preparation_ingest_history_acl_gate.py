"""Unexpected fresh-object ACLs abort bootstrap without changing prior policy."""
import os
import unittest
from uuid import uuid4
from sqlalchemy import text
from app.domain.preparation.ingest_history_acl_gate import build_fresh_history_acl_gate as gate
import test_preparation_ingest_history_bootstrap as fixtures


class AclGateInputsTests(unittest.TestCase):
    def test_identifiers_are_strict_before_sql_generation(self):
        for value in (True, None, '', 'x;sql', 'a.b', 'x' * 64):
            for key in ('schema', 'owner_role', 'app_role'):
                args = dict(schema='synthetic', owner_role='owner', app_role='app')
                args[key] = value
                with self.assertRaises(ValueError):
                    gate(**args)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class FreshObjectAclTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.FreshBootstrapTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.engine, self.schema = self.helper.engine, self.helper.schema
        self.guest = 'wa_acl_guest_' + uuid4().hex
        with self.engine.begin() as c:
            c.exec_driver_sql(f'CREATE ROLE "{self.guest}" NOLOGIN')

    def assert_rollback(self, expected, statements=None):
        with self.assertRaises(self.engine.dialect.dbapi.Error) as rejected:
            self.helper.execute(statements)
        self.assertIn(expected, str(rejected.exception))
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT count(*) FROM pg_catalog.pg_class r '
                'JOIN pg_catalog.pg_namespace n ON n.oid=r.relnamespace WHERE n.nspname=:schema '
                "AND r.relname IN ('preparation_ingest_events','preparation_ingest_history_epoch','preparation_ingest_events_revision_seq')"),
                {'schema': self.schema}).scalar_one(), 0)
            self.assertEqual(c.execute(text('SELECT count(*) FROM pg_catalog.pg_roles WHERE rolname=:owner'),
                {'owner': self.helper.owner}).scalar_one(), 0)
            self.assertGreater(c.execute(text('SELECT count(*) FROM document_ingests')).scalar_one(), 0)

    def polluted_defaults(self, object_class, privilege, expected):
        with self.engine.begin() as c:
            c.exec_driver_sql(f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{self.schema}" '
                              f'GRANT {privilege} ON {object_class} TO "{self.guest}"')
            before = c.execute(text('SELECT d.defaclacl::text FROM pg_catalog.pg_default_acl d '
                'JOIN pg_catalog.pg_namespace n ON n.oid=d.defaclnamespace WHERE n.nspname=:schema'),
                {'schema': self.schema}).scalars().all()
        self.assert_rollback(expected)
        with self.engine.connect() as c:
            after = c.execute(text('SELECT d.defaclacl::text FROM pg_catalog.pg_default_acl d '
                'JOIN pg_catalog.pg_namespace n ON n.oid=d.defaclnamespace WHERE n.nspname=:schema'),
                {'schema': self.schema}).scalars().all()
            self.assertEqual(after, before)

    def test_named_default_table_write_is_rejected_and_policy_preserved(self):
        self.polluted_defaults('TABLES', 'INSERT', 'history_bootstrap_unexpected_relation_acl')

    def test_named_default_sequence_usage_is_rejected(self):
        self.polluted_defaults('SEQUENCES', 'USAGE', 'history_bootstrap_unexpected_relation_acl')

    def test_named_default_function_execute_is_rejected(self):
        self.polluted_defaults('FUNCTIONS', 'EXECUTE', 'history_bootstrap_unexpected_function_acl')

    def test_allowed_app_grantee_with_forbidden_default_write_is_rejected(self):
        with self.engine.begin() as c:
            c.exec_driver_sql(f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{self.schema}" '
                              f'GRANT INSERT ON TABLES TO "{self.helper.app}"')
        self.assert_rollback('history_bootstrap_unexpected_relation_acl')

    def test_missing_required_read_is_rejected(self):
        extra = f'REVOKE SELECT ON "{self.schema}".preparation_ingest_history_epoch FROM "{self.helper.app}"'
        self.assert_rollback('history_bootstrap_required_acl_missing', self.helper.sql[:-1] + [extra, self.helper.sql[-1]])

    def test_explicit_column_acl_is_rejected(self):
        extra = f'GRANT SELECT(operation) ON "{self.schema}".preparation_ingest_events TO "{self.guest}"'
        self.assert_rollback('history_bootstrap_unexpected_relation_acl', self.helper.sql[:-1] + [extra, self.helper.sql[-1]])

    def test_grant_option_on_permitted_definer_insert_is_rejected(self):
        extra = f'GRANT INSERT ON "{self.schema}".preparation_ingest_events TO "{self.helper.owner}" WITH GRANT OPTION'
        self.assert_rollback('history_bootstrap_unexpected_relation_acl', self.helper.sql[:-1] + [extra, self.helper.sql[-1]])
