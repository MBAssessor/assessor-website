"""Synthetic, explicitly opted-in private PG13 tests; no production connection."""
import concurrent.futures
from datetime import datetime
from email.message import EmailMessage
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from app.ops import legacy_inbound_original as m
from app.services.document_scanner import ScanVerdict


@unittest.skipUnless(os.environ.get('LEGACY_ORIGINAL_PRIVATE_SOCKET'), 'private PG13 opt-in required')
class LegacyOriginalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        socket = Path(os.environ['LEGACY_ORIGINAL_PRIVATE_SOCKET']).resolve()
        assert socket.parent.parent == Path('/home/assessor-test')
        assert socket.parent.name.startswith('legacy-original-')
        assert (socket.parent / '.private-test-cluster').read_text() == 'legacy-original-fixture-only'
        cls.engine = create_engine(URL.create('postgresql+psycopg2', username='postgres', database='postgres',
            query={'host': str(socket), 'port': os.environ['LEGACY_ORIGINAL_PRIVATE_PORT']}))
        with cls.engine.connect() as c:
            assert 130000 <= c.exec_driver_sql("SELECT current_setting('server_version_num')::int").scalar() < 140000
        cls.factory = sessionmaker(cls.engine)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='legacy-original-case-', dir='/home/assessor-test')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.storage = self.root / 'storage'; self.storage.mkdir(mode=0o700)
        msg = EmailMessage(); msg['From'] = 'Synthetic Sender <fixture@example.invalid>'
        msg['Subject'] = 'Synthetic test'; msg['Date'] = 'Sun, 25 Oct 2026 10:00:00 +0000'
        msg.set_content('Synthetic body only.')
        msg.add_attachment(b'synthetic attachment', maintype='application', subtype='octet-stream', filename='fixture.bin')
        self.raw = msg.as_bytes(); self.source = self.root / 'old.eml'; self.source.write_bytes(self.raw)
        sha = hashlib.sha256(b'synthetic attachment').hexdigest()
        with self.engine.begin() as c:
            for table in ('audit_log','draft_documents','inbound_message_attachments','order_drafts','inbound_messages','orders'):
                c.exec_driver_sql('DROP TABLE IF EXISTS ' + table)
            c.exec_driver_sql('CREATE TABLE orders(id INT PRIMARY KEY, client_id INT)')
            c.exec_driver_sql('CREATE TABLE inbound_messages(id INT PRIMARY KEY,client_id INT,order_id INT,subject TEXT,from_email TEXT,received_at TIMESTAMP,raw_storage_path TEXT,status TEXT)')
            c.exec_driver_sql('CREATE TABLE order_drafts(id INT PRIMARY KEY,order_id INT,source_inbound_message_id INT,status TEXT)')
            c.exec_driver_sql('CREATE TABLE inbound_message_attachments(id INT PRIMARY KEY,inbound_message_id INT,filename TEXT,content_type TEXT,size INT,sha256 TEXT,storage_path TEXT)')
            c.exec_driver_sql('CREATE TABLE draft_documents(id INT PRIMARY KEY,order_draft_id INT,inbound_message_attachment_id INT,filename TEXT,mime TEXT,size_bytes INT,sha256 TEXT,storage_key TEXT)')
            c.exec_driver_sql('CREATE TABLE audit_log(id SERIAL PRIMARY KEY,ts_utc TIMESTAMP NOT NULL,client_id INT,user_id INT,event_type VARCHAR(100),ip VARCHAR(64),user_agent VARCHAR(512),meta_json TEXT)')
            c.exec_driver_sql('INSERT INTO orders VALUES(17,1)')
            c.execute(text('INSERT INTO inbound_messages VALUES(9,1,17,:subject,:sender,:date,:path,\'new\')'),
                      {'subject':msg['Subject'],'sender':msg['From'],'date':datetime(2026,10,25,10),'path':str(self.source)})
            c.exec_driver_sql("INSERT INTO order_drafts VALUES(18,17,9,'draft')")
            c.execute(text("INSERT INTO inbound_message_attachments VALUES(1,9,'fixture.bin','application/octet-stream',20,:sha,'attachment-key')"), {'sha':sha})
            c.execute(text("INSERT INTO draft_documents VALUES(1,18,1,'fixture.bin','application/octet-stream',20,:sha,'attachment-key')"), {'sha':sha})
        st = self.source.stat(); dst = self.storage.stat()
        self.binding = {'inbound_id':9,'draft_id':18,'order_id':17,'client_id':1,'source_path':str(self.source), 'date_binding_mode':'utc_naive',
            'source_sha256':hashlib.sha256(self.raw).hexdigest(), 'source_bytes':st.st_size,
            'source_dev':st.st_dev,'source_inode':st.st_ino,'source_uid':st.st_uid,'source_gid':st.st_gid,
            'source_mode':st.st_mode & 0o777,'source_mtime_ns':st.st_mtime_ns,'source_ctime_ns':st.st_ctime_ns,
            'runtime_uid':os.getuid(),'runtime_gid':os.getgid(),'current_storage':str(self.storage),
            'storage_binding':{'device':dst.st_dev,'inode':dst.st_ino}}
        with self.factory() as db:
            values = m._rows(db, self.binding)
        for value,key in zip(values, ('inbound_row_sha256','draft_row_sha256','attachment_rows_sha256','draft_links_sha256')):
            self.binding[key] = m.fingerprint(value)
        self.operation = str(uuid.uuid4()); self.events = {}; self.intent = None
        self.scanner = type('Scanner', (), {'scan':lambda _,data:ScanVerdict('CLEAN')})()

    def journal(self, stage, intent):
        if self.intent is not None:
            self.assertEqual(intent, self.intent)
        self.intent = intent.copy(); previous = 'prepared' in self.events
        self.events[stage] = intent.copy()
        return {'prepared':previous}

    def apply(self):
        with self.factory() as db:
            return m.relocate_original(db,self.binding,operation_id=self.operation,actor='synthetic-test',reason='synthetic fixture only',
                scanner=self.scanner,journal=self.journal,session_factory=self.factory)

    def assert_original_pointer(self):
        with self.engine.connect() as c:
            self.assertEqual(c.exec_driver_sql('SELECT raw_storage_path FROM inbound_messages WHERE id=9').scalar(),str(self.source))
            self.assertEqual(c.exec_driver_sql('SELECT count(*) FROM audit_log').scalar(),0)

    def test_copy_audit_and_exact_retry(self):
        self.assertFalse(self.apply()['replayed']); self.assertTrue(self.apply()['replayed'])
        self.assertEqual(self.source.read_bytes(), self.raw)
        target = self.storage/'imap'/'legacy-originals'/self.operation/'original.eml'
        self.assertEqual(target.read_bytes(),self.raw); self.assertEqual(target.stat().st_mode & 0o777,0o600)
        self.assertEqual(target.parent.stat().st_mode & 0o777,0o700)
        with self.engine.connect() as c:
            self.assertEqual(c.exec_driver_sql('SELECT count(*) FROM audit_log').scalar(),1)

    def test_scanner_failure(self):
        self.scanner.scan = lambda _: ScanVerdict('FAILED')
        with self.assertRaisesRegex(m.RelocationError,'scanner_not_clean'): self.apply()
        self.assert_original_pointer(); self.assertFalse((self.storage/'imap').exists())

    def test_source_changed_after_scan(self):
        def scan(_): self.source.write_bytes(b'changed'); return ScanVerdict('CLEAN')
        self.scanner.scan = scan
        with self.assertRaisesRegex(m.RelocationError,'source_metadata'): self.apply()
        self.assert_original_pointer()

    def test_foreign_client(self):
        with self.engine.begin() as c: c.exec_driver_sql('UPDATE orders SET client_id=2')
        with self.assertRaisesRegex(m.RelocationError,'client_order_binding'): self.apply()
        self.assert_original_pointer()

    def test_pinned_sha(self):
        self.binding['source_sha256'] = '0'*64
        with self.assertRaisesRegex(m.RelocationError,'source_sha256'): self.apply()
        self.assert_original_pointer()

    def test_symlink_parent(self):
        alias = self.root/'alias'; alias.symlink_to(self.root, target_is_directory=True)
        self.binding['source_path'] = str(alias/'old.eml')
        # Rebind DB path/pin so the descriptor walker, not the earlier pin, rejects.
        with self.engine.begin() as c: c.execute(text('UPDATE inbound_messages SET raw_storage_path=:p'),{'p':self.binding['source_path']})
        with self.factory() as db: self.binding['inbound_row_sha256'] = m.fingerprint(m._rows(db,self.binding)[0])
        with self.assertRaises(OSError): self.apply()
        with self.engine.connect() as c: self.assertEqual(c.exec_driver_sql('SELECT count(*) FROM audit_log').scalar(),0)

    def test_fsync_failure(self):
        with patch.object(m.os,'fsync',side_effect=OSError('synthetic fsync failure')):
            with self.assertRaises(OSError): self.apply()
        self.assert_original_pointer()

    def test_audit_failure_keeps_private_copy(self):
        with patch.object(m.audit,'log_event_system',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError): self.apply()
        self.assert_original_pointer(); self.assertIn('reconcile',self.events)
        self.assertEqual((self.storage/'imap'/'legacy-originals'/self.operation/'original.eml').read_bytes(),self.raw)
        self.assertFalse(self.apply()['replayed'])

    def test_lost_commit_ack(self):
        normal = m.audit.log_event_system
        def lost(*args,**kwargs): normal(*args,**kwargs); raise OSError('synthetic lost ack')
        with patch.object(m.audit,'log_event_system',side_effect=lost):
            self.assertEqual(self.apply()['state'],'DB_COMMITTED')
        self.assertTrue(self.apply()['replayed'])

    def test_concurrent_same_uuid_one_audit(self):
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _:self.apply(),range(2)))
        self.assertEqual(sorted(x['replayed'] for x in results),[False,True])
        with self.engine.connect() as c: self.assertEqual(c.exec_driver_sql('SELECT count(*) FROM audit_log').scalar(),1)

    def test_changed_intent_rejected(self):
        self.apply()
        self.binding['source_sha256'] = '0'*64
        with self.assertRaises(AssertionError): self.apply()

    def test_mime_identity_rejects_forged_attachment(self):
        with self.engine.begin() as c: c.exec_driver_sql("UPDATE inbound_message_attachments SET sha256=repeat('0',64)")
        with self.factory() as db: self.binding['attachment_rows_sha256'] = m.fingerprint(m._rows(db,self.binding)[2])
        with self.assertRaisesRegex(m.RelocationError,'mime_attachment_identity'): self.apply()
        self.assert_original_pointer()

    def test_committed_missing_copy_never_recreated(self):
        self.apply()
        target = self.storage/'imap'/'legacy-originals'/self.operation/'original.eml'
        target.unlink()  # synthetic fixture only
        with self.assertRaises(FileNotFoundError): self.apply()
        self.assertFalse(target.exists())

    def test_journal_failure_before_commit(self):
        normal = self.journal
        def failed(stage,intent):
            if stage == 'prepared': raise OSError('synthetic journal failure')
            return normal(stage,intent)
        self.journal = failed
        with self.assertRaises(OSError): self.apply()
        self.assert_original_pointer()

    def test_full_row_pin_failure(self):
        with self.engine.begin() as c: c.exec_driver_sql("UPDATE order_drafts SET status='changed'")
        with self.assertRaisesRegex(m.RelocationError,'pinned_rows_changed'): self.apply()
        self.assert_original_pointer()

    def test_active_session_rejected(self):
        with self.factory() as db:
            db.execute(text('SELECT 1'))
            with self.assertRaisesRegex(m.RelocationError,'clean_session_required'):
                m.relocate_original(db,self.binding,operation_id=self.operation,actor='test',reason='test',
                    scanner=self.scanner,journal=self.journal,session_factory=self.factory)
        self.assert_original_pointer()

    def test_mixed_pointer_audit_rejected(self):
        self.apply()
        with self.engine.begin() as c: c.execute(text('UPDATE inbound_messages SET raw_storage_path=:p'),{'p':str(self.source)})
        with self.assertRaisesRegex(m.RelocationError,'mixed_audit_pointer'): self.apply()

    def test_encoded_subject_and_timezone_identity(self):
        raw = (b'From: Fixture <fixture@example.invalid>\r\n'
               b'Subject: =?utf-8?q?Testas_=C4=85?=\r\n'
               b'Date: Sun, 25 Oct 2026 12:00:00 +0200\r\n\r\nSynthetic body')
        inbound = {'subject':'=?utf-8?q?Testas_=C4=85?=', 'from_email':'Fixture <fixture@example.invalid>',
                   'received_at':datetime(2026,10,25,10)}
        m._identity(raw,inbound,[],[],date_binding_mode='utc_naive')
        inbound['subject'] = 'Testas ą'
        with self.assertRaisesRegex(m.RelocationError,'message_headers'): m._identity(raw,inbound,[],[],date_binding_mode='utc_naive')

    def test_date_explicit_utc_mode(self):
        result = self.apply()
        self.assertEqual(result['state'],'DB_COMMITTED')
        self.assertEqual(self.intent['date_binding_mode'],'utc_naive')
        with self.engine.connect() as c:
            self.assertEqual(c.exec_driver_sql('SELECT received_at FROM inbound_messages').scalar(),datetime(2026,10,25,10))

    def _date_fixture(self):
        raw = (b'From: Fixture <fixture@example.invalid>\r\nSubject: Test\r\n'
               b'Date: Sun, 25 Oct 2026 12:00:00 +0200\r\n\r\nSynthetic body')
        return raw, {'subject':'Test','from_email':'Fixture <fixture@example.invalid>','received_at':datetime(2026,10,25,12)}

    def test_date_explicit_legacy_wall_clock_mode(self):
        raw,inbound = self._date_fixture()
        m._identity(raw,inbound,[],[],date_binding_mode='legacy_header_wall_clock')
        # Exercise the divergent +0200 wall clock value through the real DB
        # transaction and normal audit, preserving the pinned 12:00 DB value.
        self.source.write_bytes(raw); self.raw = raw
        st = self.source.stat()
        self.binding.update(source_sha256=hashlib.sha256(raw).hexdigest(),source_bytes=st.st_size,
                            source_mtime_ns=st.st_mtime_ns,source_ctime_ns=st.st_ctime_ns)
        with self.engine.begin() as c:
            c.exec_driver_sql('DELETE FROM draft_documents')
            c.exec_driver_sql('DELETE FROM inbound_message_attachments')
            c.execute(text('UPDATE inbound_messages SET subject=:subject,from_email=:from_email,received_at=:received_at'),inbound)
        with self.factory() as db:
            values = m._rows(db,self.binding)
        for value,key in zip(values, ('inbound_row_sha256','draft_row_sha256','attachment_rows_sha256','draft_links_sha256')):
            self.binding[key] = m.fingerprint(value)
        self.binding['date_binding_mode'] = 'legacy_header_wall_clock'
        self.assertEqual(self.apply()['state'],'DB_COMMITTED')
        self.assertEqual(self.intent['date_binding_mode'],'legacy_header_wall_clock')
        with self.engine.connect() as c:
            self.assertEqual(c.exec_driver_sql('SELECT received_at FROM inbound_messages').scalar(),datetime(2026,10,25,12))

    def test_date_missing_unknown_and_replay_changed_mode(self):
        for mode in (None,'unknown','UTC',''):
            self.binding['date_binding_mode'] = mode
            with self.assertRaisesRegex(m.RelocationError,'date_binding_mode'): self.apply()
        self.assert_original_pointer()
        self.binding['date_binding_mode']='utc_naive'; self.apply()
        self.binding['date_binding_mode']='legacy_header_wall_clock'
        with self.assertRaises(AssertionError): self.apply()

    def test_date_wrong_mode_and_changed_date_fail_closed(self):
        raw,inbound = self._date_fixture()
        with self.assertRaisesRegex(m.RelocationError,'message_date'):
            m._identity(raw,inbound,[],[],date_binding_mode='utc_naive')
        inbound['received_at']=datetime(2026,10,25,10)
        with self.assertRaisesRegex(m.RelocationError,'message_date'):
            m._identity(raw,inbound,[],[],date_binding_mode='legacy_header_wall_clock')
        inbound['received_at']=datetime(2026,10,25,11)
        for mode in ('utc_naive','legacy_header_wall_clock'):
            with self.assertRaisesRegex(m.RelocationError,'message_date'):
                m._identity(raw,inbound,[],[],date_binding_mode=mode)

    def test_date_ambiguous_invalid_or_naive_headers_rejected(self):
        raw,inbound = self._date_fixture()
        cases = [
            (raw.replace(b'Date: ',b'Date: Sun, 25 Oct 2026 12:00:00 +0200\r\nDate: ',1),'message_header_cardinality'),
            (raw.replace(b'Sun, 25 Oct 2026 12:00:00 +0200',b'invalid date'),'message_date_invalid'),
            (raw.replace(b'Sun, 25 Oct 2026 12:00:00 +0200',b'Sun, 25 Oct 2026 12:00:00 -0000'),'message_date_timezone'),
            (raw.replace(b'Subject: ',b'Subject: Test\r\nSubject: ',1),'message_header_cardinality'),
            (raw.replace(b'From: ',b'From: Fixture <fixture@example.invalid>\r\nFrom: ',1),'message_header_cardinality')]
        for altered,code in cases:
            with self.assertRaisesRegex(m.RelocationError,code):
                m._identity(altered,inbound,[],[],date_binding_mode='legacy_header_wall_clock')

    def _legacy_draft_metadata(self, expression='size_bytes=NULL,sha256=NULL,storage_key=NULL'):
        with self.engine.begin() as c:
            c.exec_driver_sql('UPDATE draft_documents SET ' + expression)
        with self.factory() as db:
            self.binding['draft_links_sha256'] = m.fingerprint(m._rows(db,self.binding)[3])

    def test_legacy_draft_null_metadata_preserved(self):
        self._legacy_draft_metadata()
        before = self.binding['draft_links_sha256']
        self.binding['draft_attachment_binding_mode'] = 'legacy_null_optional_metadata'
        self.assertEqual(self.apply()['state'],'DB_COMMITTED')
        self.assertEqual(self.intent['draft_attachment_binding_mode'],'legacy_null_optional_metadata')
        with self.factory() as db:
            links = m._rows(db,self.binding)[3]
            self.assertEqual(m.fingerprint(links),before)
            self.assertEqual((links[0]['size_bytes'],links[0]['sha256'],links[0]['storage_key']),(None,None,None))

    def test_strict_draft_null_metadata_rejected(self):
        self._legacy_draft_metadata()
        with self.assertRaisesRegex(m.RelocationError,'draft_attachment_metadata'): self.apply()
        self.assert_original_pointer()

    def test_legacy_draft_partial_null_metadata_rejected(self):
        self._legacy_draft_metadata('size_bytes=20,sha256=NULL,storage_key=NULL')
        self.binding['draft_attachment_binding_mode'] = 'legacy_null_optional_metadata'
        with self.assertRaisesRegex(m.RelocationError,'draft_attachment_metadata'): self.apply()
        self.assert_original_pointer()

    def test_legacy_draft_nonnull_contradiction_rejected(self):
        self._legacy_draft_metadata("size_bytes=21,sha256=repeat('0',64),storage_key='foreign'")
        self.binding['draft_attachment_binding_mode'] = 'legacy_null_optional_metadata'
        with self.assertRaisesRegex(m.RelocationError,'draft_attachment_metadata'): self.apply()
        self.assert_original_pointer()
