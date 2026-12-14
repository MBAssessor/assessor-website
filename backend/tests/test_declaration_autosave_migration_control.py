"""Controlled 0200 operator proofs, exclusively the established private PG13."""
from dataclasses import asdict, replace
import importlib.util
from pathlib import Path
import sys
from uuid import uuid4
import unittest

from sqlalchemy import text

import test_record_working_copies_pg as working_fixtures

ROOT=Path(__file__).resolve().parents[2]
HELPER=ROOT/'ops/releases/declaration-autosave-20261029/migration_control.py'
spec=importlib.util.spec_from_file_location('declaration_0200_operator',HELPER)
control=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=control
spec.loader.exec_module(control)
SQL=ROOT/'backend/app/db/migrations/postgresql'
UP=SQL/'0200_record_working_copies.sql'
DOWN=SQL/'0200_record_working_copies__rollback.sql'


class MigrationControlPGTests(unittest.TestCase):
    def setUp(self):
        self.base=working_fixtures.WorkingCopiesPGTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.engine=self.base.fx.engine
        identity=control.probe(self.engine)
        self.bound=control.BoundTarget(**{key:identity[key] for key in ('database','schema','system_identifier','database_oid','schema_oid','operator')},
                                      runtime_role='wa_working_copy_runtime_test',private_test=True)
        with self.engine.begin() as conn:
            conn.execute(text('CREATE TABLE schema_migrations(version TEXT PRIMARY KEY,checksum TEXT NOT NULL,applied_at TIMESTAMP NOT NULL)'))
            conn.execute(text("INSERT INTO schema_migrations VALUES('0199',:old,now()),('0200',:sha,now())"),{'old':'a'*64,'sha':control.UP_SHA})
        self.journal=self.base.fx.root/'migration-journal';self.journal.mkdir(mode=0o700)
        self.gate={'verified':True,'target':asdict(self.bound),'backup_sha256':'b'*64,
                   'restore_list_sha256':'c'*64,'source_context_sha256':'d'*64}

    def execute(self,action='up',**kwargs):
        return control.execute(self.engine,self.bound,UP,DOWN,self.journal,uuid4(),action=action,dry_run=False,backup_gate=self.gate,**kwargs)

    def absent(self):
        with self.engine.begin() as conn:
            for name in control.TABLES[1:]:
                self.assertEqual(conn.execute(text('SELECT count(*) FROM '+name)).scalar_one(),0)
            conn.exec_driver_sql('DROP TABLE record_working_copy_receipts,record_working_copies,record_working_copy_control')
            conn.execute(text("DELETE FROM schema_migrations WHERE version='0200'"))

    def test_dryread_and_enabled_replay_never_write_ledger_or_rows(self):
        before=control.inspect(self.engine,self.bound)
        dry=control.execute(self.engine,self.bound,UP,DOWN,dry_run=True)
        self.assertFalse(dry['execution_authorized']);self.assertEqual(dry['snapshot'],before)
        replay=self.execute();self.assertEqual(replay['verdict'],'ALREADY_ENABLED')
        self.assertEqual(control.inspect(self.engine,self.bound),before)
        self.assertEqual(list(self.journal.iterdir()),[])

    def test_fresh_up_commits_ddl_and_ledger_together(self):
        self.absent();before=control.inspect(self.engine,self.bound)
        result=self.execute();self.assertEqual(result['verdict'],'COMMITTED')
        post=result['snapshot'];self.assertEqual(post['state'],'ENABLED')
        self.assertEqual(post['protected'],before['protected'])
        self.assertEqual(post['ledger']['0199'],before['ledger']['0199'])
        self.assertEqual(post['ledger']['0200']['checksum'],control.UP_SHA)

    def test_rollback_keeps_payload_receipts_and_ledger_then_up_reenables(self):
        self.base.put();before=control.inspect(self.engine,self.bound)
        down=self.execute('rollback');self.assertEqual(down['verdict'],'COMMITTED')
        self.assertEqual(down['snapshot']['state'],'DISABLED')
        self.assertEqual(down['snapshot']['payloads'],before['payloads'])
        self.assertEqual(down['snapshot']['ledger'],before['ledger'])
        self.assertEqual(self.execute('rollback')['verdict'],'ALREADY_DISABLED')
        up=self.execute();self.assertEqual(up['verdict'],'COMMITTED')
        self.assertEqual(up['snapshot']['payloads'],before['payloads'])
        self.assertEqual(up['snapshot']['ledger'],before['ledger'])

    def test_mismatched_instance_backup_and_sql_block_before_mutation(self):
        before=control.inspect(self.engine,self.bound)
        bad=replace(self.bound,database_oid=self.bound.database_oid+1)
        with self.assertRaises(control.Blocked):control.inspect(self.engine,bad)
        with self.assertRaises(control.Blocked):control.execute(self.engine,self.bound,UP,DOWN,self.journal,uuid4(),dry_run=False)
        changed=self.base.fx.root/'changed.sql';changed.write_bytes(UP.read_bytes()+b'--changed\n')
        with self.assertRaises(control.Blocked):control.execute(self.engine,self.bound,changed,DOWN,dry_run=True)
        self.assertEqual(control.inspect(self.engine,self.bound),before)

    def test_source_rollback_empty_guard_rejects_saved_copy_under_the_ddl_locks(self):
        self.base.put();before=control.inspect(self.engine,self.bound)
        with self.assertRaises(control.Blocked) as caught:
            self.execute('rollback',require_empty_rollback=True)
        self.assertEqual(str(caught.exception),'SAVED_WORKING_COPIES_REQUIRE_FORWARD_REPAIR')
        self.assertEqual(control.inspect(self.engine,self.bound),before)
        self.assertEqual(list(self.journal.iterdir()),[])

    def test_schema_or_ledger_drift_blocks_before_replay(self):
        with self.engine.begin() as conn:conn.execute(text("UPDATE schema_migrations SET checksum=:sha WHERE version='0200'"),{'sha':'e'*64})
        with self.assertRaises(control.Blocked):self.execute()

    def test_lost_commit_ack_reconciles_without_reexecution(self):
        self.absent();operation=uuid4()
        def lose_ack(transaction):
            transaction.commit();raise OSError('synthetic acknowledgement loss')
        with self.assertRaises(control.CommitUnknown):
            control.execute(self.engine,self.bound,UP,DOWN,self.journal,operation,dry_run=False,backup_gate=self.gate,_commit=lose_ack)
        with self.assertRaises(control.Blocked):self.execute()
        resolution=control.reconcile(self.engine,self.bound,self.journal,operation)
        self.assertEqual(resolution['verdict'],'COMMITTED')
        self.assertEqual(self.execute()['verdict'],'ALREADY_ENABLED')

    def test_rolled_back_commit_attempt_reconciles_to_before(self):
        self.absent();operation=uuid4();before=control.inspect(self.engine,self.bound)
        def abort(transaction):
            transaction.rollback();raise OSError('synthetic failed commit')
        with self.assertRaises(control.CommitUnknown):
            control.execute(self.engine,self.bound,UP,DOWN,self.journal,operation,dry_run=False,backup_gate=self.gate,_commit=abort)
        result=control.reconcile(self.engine,self.bound,self.journal,operation)
        self.assertEqual(result['verdict'],'ROLLED_BACK');self.assertEqual(result['snapshot'],before)


if __name__=='__main__':unittest.main()
