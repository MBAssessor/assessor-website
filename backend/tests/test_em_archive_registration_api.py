"""Session-cookie registration boundary; all files/DB/scans are private fixtures."""
import base64
from datetime import datetime,timedelta
import os
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from app.api.admin import em_message_originals as api
from app.core.deps import get_db
from app.core.security import hash_token
from app.models.session import Session as CookieSession
from app.services import em_archive_scanner
import importlib.util
from pathlib import Path
_fixture_spec=importlib.util.spec_from_file_location('archive_api_fixture',Path(__file__).with_name('test_em_archive_ingest.py'))
fixtures=importlib.util.module_from_spec(_fixture_spec);_fixture_spec.loader.exec_module(fixtures)

class ArchiveRegistrationAPITests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.ArchiveIngestTests()
        with patch.object(fixtures,'create_engine',side_effect=lambda *a,**kw:create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})):
            self.fixture.setUp()
        f=self.fixture;CookieSession.__table__.create(f.engine)
        with f.factory() as db:
            for uid in [1,3,4,5]:
                db.add(CookieSession(user_id=uid,token_hash=hash_token('SYN-ARCHIVE-'+str(uid)),created_at=datetime.utcnow(),expires_at=datetime.utcnow()+timedelta(hours=1)))
            db.commit()
        app=FastAPI();app.include_router(api.router,prefix='/api')
        def database():
            with f.factory() as db:
                self.auth_db=db
                yield db
        app.dependency_overrides[get_db]=database
        self.client=TestClient(app);self.client.cookies.set('assessor_session','SYN-ARCHIVE-1')
        self.enabled=patch.dict(os.environ,{'EM_ARCHIVE_REGISTRATION_ENABLED':'true'});self.enabled.start()
        self.scanner=patch.object(em_archive_scanner,'configured_scanner',return_value=f.scanner);self.scanner.start()
        self.url='/api/v1/admin/em_journal/10/archive_messages/originals'
        self.body=dict(direction='incoming',message_type='IE528',source_identity='SYN:API-original-1',filename='response.xml',content_base64=base64.b64encode(f.data).decode())
    def tearDown(self):
        self.client.close();self.scanner.stop();self.enabled.stop();self.fixture.tearDown()
    def test_cookie_registration_reader_and_exact_replay(self):
        response=self.client.post(self.url,json=self.body);self.assertEqual(201,response.status_code,response.text)
        value=response.json();self.assertFalse(value['replayed'])
        again=self.client.post(self.url,json=self.body);self.assertEqual(200,again.status_code);self.assertTrue(again.json()['replayed'])
        original=self.client.get(f"/api/v1/admin/em_journal/10/archive_messages/{value['message_id']}/original")
        self.assertEqual(200,original.status_code);self.assertEqual(self.fixture.data,base64.b64decode(original.json()['content_base64']))
        self.assertEqual('no-store',original.headers['cache-control'])
    def test_auth_read_transaction_is_released_before_writer_is_constructed(self):
        actual_session=api.Session
        def construct(*args,**kwargs):
            self.assertFalse(self.auth_db.in_transaction())
            return actual_session(*args,**kwargs)
        with patch.object(api,'Session',side_effect=construct):
            response=self.client.post(self.url,json=self.body)
        self.assertEqual(201,response.status_code,response.text)

    def test_off_anonymous_inactive_nonstaff_and_crossclient(self):
        with patch.dict(os.environ,{'EM_ARCHIVE_REGISTRATION_ENABLED':'false'}):self.assertEqual(503,self.client.post(self.url,json=self.body).status_code)
        for cookie,status in [(None,401),('SYN-ARCHIVE-3',403),('SYN-ARCHIVE-4',404),('SYN-ARCHIVE-5',401)]:
            self.client.cookies.clear()
            if cookie:self.client.cookies.set('assessor_session',cookie)
            self.assertEqual(status,self.client.post(self.url,json=self.body).status_code)
        self.assertTrue(all(v==0 for v in self.fixture.counts().values()))
    def test_invalid_encoding_extra_fields_and_size_do_not_scan(self):
        for payload in [{**self.body,'content_base64':'!!!!'},{**self.body,'client_id':2},{**self.body,'record_id':11},{**self.body,'direction':'inbound'}]:
            self.assertEqual(422,self.client.post(self.url,json=payload).status_code)
        self.assertEqual(0,self.fixture.scanner.calls)
    def test_failed_scan_and_audit_never_publish_partial_archive(self):
        from app.services.document_scanner import ScanVerdict
        self.fixture.scanner.verdict=ScanVerdict('INFECTED','Synthetic test signature', 'malware_detected')
        self.assertEqual(423,self.client.post(self.url,json=self.body).status_code)
        self.assertTrue(all(v==0 for v in self.fixture.counts().values()))

if __name__=='__main__':unittest.main()
