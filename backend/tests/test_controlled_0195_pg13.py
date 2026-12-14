"""0195 kernel unit tests plus opt-in private PG13; never a production DSN."""
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from app.db.migrations import controlled_0195 as migration


class SourcePinTests(unittest.TestCase):
    def test_original_pins_and_outer_transaction_removed_only(self):
        body=migration._pins()
        self.assertTrue(body.startswith('CREATE TABLE document_ingests ('))
        self.assertNotIn('BEGIN;',body);self.assertNotIn('COMMIT;',body)
        self.assertIn('CREATE INDEX ix_document_ingests_work_status',body)

    def test_destructive_original_rollback_is_never_an_action(self):
        for action in ['rollback','archive','drop']:
            with self.assertRaisesRegex(migration.GuardBlocked,'DESTRUCTIVE'):
                migration.execute(None,None,action=action)

    def test_changed_pinned_source_is_rejected_before_any_engine_use(self):
        with patch.object(migration.Path,'read_bytes',return_value=b'changed'):
            with self.assertRaisesRegex(migration.GuardBlocked,'PIN_MISMATCH'):
                migration.execute(None,None)

    def test_check_canonicalization_preserves_parentheses_and_literal_case(self):
        self.assertNotEqual(migration._canonical('a AND b OR c AND d'),migration._canonical('a AND (b OR c) AND d'))
        self.assertNotEqual(migration._canonical("status='CLEAN'"),migration._canonical("status='clean'"))
        self.assertEqual(migration._canonical(" CHECK ( x > 0 ) "),migration._canonical('check(x>0)'))


