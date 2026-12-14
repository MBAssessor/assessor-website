"""Version dispatch regressions; native catalogs require a private PG test DSN."""
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
import os
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from app.domain.preparation import ingest_role_inspection as app_role
from app.domain.preparation import ingest_definer_inspection as definer
from app.domain.preparation import ingest_protection_snapshot as snapshot
from app.domain.preparation import ingest_structure_inspection as structure
from app.domain.preparation import ingest_history_bootstrap_plan as bootstrap


class SessionDouble:
    new = dirty = deleted = ()

    def __init__(self, version, observed=None):
        self.version = version
        self.observed = observed
        self.statements = []

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name='postgresql'))

    def connection(self):
        return SimpleNamespace(dialect=SimpleNamespace(server_version_info=self.version))

    def begin_nested(self):
        return nullcontext()

    def execute(self, statement, parameters):
        self.statements.append(statement.text)
        return SimpleNamespace(scalar_one=lambda: self.observed,
                               scalar_one_or_none=lambda: self.observed)


class Pg13CatalogCompatibilityTests(unittest.TestCase):
    def test_pg13_composed_query_has_no_unsupported_function(self):
        for module in (app_role, definer, snapshot):
            sql = module._query_for_major(13).text
            self.assertNotIn('has_parameter_privilege', sql)
            self.assertIn('NOT r.rolsuper', sql)
            self.assertIn('no_memberships', sql)
        self.assertIn('BETWEEN 130000 AND 139999', definer._query_for_major(13).text)
        self.assertIn('BETWEEN 130000 AND 139999', snapshot._query_for_major(13).text)

    def test_pg13_structure_avoids_pg15_index_column_and_keeps_truthful_version(self):
        for query in (structure._query_for_major(13), snapshot._query_for_major(13)):
            self.assertNotIn('i.indnullsnotdistinct', query.text)
            self.assertIn('false AS indnullsnotdistinct', query.text)
            self.assertIn("'pg16',pg_catalog.current_setting('server_version_num')::integer BETWEEN 160000 AND 169999", query.text)
        self.assertIs(structure._query_for_major(16), structure._STRUCTURE)
        self.assertIn('i.indnullsnotdistinct', structure._STRUCTURE.text)
        self.assertNotEqual(structure._EXPECTED_PG13_SHA256, structure._EXPECTED_SHA256)

    def test_fresh_bootstrap_enables_only_pg13_and_pg16(self):
        plan = bootstrap.build_ingest_history_bootstrap_plan(schema='test_preparation_compat',
            owner_role='preparation_compat_owner', app_role='preparation_compat_app')
        preflight = plan['statements'][2]
        self.assertIn('BETWEEN 130000 AND 139999', preflight)
        self.assertIn('BETWEEN 160000 AND 169999', preflight)
        self.assertIn('IF NOT (', preflight)
        self.assertIn('history_bootstrap_source_contract_invalid', preflight)
        self.assertIn('history_bootstrap_requires_fresh_objects', preflight)
        self.assertFalse(plan['existing_sources_backfilled'])
        self.assertFalse(plan['protection_verified'])

    def test_pg16_keeps_parameter_acl_and_supported_version_checks(self):
        self.assertIs(app_role._query_for_major(16), app_role._CAPABILITIES)
        self.assertIs(definer._query_for_major(16), definer._OWNER)
        self.assertIs(snapshot._query_for_major(16), snapshot._QUERY)
        for module in (app_role, definer, snapshot):
            self.assertIn('has_parameter_privilege', module._query_for_major(16).text)
        self.assertIn('BETWEEN 160000 AND 169999', definer._OWNER.text)

    def test_all_public_observers_dispatch_before_catalog_parse(self):
        observers = (app_role.inspect_ingest_app_role_in_session,
                     definer.inspect_ingest_definer_in_session,
                     snapshot.inspect_ingest_protection_snapshot_in_session,
                     structure.inspect_ingest_structure_in_session)
        for major in (13, 16):
            for observer in observers:
                db = SessionDouble((major, 23))
                result = observer(db, schema='test_preparation_pg13')
                self.assertEqual(len(db.statements), 1)
                self.assertEqual('has_parameter_privilege' in db.statements[0],
                    major == 16 and observer is not structure.inspect_ingest_structure_in_session)
                self.assertFalse(result.get('current_checks_match', result.get(
                    'direct_capabilities_match', result.get('definer_capabilities_match'))))

    def test_unknown_and_unsupported_versions_never_query_or_pass(self):
        observers = (app_role.inspect_ingest_app_role_in_session,
                     definer.inspect_ingest_definer_in_session,
                     snapshot.inspect_ingest_protection_snapshot_in_session,
                     structure.inspect_ingest_structure_in_session)
        for version in (None, (), (True,), ('13',), (12, 23), (14, 20), (15, 10), (17, 1), (18, 0)):
            for observer in observers:
                db = SessionDouble(version)
                result = observer(db, schema='test_preparation_pg13')
                self.assertEqual(db.statements, [])
                self.assertFalse(result['approved'])
                self.assertFalse(result['protection_verified'])

    def test_connection_failure_keeps_fail_closed_contract(self):
        for observer in (app_role.inspect_ingest_app_role_in_session,
                         definer.inspect_ingest_definer_in_session,
                         snapshot.inspect_ingest_protection_snapshot_in_session):
            db = SessionDouble((13, 23))
            with patch.object(db, 'connection', side_effect=SQLAlchemyError('connection unavailable')):
                result = observer(db, schema='test_preparation_pg13')
            self.assertEqual(db.statements, [])
            self.assertFalse(result['approved'])
            self.assertFalse(result['protection_verified'])

    def test_pg13_keeps_all_existing_non_parameter_capability_sql(self):
        for original, selected in ((app_role._CAPABILITIES, app_role._CAPABILITIES_PG13),
                                   (definer._OWNER, definer._OWNER_PG13)):
            restored = selected.text.replace("NOT r.rolsuper", "NOT pg_catalog.has_parameter_privilege(r.oid,'session_replication_role','SET,ALTER SYSTEM')")
            if original is definer._OWNER:
                restored = restored.replace('BETWEEN 130000 AND 139999', 'BETWEEN 160000 AND 169999')
            self.assertEqual(restored, original.text)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private native PostgreSQL only')
class NativePg13QueryParsingTests(unittest.TestCase):
    def test_all_three_statements_parse_on_actual_pg13_without_objects(self):
        url = make_url(os.environ['DOCUMENT_PIPELINE_TEST_PG_DSN'])
        if (not str(url.query.get('host', '')).startswith('/tmp/wa-doc-pipeline-')
                or str(url.query.get('port')) != '55495' or url.database != 'postgres'):
            self.fail('requires isolated local document-pipeline test cluster')
        engine = create_engine(url)
        self.addCleanup(engine.dispose)
        with Session(engine) as db:
            if app_role._server_major(db) != 13:
                self.skipTest('native PG13 only')
            for module in (app_role, definer):
                self.assertIsNone(db.execute(module._query_for_major(13),
                    {'schema': 'test_preparation_absent_compat'}).scalar_one_or_none())
            observed = db.execute(snapshot._query_for_major(13),
                {'schema': 'test_preparation_absent_compat'}).scalar_one()
            self.assertIsNone(observed['schema_oid'])


if __name__ == '__main__':
    unittest.main()
