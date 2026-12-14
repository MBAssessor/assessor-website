"""Atomic fresh-history preparation only; no production activation or cleanup."""
import os
import unittest
import threading
import time
from uuid import uuid4
from sqlalchemy import create_engine, text, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from app.domain.preparation.ingest_history_bootstrap_plan import build_ingest_history_bootstrap_plan as plan
from app.domain.preparation.ingest_history_observation import observe_ingest_revision_in_session as observe
from app.domain.preparation.ingest_protection_snapshot import inspect_ingest_protection_snapshot_in_session as inspect
from app.models.document_ingest import DocumentIngest
import test_preparation_ingest_history_schema as fixtures


class FreshBootstrapPlanTests(unittest.TestCase):
    def test_plan_is_explicit_pure_qualified_and_preserves_trigger_bodies(self):
        result = plan(schema='synthetic', owner_role='synthetic_owner', app_role='synthetic_app')
        self.assertFalse(result['executed'])
        self.assertTrue(result['requires_single_transaction'])
        self.assertTrue(result['requires_operator_preflight'])
        self.assertTrue(result['requires_postcommit_real_app_check'])
        self.assertEqual(len(result['statements']), 14)
        self.assertIn('ACCESS EXCLUSIVE', result['statements'][0])
        self.assertIn('CREATE TABLE "synthetic"."preparation_ingest_events"', result['statements'][3])
        self.assertIn('TG_TABLE_SCHEMA', result['statements'][3])
        self.assertIn('%I.preparation_ingest_events', result['statements'][3])
        self.assertFalse(result['source_change_history_verified'])

    def test_invalid_identifiers_and_same_roles_are_rejected(self):
        for value in (True, '', 'a.b', 'x;sql', 'MixedCase', 'x' * 64):
            for field in ('schema', 'owner_role', 'app_role'):
                args = dict(schema='synthetic', owner_role='owner', app_role='app')
                args[field] = value
                with self.assertRaises(ValueError):
                    plan(**args)
        with self.assertRaises(ValueError):
            plan(schema='synthetic', owner_role='same', app_role='same')


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class FreshBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.IngestHistorySchemaTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.engine = self.helper.engine
        self.owner, self.app = 'wa_boot_owner_' + uuid4().hex, 'wa_boot_app_' + uuid4().hex
        with self.engine.begin() as c:
            self.schema = c.execute(text('SELECT current_schema()')).scalar_one()
            c.exec_driver_sql(f'CREATE ROLE "{self.app}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS')
            c.exec_driver_sql(f'GRANT USAGE ON SCHEMA "{self.schema}" TO "{self.app}"')
            c.exec_driver_sql(f'GRANT SELECT,UPDATE ON "{self.schema}".document_ingests TO "{self.app}"')
        url = make_url(os.environ['DOCUMENT_PIPELINE_TEST_PG_DSN'])
        if (not str(url.query.get('host', '')).startswith('/tmp/wa-doc-pipeline-')
                or str(url.query.get('port')) != '55495' or url.database != 'postgres'):
            raise AssertionError('private local PG only')
        self.app_engine = create_engine(url.set(username=self.app),
            connect_args={'options': f'-csearch_path={self.schema} -clock_timeout=3000 -cstatement_timeout=15000'})
        self.addCleanup(self.app_engine.dispose)
        self.sql = plan(schema=self.schema, owner_role=self.owner, app_role=self.app)['statements']

    def execute(self, statements=None):
        with self.engine.begin() as c:
            for statement in self.sql if statements is None else statements:
                with c.connection.driver_connection.cursor() as cursor:
                    cursor.execute(statement)

    def test_atomic_commit_then_real_app_check_and_legacy_new_boundary(self):
        with self.fixture.sessions() as db:
            old = db.scalars(select(DocumentIngest)).first()
            old_id, old_token = old.id, old.token
        self.execute()
        with Session(self.app_engine) as db:
            self.assertTrue(inspect(db, schema=self.schema)['current_checks_match'])
            previous = observe(db, schema=self.schema, ingest_id=old_id, token=old_token)
            self.assertEqual(previous['state'], 'legacy_history_unavailable')
        new_id = self.helper.add_new()
        with self.fixture.sessions() as db:
            new_token = db.get(DocumentIngest, new_id).token
        with Session(self.app_engine) as db:
            current = observe(db, schema=self.schema, ingest_id=new_id, token=new_token)
            self.assertEqual(current['state'], 'observed_untrusted')
            self.assertEqual(current['revision'], current['insertion_revision'])
            self.assertIsNotNone(current['epoch'])
            self.assertFalse(current['protection_verified'])

    def test_existing_history_retry_is_rejected_without_rotating_epoch(self):
        self.execute()
        with self.engine.connect() as c:
            before = c.execute(text('SELECT epoch FROM preparation_ingest_history_epoch')).scalar_one()
        with self.assertRaises(self.engine.dialect.dbapi.Error) as rejected:
            self.execute()
        self.assertIn('history_bootstrap_requires_fresh_objects', str(rejected.exception))
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT epoch FROM preparation_ingest_history_epoch')).scalar_one(), before)
        with Session(self.app_engine) as db:
            self.assertTrue(inspect(db, schema=self.schema)['current_checks_match'])

    def test_failure_after_owner_transfer_rolls_back_all_new_history_objects(self):
        # Lock, path, preflight, schema plus first 7 owner commands reaches ALTER OWNER.
        with self.assertRaises(self.engine.dialect.dbapi.Error):
            self.execute(self.sql[:11] + ['SELECT 1/0'])
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT count(*) FROM pg_catalog.pg_class r '
                'JOIN pg_catalog.pg_namespace n ON n.oid=r.relnamespace WHERE n.nspname=:schema '
                "AND r.relname IN ('preparation_ingest_events','preparation_ingest_history_epoch','preparation_ingest_events_revision_seq')"),
                {'schema': self.schema}).scalar_one(), 0)
            self.assertEqual(c.execute(text('SELECT count(*) FROM pg_catalog.pg_roles WHERE rolname=:owner'),
                {'owner': self.owner}).scalar_one(), 0)
            self.assertGreater(c.execute(text('SELECT count(*) FROM document_ingests')).scalar_one(), 0)

    def test_existing_function_overload_is_not_overwritten(self):
        with self.engine.begin() as c:
            c.exec_driver_sql('CREATE FUNCTION preparation_ingest_history_append(integer) RETURNS integer LANGUAGE sql AS $$SELECT $1$$')
        with self.assertRaises(self.engine.dialect.dbapi.Error) as rejected:
            self.execute()
        self.assertIn('history_bootstrap_requires_fresh_objects', str(rejected.exception))
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT preparation_ingest_history_append(7)')).scalar_one(), 7)

    def test_source_writer_waits_until_atomic_installation_commits(self):
        started, done = threading.Event(), threading.Event()
        worker_state = {}
        def write_source():
            try:
                with self.app_engine.begin() as c:
                    c.exec_driver_sql("SET LOCAL lock_timeout='10s'")
                    worker_state['pid'] = c.execute(text('SELECT pg_backend_pid()')).scalar_one()
                    started.set()
                    c.execute(text("UPDATE document_ingests SET work_status='QUEUED' WHERE id=1"))
            except BaseException as exc:
                worker_state['error'] = exc
            finally:
                done.set()
        with self.engine.begin() as installer:
            for statement in self.sql[:3]:
                with installer.connection.driver_connection.cursor() as cursor:
                    cursor.execute(statement)
            installer_pid = installer.execute(text('SELECT pg_backend_pid()')).scalar_one()
            worker = threading.Thread(target=write_source)
            worker.start()
            self.addCleanup(worker.join, 10)
            self.assertTrue(started.wait(3))
            blocked = False
            deadline = time.monotonic() + 3
            with self.engine.connect() as observer:
                while time.monotonic() < deadline:
                    blockers = observer.execute(text('SELECT pg_catalog.pg_blocking_pids(:pid)'),
                                                {'pid': worker_state['pid']}).scalar_one()
                    if installer_pid in blockers:
                        blocked = True
                        break
                    time.sleep(.02)
            self.assertTrue(blocked)
            self.assertFalse(done.is_set())
            for statement in self.sql[3:]:
                with installer.connection.driver_connection.cursor() as cursor:
                    cursor.execute(statement)
        worker.join(10)
        self.assertTrue(done.is_set())
        self.assertNotIn('error', worker_state)
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT operation FROM preparation_ingest_events WHERE ingest_id=1')).scalars().all(), ['UPDATE'])
