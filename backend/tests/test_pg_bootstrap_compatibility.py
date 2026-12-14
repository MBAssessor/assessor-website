"""Real isolated PG regression, opt-in DSN + exact owned datadir safety gate."""
import os,json,unittest,uuid
from pathlib import Path
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from app.db.migrations.runner import MigrationRunner,discover_migration_files,compute_checksum

class PostgresBootstrapCompatibility(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  dsn=os.environ.get('TEST_DATABASE_URL');expected=os.environ.get('TEST_PG_ISOLATED_DATADIR')
  if not dsn or not expected:raise unittest.SkipTest('Explicit owned local PostgreSQL target/datadir required')
  url=make_url(dsn)
  if url.host!='127.0.0.1' or url.port!=55432 or not url.database.startswith('avilda_ie515_test_'):raise RuntimeError('Refusing unowned/nonlocal PG test target')
  cls.url=url;cls.admin=create_engine(url)
  with cls.admin.connect() as c:
   data=c.execute(text("SHOW data_directory")).scalar_one();assert Path(data).resolve()==Path(expected).resolve()
  cls.directory=Path(__file__).resolve().parents[1]/'app/db/migrations/postgresql'
 @classmethod
 def tearDownClass(cls):cls.admin.dispose()
 def setUp(self):
  self.schema='test_bootstrap_'+uuid.uuid4().hex
  with self.admin.begin() as c:c.exec_driver_sql('CREATE SCHEMA '+self.schema)
  self.runner=MigrationRunner(self.url.set(query={'options':'-csearch_path='+self.schema}).render_as_string(hide_password=False))
 def tearDown(self):
  self.runner.close()
  with self.admin.begin() as c:c.exec_driver_sql('DROP SCHEMA '+self.schema+' CASCADE')
 def sql(self,s):
  with self.runner.engine.begin() as c:return c.exec_driver_sql(s).all() if s.lstrip().upper().startswith('SELECT') else c.exec_driver_sql(s)
 def base(self):
  self.runner._ensure_schema_migrations();f=discover_migration_files(self.directory)[0];self.runner._execute_sql_file(f.up_path);self.runner._record_applied('0100',compute_checksum(f.up_path))
 def ledger(self):return self.sql('SELECT version,checksum,applied_at FROM schema_migrations ORDER BY version')
 def execute(self,v,down=False):
  f=next(f for f in discover_migration_files(self.directory) if f.version==v)
  self.runner._execute_sql_file(self.runner._execution_file(f,down=down));return f
 def test_empty_apply_original_identity_and_tail_rollback_reapply(self):
  actions=self.runner.apply_pending(True);self.assertEqual(2,sum('[SKIP]' in a for a in actions));self.assertEqual(3,sum('execution_checksum=' in a for a in actions));self.assertEqual(31,len(self.ledger()))
  files=discover_migration_files(self.directory);self.assertEqual({f.version:compute_checksum(f.up_path) for f in files if f.version not in ['0150','0171']},dict(self.runner._load_applied()))
  self.assertEqual(['0151','0160','0161'],[r[0] for r in self.sql("SELECT version FROM schema_migration_executions ORDER BY id")])
  before=self.ledger();self.assertTrue(all('[SKIP]' in a for a in self.runner.apply_pending(True)));self.assertEqual(before,self.ledger())
  self.runner.rollback_to('0186',True);self.assertEqual(28,len(self.ledger()));self.runner.apply_pending(True);self.assertEqual(before[:28],self.ledger()[:28]);self.assertEqual(31,len(self.ledger()))
 def test_historical_ledger_keeps_checksum_and_timestamp(self):
  self.base();f=self.execute('0151');self.runner._record_applied('0151',compute_checksum(f.up_path));before=self.ledger();self.runner.apply_pending(True);self.assertEqual(before,self.ledger()[:2])
 def test_checksum_mismatch_rejects_apply_and_down(self):
  self.base();self.sql("UPDATE schema_migrations SET checksum='wrong' WHERE version='0100'")
  for fn in [lambda:self.runner.apply_pending(True),lambda:self.runner.rollback_to('0000',True)]:
   with self.assertRaisesRegex(RuntimeError,'checksum mismatch'):fn()
  self.assertEqual('wrong',self.ledger()[0][1]);self.assertEqual(1,len(self.sql("SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='order_drafts'")))
 def test_0151_wrong_column_type_is_not_accepted(self):
  self.base();self.sql('ALTER TABLE order_drafts DROP CONSTRAINT order_drafts_order_id_fkey');self.sql('ALTER TABLE order_drafts ALTER COLUMN order_id TYPE text USING order_id::text')
  with self.assertRaisesRegex(Exception,'nullable integer'):self.execute('0151')
  self.assertEqual(['0100'],[r[0] for r in self.ledger()])
 def test_0151_missing_fk_is_not_accepted(self):
  self.base();self.sql('ALTER TABLE order_drafts DROP CONSTRAINT order_drafts_order_id_fkey')
  with self.assertRaisesRegex(Exception,'FK must reference'):self.execute('0151')
 def test_0151_wrong_index_is_not_accepted(self):
  self.base();self.sql('DROP INDEX idx_order_drafts_order_id');self.sql('CREATE INDEX idx_order_drafts_order_id ON order_drafts(status)')
  with self.assertRaisesRegex(Exception,'index incompatible'):self.execute('0151')
 def test_0160_wrong_existing_storage_column_is_not_accepted(self):
  self.base();self.sql('ALTER TABLE draft_documents ALTER COLUMN storage_key TYPE varchar(50)')
  with self.assertRaisesRegex(Exception,'nullable text'):self.execute('0160')
 def test_compatibility_down_preserves_0100_columns_and_data(self):
  self.base();before=self.sql("SELECT table_name,column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema=current_schema() ORDER BY 1,ordinal_position")
  self.sql("INSERT INTO order_drafts(status,declaration_data,created_at,updated_at) VALUES('draft','{\"sentinel\":1}',NOW(),NOW())")
  for v in ['0151','0160','0161']:self.execute(v)
  for v in ['0161','0160','0151']:self.execute(v,True)
  self.assertEqual(before,self.sql("SELECT table_name,column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema=current_schema() ORDER BY 1,ordinal_position"));self.assertEqual(1,self.sql("SELECT count(*) FROM order_drafts WHERE declaration_data->>'sentinel'='1'")[0][0])
 def test_historical_0161_down_null_guard_preserves_data_and_ledger(self):
  self.base();self.sql("DELETE FROM schema_migrations WHERE version='0100'");f=self.execute('0161');self.runner._record_applied('0161',compute_checksum(f.up_path));self.sql("INSERT INTO order_drafts(status,declaration_data,created_at,updated_at) VALUES('draft','{}',NOW(),NOW())");before=self.ledger()
  with self.assertRaises(Exception):self.runner.rollback_to('0160',True)
  self.assertEqual(before,self.ledger());self.assertEqual(1,self.sql('SELECT count(*) FROM order_drafts')[0][0])
 def test_manifest_execution_pin_rejects_tampering(self):
  f=next(f for f in discover_migration_files(self.directory) if f.version=='0151')
  from unittest.mock import patch
  original=compute_checksum
  def altered(p):return '0'*64 if p.parent.name=='compatibility' else original(p)
  with patch('app.db.migrations.runner.compute_checksum',side_effect=altered):
   with self.assertRaisesRegex(RuntimeError,'execution checksum mismatch'):self.runner._execution_file(f)
 def test_manifest_original_pin_rejects_tampering(self):
  f=next(f for f in discover_migration_files(self.directory) if f.version=='0151')
  from unittest.mock import patch
  original=compute_checksum
  def altered(p):return '0'*64 if p==f.up_path else original(p)
  with patch('app.db.migrations.runner.compute_checksum',side_effect=altered):
   with self.assertRaisesRegex(RuntimeError,'original checksum mismatch'):self.runner._execution_file(f)
 def test_rewritten_execution_provenance_is_rejected_without_ledger_rewrite(self):
  self.runner.apply_pending(True);before=self.ledger();self.sql("UPDATE schema_migration_executions SET execution_checksum='wrong' WHERE version='0151'")
  with self.assertRaisesRegex(RuntimeError,'execution checksum mismatch'):self.runner.apply_pending(True)
  with self.assertRaisesRegex(RuntimeError,'execution checksum mismatch'):self.runner.rollback_to('0100',True)
  self.assertEqual(before,self.ledger())
