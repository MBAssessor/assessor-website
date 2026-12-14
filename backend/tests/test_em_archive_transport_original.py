"""Private synthetic exact-Records TEST response copies. No real import/network."""
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import text

from app.services import em_archive_transport_original as bridge
from app.services import em_archive_ingest as ingest

spec=importlib.util.spec_from_file_location('transport_archive_fixture',Path(__file__).with_name('test_em_archive_ingest.py'))
fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)


class TransportOriginalTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.ArchiveIngestTests();self.fixture.setUp()
        f=self.fixture
        self.backend=f.root/'backend'
        self.messages=self.backend/'storage/runtime/submissions/messages'
        self.path=self.messages/'2'/('3.'+'a'*32+'.xml')
        self.path.parent.mkdir(parents=True)
        self.data=(b'<n:NACK xmlns:n="http://lrmuitine.lt/mdas/NACK.xsd"><correlationIdentifier>SYNTHETIC-REF</correlationIdentifier>'
                   b'<Error><sequenceNumber>1</sequenceNumber><code>01</code><source>TEST_ONLY</source></Error></n:NACK>')
        self.path.write_bytes(self.data)
        self.sha=hashlib.sha256(self.data).hexdigest()
        self.binding=dict(submission_id=2,record_submission_id=2,client_id=1,environment='test',actor_user_id=1,
                          xml_sha256='1'*64,message_identification='SYNTHETIC-REF',
                          source_binding=dict(record_id=15,dataset_id=14,actor_user_id=1))
        self.binding_sha=hashlib.sha256(json.dumps(self.binding,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
        with f.engine.begin() as db:
            for sql in (
                'CREATE TABLE record_datasets(id INTEGER PRIMARY KEY,record_id INTEGER)',
                "INSERT INTO records VALUES(15,1,'EX')",
                'CREATE TABLE record_submissions(id INTEGER PRIMARY KEY,record_id INTEGER,dataset_id INTEGER)',
                'CREATE TABLE order_submissions(id INTEGER PRIMARY KEY,record_submission_id INTEGER,order_id INTEGER,transport TEXT,status TEXT,sha256 TEXT,last_result_json TEXT)',
                'CREATE TABLE order_submission_messages(id INTEGER PRIMARY KEY,order_submission_id INTEGER,direction TEXT,system TEXT,message_type TEXT,remote_message_id TEXT,payload_content_type TEXT,payload_sha256 TEXT,payload_size_bytes INTEGER,payload_path TEXT,summary_json TEXT,created_at TEXT)',
                'INSERT INTO record_datasets VALUES(14,15)',
                'INSERT INTO record_submissions VALUES(2,15,14)',
            ):db.execute(text(sql))
            db.execute(text("INSERT INTO order_submissions VALUES(2,2,NULL,'direct_emvartai','failed',:sha,:state)"),dict(sha='1'*64,state=json.dumps({bridge.SCOPE:dict(binding=self.binding,binding_sha256=self.binding_sha)})))
            db.execute(text("INSERT INTO order_submission_messages VALUES(3,2,'inbound','em_vartai','NACK','TEST-REMOTE-1','application/xml',:sha,:size,:path,:summary,'2026-10-20T15:35:15+00:00')"),dict(sha=self.sha,size=len(self.data),path=self.path.relative_to(self.backend).as_posix(),summary=json.dumps(dict(scope=bridge.SCOPE,binding_sha256=self.binding_sha))))
        self.patches=[patch.object(bridge,'_backend_root',return_value=self.backend),patch.object(bridge,'_messages_base_dir',return_value=self.messages),
                      patch.object(bridge,'_database_identity',return_value=dict(system_identifier='1234567890',database_oid=123,schema_oid=2200,database='synthetic_test',schema='main'))]
        for item in self.patches:item.start()

    def tearDown(self):
        for item in reversed(self.patches):item.stop()
        self.fixture.tearDown()

    def copy(self,**changes):
        args=dict(actor_id=1,record_id=15,submission_id=2,source_message_id=3,root=self.fixture.root,scanner=self.fixture.scanner)
        args.update(changes)
        with self.fixture.factory() as db:return bridge.archive_transport_original(db,**args)

    def lookup(self,**changes):
        args=dict(actor_id=1,record_id=15,submission_id=2,source_message_id=3)
        args.update(changes)
        with self.fixture.factory() as db:return bridge.lookup_transport_original(db,**args)

    def execute(self,sql,**params):
        with self.fixture.engine.begin() as db:db.execute(text(sql),params)

    def reject(self,status,**changes):
        with self.assertRaises(HTTPException) as caught:self.copy(**changes)
        self.assertEqual(status,caught.exception.status_code)
        self.assertTrue(all(n==0 for n in self.fixture.counts().values()))

    def source_snapshot(self):
        with self.fixture.engine.connect() as db:
            return {name:[dict(row) for row in db.execute(text('SELECT * FROM '+name+' ORDER BY id')).mappings()] for name in ('records','record_datasets','record_submissions','order_submissions','order_submission_messages')}

    def test_exact_nack_copy_preserves_source_and_original_metadata(self):
        before=self.source_snapshot();result=self.copy()
        self.assertEqual(dict(record_id=15,submission_id=2,source_message_id=3,archive_message_id=1,sha256=self.sha,replayed=False,environment='TEST',provenance='server_bound_transport_copy'),result)
        self.assertEqual(before,self.source_snapshot())
        self.assertEqual(self.data,self.path.read_bytes())
        with self.fixture.factory() as db:
            summary=json.loads(db.execute(text('SELECT summary_json FROM customs_messages')).scalar_one())
            self.assertEqual('transport_copy',summary['original_source'])
            proof=summary['verified_source']
            self.assertEqual(('TEST','inbound','NACK','TEST-REMOTE-1'),(proof['environment'],proof['original_direction'],proof['original_message_type'],proof['remote_message_id']))
            self.assertEqual('2026-10-20T15:35:15+00:00',proof['original_created_at'])
            self.assertNotIn('payload_path',proof)
        self.assertEqual(1,self.fixture.scanner.calls)

    def test_get_never_registers_scans_or_mutates_and_retry_never_duplicates(self):
        before=self.source_snapshot()
        self.assertIsNone(self.lookup());self.assertEqual(0,self.fixture.scanner.calls)
        self.assertTrue(all(n==0 for n in self.fixture.counts().values()))
        result=self.copy();counts=self.fixture.counts()
        self.assertTrue(self.lookup()['replayed'])
        self.assertEqual(counts,self.fixture.counts())
        replay=self.copy(actor_id=2)
        self.assertTrue(replay['replayed']);self.assertEqual(result['archive_message_id'],replay['archive_message_id'])
        self.assertEqual(counts,self.fixture.counts());self.assertEqual(1,self.fixture.scanner.calls)
        self.assertEqual(before,self.source_snapshot())

    def test_cross_client_nonstaff_and_wrong_exact_ids_rejected(self):
        for change,status in [({'actor_id':4},404),({'actor_id':3},403),({'actor_id':5},403),({'record_id':13},404),({'submission_id':51},404),({'source_message_id':61},404),({'record_id':True},422)]:
            with self.subTest(change=change):self.reject(status,**change)

    def test_outbound_and_unbound_message_never_archived_by_hash(self):
        for sql,restore in (("UPDATE order_submission_messages SET direction='outbound'","UPDATE order_submission_messages SET direction='inbound'"), ("UPDATE order_submission_messages SET order_submission_id=999","UPDATE order_submission_messages SET order_submission_id=2"), ("UPDATE order_submissions SET order_id=123","UPDATE order_submissions SET order_id=NULL"), ("UPDATE record_datasets SET record_id=13","UPDATE record_datasets SET record_id=15")):
            with self.subTest(sql=sql):
                self.execute(sql)
                with self.assertRaises(HTTPException):self.copy()
                self.execute(restore)
        self.assertEqual(0,self.fixture.scanner.calls)

    def test_binding_scope_hash_environment_and_dataset_tampering_blocked(self):
        for changes in [dict(environment='prod'),dict(client_id=2),dict(xml_sha256='2'*64),dict(source_binding=dict(record_id=13,dataset_id=14,actor_user_id=1))]:
            binding={**self.binding,**changes};sha=hashlib.sha256(json.dumps(binding,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
            self.execute('UPDATE order_submissions SET last_result_json=:state',state=json.dumps({bridge.SCOPE:dict(binding=binding,binding_sha256=sha)}))
            self.execute('UPDATE order_submission_messages SET summary_json=:summary',summary=json.dumps(dict(scope=bridge.SCOPE,binding_sha256=sha)))
            self.reject(409)

    def test_source_sha_size_path_and_correlation_are_checked(self):
        cases=[('payload_sha256','2'*64,409),('payload_size_bytes',len(self.data)+1,409),('payload_path','/other/3.xml',409),('payload_path','storage/runtime/submissions/messages/2/61.xml',409),('message_type','IE515',409),('remote_message_id',None,409)]
        with self.fixture.engine.connect() as db:original=dict(db.execute(text('SELECT * FROM order_submission_messages')).mappings().one())
        for field,value,status in cases:
            with self.subTest(field=field):
                self.execute('UPDATE order_submission_messages SET '+field+'=:value',value=value)
                self.reject(status)
                self.execute('UPDATE order_submission_messages SET '+field+'=:value',value=original[field])

    def test_changed_source_during_scan_rolls_back_archive(self):
        def changed(data):self.path.write_bytes(b'X'*len(data))
        self.fixture.scanner.action=changed
        self.reject(409)

    def test_audit_failure_keeps_source_untouched_and_db_unpublished(self):
        before=self.source_snapshot()
        with patch.object(ingest,'log_event',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.copy()
        self.assertTrue(all(n==0 for n in self.fixture.counts().values()))
        self.assertEqual(before,self.source_snapshot())

    def test_lookup_rejects_changed_receipt_or_archive_content(self):
        self.copy()
        with self.fixture.engine.connect() as db:options=json.loads(db.execute(text('SELECT upload_options FROM document_ingests')).scalar_one())
        options['archive_registration']['verified_source']['submission_id']=999
        self.execute('UPDATE document_ingests SET upload_options=:value',value=json.dumps(options))
        with self.assertRaises(HTTPException) as caught:self.lookup()
        self.assertEqual(409,caught.exception.status_code)
        self.assertEqual(1,self.fixture.scanner.calls)

    def test_stable_source_identity_detects_changed_metadata_on_retry(self):
        self.copy()
        self.execute("UPDATE order_submission_messages SET remote_message_id='OTHER-ID'")
        with self.assertRaises(HTTPException) as caught:self.copy()
        self.assertEqual(409,caught.exception.status_code)
        self.assertEqual({name:1 for name in self.fixture.counts()},self.fixture.counts())

    def test_database_identity_required_no_nonpostgres_automatic_fallback(self):
        self.patches[-1].stop()
        with self.assertRaises(HTTPException) as caught:self.copy()
        self.assertEqual(503,caught.exception.status_code)

    def test_private_receipt_without_callback_cannot_claim_verified_source(self):
        with self.fixture.factory() as db:
            with self.assertRaises(HTTPException) as caught:
                ingest.register_archive_original(db,actor_id=1,record_id=15,direction='incoming',message_type='NACK',source_identity='fake',filename='fake.xml',data=self.data,root=self.fixture.root,_verified_source_receipt={'source_kind':'transport_copy'})
            self.assertEqual(422,caught.exception.status_code)


if __name__=='__main__':unittest.main()