@unittest.skipUnless(os.getenv('EM0195_PRIVATE_PG13_SOCKET'),'explicit private PG13 fixture required')
class Controlled0195Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.socket=Path(os.environ['EM0195_PRIVATE_PG13_SOCKET'])
        if cls.socket.parent.parent!=Path('/home/assessor-test') or not cls.socket.parent.name.startswith('em-pg13-0198-20261024-'):
            raise RuntimeError('private fixture path required')
        cls.role='em0195_fixture_'+uuid.uuid4().hex[:16]
        admin=create_engine(URL.create('postgresql+psycopg2',username='em_pg13_owner',database='postgres',query={'host':str(cls.socket),'port':'55498'}))
        try:
            with admin.begin() as c:
                if c.execute(text("SELECT current_setting('server_version_num')::int")).scalar()!=130023:
                    raise RuntimeError('private PG13.23 required')
                c.exec_driver_sql('CREATE ROLE '+cls.role+' LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT')
                c.exec_driver_sql('GRANT CREATE ON DATABASE postgres TO '+cls.role)
                c.exec_driver_sql('GRANT EXECUTE ON FUNCTION pg_control_system() TO '+cls.role)
        finally:
            admin.dispose()
        print('PRIVATE0195_ROLE='+cls.role,flush=True)

    def setUp(self):
        self.schema='ctrl0195_'+uuid.uuid4().hex
        self.engine=create_engine(URL.create('postgresql+psycopg2',username=self.role,database='postgres',query={'host':str(self.socket),'port':'55498','options':'-csearch_path='+self.schema+' -cstatement_timeout=10000'}))
        with self.engine.begin() as c:
            c.exec_driver_sql('CREATE SCHEMA '+self.schema)
            c.exec_driver_sql('CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,checksum TEXT NOT NULL,applied_at TIMESTAMP NOT NULL)')
            c.execute(text("INSERT INTO schema_migrations VALUES('0172',:sha,'2026-10-20T10:00:00'),('0198',:sha,'2026-10-24T10:00:00')"),dict(sha='a'*64))
            c.exec_driver_sql("CREATE TABLE keep_business(id INT PRIMARY KEY,value TEXT);INSERT INTO keep_business VALUES(1,'MUST_STAY')")
            db,oid,version,system,schema_oid,role=c.execute(text("SELECT current_database(),(SELECT oid FROM pg_database WHERE datname=current_database()),current_setting('server_version_num')::int,system_identifier::text,current_schema()::regnamespace::oid,current_user FROM pg_control_system()")).one()
            self.bound=migration.BoundTarget(migration.Target(db,oid,self.schema,version),system,schema_oid,role,migration.ledger_digest(c,self.schema))
        self.directory=tempfile.TemporaryDirectory(prefix='em0195-intent-');os.chmod(self.directory.name,0o700)
        self.addCleanup(self.directory.cleanup);self.addCleanup(self.engine.dispose)

    def tearDown(self):
        evidence=os.environ.get('EM0195_EVIDENCE_DIR')
        if evidence:
            destination=Path(evidence)/self.schema;destination.mkdir(parents=True)
            for source in Path(self.directory.name).glob('*.json'):
                (destination/source.name).write_bytes(source.read_bytes())

    def state(self):
        return migration.execute(self.engine,self.bound)['snapshot']

    def run_action(self,**kw):
        return migration.execute(self.engine,self.bound,self.directory.name,str(uuid.uuid4()),dry_run=False,**kw)

    def test_dry_run_is_readonly_bound_and_has_no_authority(self):
        result=migration.execute(self.engine,self.bound)
        self.assertFalse(result['execution_authorized']);self.assertEqual(result['snapshot']['state'],'UP_CANDIDATE')
        self.assertEqual(list(Path(self.directory.name).glob('*.json')),[])

    def test_atomic_apply_exact_metadata_and_matching_noop_preserve_other_tables_and_ledger(self):
        self.assertEqual(self.run_action(),'COMMITTED')
        before=self.state();self.assertEqual(before['state'],'APPLIED')
        self.assertEqual(self.run_action(),'MATCHING_NOOP');self.assertEqual(self.state(),before)
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT value FROM keep_business')).scalar(),'MUST_STAY')
            self.assertEqual(c.execute(text("SELECT count(*) FROM schema_migrations WHERE version IN ('0172','0198') AND checksum=repeat('a',64)")).scalar(),2)

    def test_retain_rollback_keeps_registry_oid_data_and_0195_ledger(self):
        self.run_action()
        with self.engine.begin() as c:
            c.exec_driver_sql("INSERT INTO document_ingests(token,source,doc_type,filename,mime,storage_path,sha256,size_bytes,scan_status,work_status,created_at,updated_at) VALUES(repeat('1',32),'synthetic','other','original.xml','application/xml','synthetic/private',repeat('a',64),10,'CLEAN','COMPLETE',NOW(),NOW())")
        before=self.state();self.assertEqual(self.run_action(action='retain'),'RETAINED');self.assertEqual(self.state(),before)

    def test_ddl_or_intent_failure_rolls_back_table_sequence_and_ledger(self):
        before=self.state()
        def fault(connection):raise RuntimeError('injected before ledger')
        with self.assertRaisesRegex(RuntimeError,'injected'):
            self.run_action(_after_ddl=fault)
        self.assertEqual(self.state(),before)
        with patch.object(migration,'durable',side_effect=OSError('fsync fault')):
            with self.assertRaises(OSError):self.run_action()
        self.assertEqual(self.state(),before)

    def test_commit_unknown_before_or_after_requires_same_uuid_reconcile_and_never_retries(self):
        for committed in (False,True):
            operation=str(uuid.uuid4())
            def lost(transaction):
                if committed:transaction.commit()
                raise OSError('lost commit acknowledgement')
            with self.assertRaises(migration.CommitUnknown):
                migration.execute(self.engine,self.bound,self.directory.name,operation,dry_run=False,_commit=lost)
            with self.assertRaisesRegex(migration.GuardBlocked,'UNRESOLVED'):
                self.run_action()
            self.assertEqual(migration.reconcile(self.engine,self.bound,self.directory.name,operation),'COMMITTED' if committed else 'ROLLED_BACK')
            with self.assertRaisesRegex(migration.GuardBlocked,'RECONCILE_ONLY'):
                migration.execute(self.engine,self.bound,self.directory.name,operation,dry_run=False)

    def test_identity_prior_ledger_and_existing_unregistered_table_mismatch_fail_closed(self):
        for bound in [replace(self.bound,system_identifier='wrong'),replace(self.bound,schema_oid=self.bound.schema_oid+1),replace(self.bound,role='wrong'),replace(self.bound,prior_ledger_sha256='b'*64)]:
            with self.assertRaises(migration.GuardBlocked):migration.execute(self.engine,bound)
        with self.engine.begin() as c:c.exec_driver_sql('CREATE TABLE document_ingests(id INT)')
        with self.assertRaisesRegex(migration.GuardBlocked,'DDL_LEDGER_GAP'):self.run_action()

    def test_changed_existing_metadata_or_0195_checksum_never_reruns_ddl(self):
        self.run_action()
        with self.engine.begin() as c:c.exec_driver_sql('ALTER TABLE document_ingests ADD COLUMN unexpected TEXT')
        with self.assertRaisesRegex(migration.GuardBlocked,'COLUMNS_MISMATCH'):self.run_action()

    def test_legacy_advisory_lock_busy_has_no_mutations(self):
        before=self.state()
        with self.engine.connect() as control:
            migration.lock(control)
            try:
                with self.assertRaisesRegex(migration.GuardBlocked,'LOCK_BUSY'):self.run_action()
            finally:migration.release(control)
        self.assertEqual(self.state(),before)

    def test_registry_check_index_sequence_rls_and_foreign_key_drift_fail_closed(self):
        changes=[("ALTER TABLE document_ingests DROP CONSTRAINT document_ingests_size_bytes_check",'CHECK_CONSTRAINT'),
                 ("ALTER TABLE document_ingests DROP CONSTRAINT document_ingests_check; ALTER TABLE document_ingests ADD CHECK (work_status = 'RUNNING' AND (worker_slot IS NOT NULL OR work_status <> 'RUNNING') AND worker_slot IS NULL)",'CHECK_CONSTRAINT'),
                 ('DROP INDEX ix_document_ingests_work_status','INDEX_MISMATCH'),
                 ('ALTER SEQUENCE document_ingests_id_seq INCREMENT 2','SEQUENCE_ATTRIBUTES'),
                 ('ALTER TABLE document_ingests ENABLE ROW LEVEL SECURITY','UNSUPPORTED_RELATION'),
                 ('ALTER TABLE document_ingests ADD COLUMN unexpected_parent INTEGER REFERENCES keep_business(id)','COLUMNS_MISMATCH')]
        for sql,reason in changes:
            with self.subTest(sql=sql):
                self.run_action()
                with self.engine.connect().execution_options(isolation_level='SERIALIZABLE') as c:
                    transaction=c.begin();c.exec_driver_sql(sql)
                    try:
                        with self.assertRaisesRegex(migration.GuardBlocked,reason):migration.snapshot(c,self.bound,True)
                    finally:transaction.rollback()

    def test_changed_ledger_pin_and_incompatible_prior_ledger_shape_fail_closed(self):
        self.run_action()
        for sql,reason in [("UPDATE schema_migrations SET checksum=repeat('b',64) WHERE version='0195'",'0195_PIN'),
                           ("UPDATE schema_migrations SET checksum=repeat('b',64) WHERE version='0172'",'PRIOR_LEDGER_PIN'),
                           ('ALTER TABLE schema_migrations ALTER COLUMN applied_at SET DEFAULT NOW()','LEDGER_COLUMNS'),
                           ('CREATE INDEX unexpected_ledger_expr ON schema_migrations((length(version)))','LEDGER_INDEX')]:
            with self.subTest(sql=sql),self.engine.connect().execution_options(isolation_level='SERIALIZABLE') as c:
                transaction=c.begin();c.exec_driver_sql(sql)
                try:
                    with self.assertRaisesRegex(migration.GuardBlocked,reason):migration.snapshot(c,self.bound,True)
                finally:transaction.rollback()

    def test_reserved_name_collision_and_ledger_without_table_fail_before_ddl(self):
        with self.engine.begin() as c:c.exec_driver_sql('CREATE TABLE document_ingests_id_seq(id INT)')
        with self.assertRaisesRegex(migration.GuardBlocked,'RESERVED_RELATION_COLLISION'):self.run_action()
        with self.engine.begin() as c:
            c.exec_driver_sql('DROP TABLE document_ingests_id_seq')
            c.execute(text("INSERT INTO schema_migrations VALUES('0195',:sha,NOW())"),dict(sha=migration.UP_SHA))
        with self.assertRaisesRegex(migration.GuardBlocked,'DDL_LEDGER_GAP'):self.run_action()

    def test_pg_temp_cannot_shadow_bound_ledger_or_registry(self):
        with self.engine.connect() as c:
            c.exec_driver_sql('CREATE TEMP TABLE schema_migrations(unsafe INT); CREATE TEMP TABLE document_ingests(unsafe INT)');c.commit()
            state=migration.snapshot(c,self.bound)
            self.assertEqual(state['state'],'UP_CANDIDATE')

    def test_bound_schema_cannot_shadow_catalog_identity_functions(self):
        with self.engine.begin() as c:
            c.exec_driver_sql("CREATE FUNCTION current_database() RETURNS name LANGUAGE sql AS $$ SELECT 'SHADOW'::name $$")
        self.assertEqual(self.state()['state'],'UP_CANDIDATE')
        self.assertEqual(self.run_action(),'COMMITTED')

    def test_unresolved_cannot_be_cleared_by_another_operations_receipt(self):
        operation=str(uuid.uuid4())
        def lost(transaction):raise OSError('lost before commit')
        with self.assertRaises(migration.CommitUnknown):migration.execute(self.engine,self.bound,self.directory.name,operation,dry_run=False,_commit=lost)
        migration.durable(self.directory.name,operation+'.resolution.json',dict(operation=str(uuid.uuid4()),verdict='ROLLED_BACK'))
        with self.assertRaisesRegex(migration.GuardBlocked,'UNRESOLVED'):self.run_action()

    def test_journal_permissions_and_postcommit_data_drift_fail_closed(self):
        os.chmod(self.directory.name,0o755)
        with self.assertRaisesRegex(migration.GuardBlocked,'PRIVATE_JOURNAL'):self.run_action()
        os.chmod(self.directory.name,0o700)
        operation=str(uuid.uuid4());migration.execute(self.engine,self.bound,self.directory.name,operation,dry_run=False)
        with self.engine.begin() as c:
            c.exec_driver_sql("INSERT INTO document_ingests(token,source,doc_type,filename,mime,storage_path,sha256,size_bytes,scan_status,work_status,created_at,updated_at) VALUES(repeat('1',32),'synthetic','other','x','application/xml','synthetic/private',repeat('a',64),1,'CLEAN','COMPLETE',NOW(),NOW())")
        self.assertEqual(migration.reconcile(self.engine,self.bound,self.directory.name,operation),'UNKNOWN')


if __name__=='__main__':unittest.main()
