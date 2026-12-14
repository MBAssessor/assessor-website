"""Targeted tests, opt-in private PG13 socket only. No production connections."""
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from app.db.migrations import controlled_0198 as m


@unittest.skipUnless(os.environ.get('EM0198_PRIVATE_PG13_SOCKET'), 'explicit private PG13 fixture required')
class Controlled0198Tests(unittest.TestCase):
    def setUp(self):
        socket = Path(os.environ['EM0198_PRIVATE_PG13_SOCKET'])
        self.assertEqual(socket.parent.parent, Path('/home/assessor-test'))
        self.assertTrue(socket.parent.name.startswith('em-pg13-0198-20261024-'))
        self.schema = 'exec0198_' + uuid.uuid4().hex
        url = URL.create('postgresql+psycopg2', username='em_pg13_owner', database='postgres',
            query={'host': str(socket), 'port': '55498', 'options': '-csearch_path=' + self.schema + ' -cstatement_timeout=10000'})
        self.e = create_engine(url)
        with self.e.begin() as c:
            c.exec_driver_sql('CREATE SCHEMA ' + self.schema)
            c.exec_driver_sql('CREATE TABLE clients(id BIGINT PRIMARY KEY); CREATE TABLE users(id BIGINT PRIMARY KEY); CREATE TABLE order_submission_messages(id BIGINT PRIMARY KEY); CREATE TABLE list_profiles(id INT PRIMARY KEY,filters_json JSONB NOT NULL); INSERT INTO clients VALUES(1); INSERT INTO users VALUES(10); INSERT INTO order_submission_messages VALUES(100); INSERT INTO list_profiles VALUES(1,\'{"reserved":true,"revision":9,"columns":["lrn","mrn"]}\');')
            db, oid, version, sid, soid, role = c.execute(text("SELECT current_database(),(SELECT oid FROM pg_database WHERE datname=current_database()),current_setting('server_version_num')::int,system_identifier::text,current_schema()::regnamespace::oid,current_user FROM pg_control_system()")).one()
            self.bound = m.BoundTarget(m.Target(db, oid, self.schema, version), sid, soid, role)
        self.directory = tempfile.TemporaryDirectory(prefix='em0198-intents-')
        os.chmod(self.directory.name, 0o700)
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(self.e.dispose)

    def tearDown(self):
        evidence = os.environ.get('EM0198_EVIDENCE_DIR')
        if evidence:
            destination = Path(evidence) / self.schema
            destination.mkdir(parents=True, exist_ok=False)
            for source in Path(self.directory.name).glob('*.json'):
                (destination / source.name).write_bytes(source.read_bytes())

    def run_action(self, **kw):
        return m.execute(self.e, self.bound, self.directory.name, str(uuid.uuid4()), dry_run=False, **kw)

    def state(self):
        return m.execute(self.e, self.bound)['snapshot']

    def test_default_is_readonly(self):
        self.assertFalse(m.execute(self.e, self.bound)['execution_authorized'])
        self.assertEqual(self.state()['state'], 'UP_CANDIDATE')

    def test_apply_archive_restore_preserves_marks_and_profiles(self):
        profiles = self.state()['tables']['list_profiles']
        self.assertEqual(self.run_action(), 'COMMITTED')
        with self.e.begin() as c:
            c.exec_driver_sql("INSERT INTO em_journal_message_reading VALUES(1,10,100,repeat('a',64),true,3,'2026-10-24T10:00Z')")
        original = self.state()['tables'][m.ACTIVE]
        self.assertEqual(self.run_action(action='archive'), 'COMMITTED')
        archived = self.state()['tables'][m.ARCHIVE]
        self.assertEqual(self.run_action(), 'COMMITTED')
        restored = self.state()['tables'][m.ACTIVE]
        for key in ('oid', 'count', 'sha256'):
            self.assertEqual(original[key], archived[key])
            self.assertEqual(original[key], restored[key])
        self.assertEqual(self.state()['tables']['list_profiles'], profiles)

    def test_fault_after_ddl_rolls_back_ddl_and_ledger(self):
        before = self.state()
        def fault(c):
            raise RuntimeError('injected ledger boundary failure')
        with self.assertRaises(RuntimeError):
            self.run_action(_after_ddl=fault)
        self.assertEqual(self.state(), before)

    def test_intent_write_failure_rolls_back(self):
        before = self.state()
        with patch.object(m.os, 'fsync', side_effect=OSError('injected fsync failure')):
            with self.assertRaises(OSError):
                self.run_action()
        self.assertEqual(self.state(), before)

    def test_commit_lost_before_and_after(self):
        for committed in (False, True):
            operation = str(uuid.uuid4())
            def lost(tx):
                if committed:
                    tx.commit()
                raise OSError('injected connection loss')
            with self.assertRaises(m.CommitUnknown):
                m.execute(self.e, self.bound, self.directory.name, operation, dry_run=False, _commit=lost)
            self.assertEqual(m.reconcile(self.e, self.bound, self.directory.name, operation), 'COMMITTED' if committed else 'ROLLED_BACK')
            with self.assertRaises(m.GuardBlocked):
                m.execute(self.e, self.bound, self.directory.name, operation, dry_run=False)

    def test_profile_drift_makes_witness_unknown(self):
        operation = str(uuid.uuid4())
        m.execute(self.e, self.bound, self.directory.name, operation, dry_run=False)
        with self.e.begin() as c:
            c.exec_driver_sql("UPDATE list_profiles SET filters_json='{}'")
        self.assertEqual(m.reconcile(self.e, self.bound, self.directory.name, operation), 'UNKNOWN')

    def test_legacy_lock_blocks_without_mutation(self):
        before = self.state()
        with self.e.connect() as c:
            m.lock(c)
            try:
                with self.assertRaisesRegex(m.GuardBlocked, 'LOCK_BUSY'):
                    self.run_action()
            finally:
                m.unlock(c)
        self.assertEqual(self.state(), before)

    def test_already_applied_refuses_new_execution(self):
        self.run_action()
        before = self.state()
        with self.assertRaisesRegex(m.GuardBlocked, 'PRE_STATE'):
            self.run_action()
        self.assertEqual(self.state(), before)

    def test_wrong_target_refuses_without_ddl(self):
        from dataclasses import replace
        with self.assertRaisesRegex(m.GuardBlocked, 'TARGET'):
            m.execute(self.e, replace(self.bound, schema_oid=0), self.directory.name, str(uuid.uuid4()), dry_run=False)
        self.assertEqual(self.state()['state'], 'UP_CANDIDATE')

    def test_rls_refused(self):
        with self.e.begin() as c:
            c.exec_driver_sql('ALTER TABLE list_profiles ENABLE ROW LEVEL SECURITY')
        with self.assertRaisesRegex(m.GuardBlocked, 'METADATA'):
            self.run_action()

    def test_ddl_ledger_gap_refused(self):
        with self.e.begin() as c:
            with c.connection.driver_connection.cursor() as cursor:
                cursor.execute(m.body('apply'))
        with self.assertRaisesRegex(m.GuardBlocked, 'DDL_LEDGER_GAP'):
            self.run_action()

    def test_original_sql_pins_and_envelopes(self):
        self.assertTrue(m.body('apply').startswith('DO $migration$'))
        self.assertTrue(m.body('archive').startswith('DO $rollback$'))
        with patch.object(m.Path, 'read_bytes', return_value=b'BEGIN; COMMIT;'):
            with self.assertRaisesRegex(m.GuardBlocked, 'PIN'):
                m.body('apply')

    def test_temp_shadow_does_not_receive_ledger_write(self):
        with self.e.begin() as c:
            c.exec_driver_sql('CREATE TEMP TABLE schema_migrations(fake INT)')
        self.assertEqual(self.run_action(), 'COMMITTED')
        self.assertEqual(self.state()['tables']['schema_migrations']['count'], 1)

    def test_archive_commit_lost_can_be_reconciled(self):
        self.run_action()
        operation = str(uuid.uuid4())
        def lost(tx):
            tx.commit()
            raise OSError('lost archive acknowledgement')
        with self.assertRaises(m.CommitUnknown):
            m.execute(self.e, self.bound, self.directory.name, operation, action='archive', dry_run=False, _commit=lost)
        self.assertEqual(m.reconcile(self.e, self.bound, self.directory.name, operation), 'COMMITTED')

    def test_ledger_extra_columns_refused(self):
        self.run_action()
        with self.e.begin() as c:
            c.exec_driver_sql('ALTER TABLE schema_migrations ADD COLUMN unsupported INT')
        with self.assertRaisesRegex(m.GuardBlocked, 'LEDGER_COLUMNS'):
            self.run_action(action='archive')

    def test_reconcile_refuses_while_lock_is_held(self):
        operation = str(uuid.uuid4())
        m.execute(self.e, self.bound, self.directory.name, operation, dry_run=False)
        with self.e.connect() as c:
            m.lock(c)
            try:
                with self.assertRaisesRegex(m.GuardBlocked, 'LOCK_BUSY'):
                    m.reconcile(self.e, self.bound, self.directory.name, operation)
            finally:
                m.unlock(c)

    def test_wrong_archive_oid_cannot_confirm_commit(self):
        self.run_action()
        operation = str(uuid.uuid4())
        m.execute(self.e, self.bound, self.directory.name, operation, action='archive', dry_run=False)
        with self.e.begin() as c:
            c.exec_driver_sql('ALTER TABLE em_journal_message_reading_archive_0198 RENAME TO retained_original')
            with c.connection.driver_connection.cursor() as cursor:
                cursor.execute(m.body('apply'))
                cursor.execute(m.body('archive'))
        self.assertEqual(m.reconcile(self.e, self.bound, self.directory.name, operation), 'UNKNOWN')

    def test_unresolved_operation_blocks_new_uuid(self):
        for committed in (False, True):
            operation = str(uuid.uuid4())
            def lost(tx):
                if committed:
                    tx.commit()
                raise OSError('lost commit response')
            with self.assertRaises(m.CommitUnknown):
                m.execute(self.e, self.bound, self.directory.name, operation, dry_run=False, _commit=lost)
            with self.assertRaisesRegex(m.GuardBlocked, 'UNRESOLVED'):
                self.run_action(action='archive' if committed else 'apply')
            self.assertEqual(m.reconcile(self.e, self.bound, self.directory.name, operation), 'COMMITTED' if committed else 'ROLLED_BACK')

    def test_check_literal_case_and_spaces_are_significant(self):
        self.run_action()
        for regex in ('^[A-F0-9]{64}$', '^[a-f 0-9]{64}$'):
            with self.e.begin() as c:
                c.exec_driver_sql('ALTER TABLE em_journal_message_reading DROP CONSTRAINT IF EXISTS em_journal_message_reading_payload_sha256_check')
                c.exec_driver_sql("ALTER TABLE em_journal_message_reading ADD CONSTRAINT em_journal_message_reading_payload_sha256_check CHECK(payload_sha256 ~ '" + regex + "')")
            with self.assertRaisesRegex(m.GuardBlocked, 'CHECK_CONSTRAINT'):
                self.run_action(action='archive')

    def test_unlock_failure_retains_commit_unknown_uuid(self):
        operation = str(uuid.uuid4())
        with patch.object(m, 'unlock', side_effect=OSError('lost control connection')):
            with self.assertRaises(m.CommitUnknown) as error:
                m.execute(self.e, self.bound, self.directory.name, operation, dry_run=False)
        self.assertEqual(str(error.exception), operation)
        self.assertEqual(m.reconcile(self.e, self.bound, self.directory.name, operation), 'COMMITTED')

    def test_unlock_failure_does_not_replace_lost_commit(self):
        operation = str(uuid.uuid4())
        def lost(tx):
            tx.commit()
            raise OSError('lost commit')
        with patch.object(m, 'unlock', side_effect=OSError('lost control connection')):
            with self.assertRaises(m.CommitUnknown) as error:
                m.execute(self.e, self.bound, self.directory.name, operation, dry_run=False, _commit=lost)
        self.assertEqual(str(error.exception), operation)
        self.assertEqual(m.reconcile(self.e, self.bound, self.directory.name, operation), 'COMMITTED')
