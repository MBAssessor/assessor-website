"""Actual 0200 DDL and canonical transactions in an isolated synthetic PG13 schema."""
import ast
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
import threading
from uuid import uuid4
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text

import test_attachment_packages as fixtures
from test_records_api import _request
from app.core.deps import get_current_user, get_db
from app.domain.declarations import working_copies as wc
from app.api.v1.endpoints import record_templates as canonical
from app.api.v1.endpoints.record_working_copies import router
from app.services.customs_forms import profile, blank

BACKEND = Path(__file__).parents[1]
MIGRATIONS = BACKEND / 'app/db/migrations/postgresql'


class WorkingCopiesPGTests(unittest.TestCase):
    def setUp(self):
        if not os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            raise RuntimeError('Private PG13 DOCUMENT_PIPELINE_TEST_PG_DSN is mandatory; no SQLite fallback')
        self.fx = fixtures.AttachmentPackageTests(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.sessions = self.fx.sessions
        self.user = SimpleNamespace(id=1, client_id=1, is_active=True, role=SimpleNamespace(name='admin'))
        self.other = SimpleNamespace(id=2, client_id=2, is_active=True, role=SimpleNamespace(name='admin'))
        self.key = uuid4()
        # Reuse established synthetic canonical Records column fixtures, not
        # production DDL/data. Only PG spelling differs from its SQLite fixture.
        source = ast.parse((BACKEND/'tests/test_records_api.py').read_text(encoding='utf-8'))
        tables = {'records', 'record_datasets', 'lrn_sequences'}
        with self.fx.engine.begin() as conn:
            for node in ast.walk(source):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    sql = node.value.strip()
                    match = re.match(r'CREATE TABLE (\w+)\s*\(', sql)
                    if match and match[1] in tables:
                        sql = sql.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'SERIAL PRIMARY KEY').replace('DATETIME', 'TIMESTAMP')
                        conn.execute(text(sql))
            conn.execute(text('CREATE TABLE order_submissions(id SERIAL PRIMARY KEY,lrn TEXT)'))
            # Read-only sentinel for the actual Linux draft response's optional
            # XML descriptor. The XML writer boundary is separately mocked;
            # canonical Records/dataset/audit writes remain real PostgreSQL.
            conn.execute(text('CREATE TABLE record_dataset_xml_artifacts(dataset_id integer PRIMARY KEY)'))
            for name in ('0187_records_links.sql', '0188_record_template_copies.sql'):
                for sql in (BACKEND/'app/db/migrations'/name).read_text().split(';'):
                    if sql.strip() not in {'', 'BEGIN', 'COMMIT'}: conn.execute(text(sql))
            conn.exec_driver_sql("DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='wa_working_copy_runtime_test') THEN CREATE ROLE wa_working_copy_runtime_test NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; END IF; END $$")
        self.migrate()
        self.tree = blank(profile('ex-ie515-3.10')['tree'])
        # The actual Linux canonical writer may persist XML. Its boundary is
        # stubbed only for these synthetic incomplete forms, not transaction I/O.
        self.enterContext(patch.object(canonical, 'persist_for_save', return_value={'status': 'synthetic-not-generated'}, create=True))

    def migrate(self, rollback=False):
        name='0200_record_working_copies__rollback.sql' if rollback else '0200_record_working_copies.sql'
        with self.fx.engine.connect() as conn:
            conn.exec_driver_sql("SET assessor.working_copy.runtime_role='wa_working_copy_runtime_test'")
            conn.commit()
            conn.exec_driver_sql((MIGRATIONS/name).read_text(), execution_options={'no_parameters': True})
            conn.commit()

    def payload(self, **updates):
        body={'request_id':str(uuid4()),'expected_actor_id':self.user.id,'expected_revision':0,'profile_id':'ex-ie515-3.10','mode':'new',
              'content':{'declaration':deepcopy(self.tree),'editor_metadata':{},'xml_sender_role':None,'reason':'Synthetic staff form'},
              'editor_state':{'date_drafts':{}}}
        body.update(updates); return body

    def put(self, body=None, key=None, user=None):
        with self.sessions() as db:
            try:return wc.put_copy(db,key or self.key,user or self.user,body or self.payload(expected_actor_id=(user or self.user).id),_request())
            except Exception: db.rollback(); raise

    def inspect(self):
        with self.sessions() as db:return wc.inspect_copy(db,self.key,self.user)

    def save(self, state=None, body=None):
        state=state or self.inspect()
        body=body or {'request_id':str(uuid4()),'expected_actor_id':self.user.id,'expected_revision':state['revision'],'expected_payload_sha256':state['payload_sha256']}
        with self.sessions() as db:
            try:return wc.archive_copy(db,self.key,self.user,body,_request())
            except Exception:db.rollback();raise

    def counts(self):
        with self.sessions() as db:
            return {table:db.execute(text('SELECT count(*) FROM '+table)).scalar_one() for table in ('records','record_datasets','record_template_copies','lrn_sequences','order_submissions','record_dataset_xml_artifacts')}

    def assert_code(self,code,fn):
        with self.assertRaises(HTTPException) as caught:fn()
        self.assertEqual(caught.exception.detail,code)

    def test_autosave_does_not_create_archive_identity_xml_or_versions(self):
        before=self.counts();result=self.put();self.assertEqual(result['revision'],1)
        self.assertEqual(self.counts(),before)
        self.assertEqual(self.counts()['record_dataset_xml_artifacts'],0)
        current=self.inspect();self.assertTrue(current['can_restore']);self.assertEqual(current['content']['declaration'],self.tree)
        self.assertFalse(canonical.persist_for_save.called)

    def test_same_body_no_revision_growth_and_exact_uuid_replay(self):
        body=self.payload();first=self.put(body);again=self.put(body)
        self.assertTrue(again['replayed']);self.assertEqual(again['revision'],first['revision'])
        body2=deepcopy(body);body2.update(request_id=str(uuid4()),expected_revision=1)
        self.assertEqual(self.put(body2)['revision'],1)
        changed=deepcopy(body);changed['content']['reason']='Different intent'
        self.assert_code('working_copy_request_reused',lambda:self.put(changed))

    def test_only_one_current_copy_even_if_another_browser_uses_new_uuid(self):
        self.put();self.assert_code('existing_working_copy',lambda:self.put(key=uuid4()))
        with self.sessions() as db:
            result=wc.list_copies(db,self.user,'ex-ie515-3.10','new')
            self.assertEqual(len(result['items']),1);self.assertNotIn('content',result['items'][0]);self.assertFalse(result['has_more'])

    def test_owner_and_client_isolation(self):
        self.put()
        with self.sessions() as db:
            self.assert_code('working_copy_not_found',lambda:wc.inspect_copy(db,self.key,self.other))
        self.assert_code('working_copy_not_found',lambda:self.put(user=self.other))

    def test_partial_date_is_private_working_state_and_never_archived(self):
        body=self.payload();key=json.dumps([None,body['profile_id'],1,1,'principal_date',False])
        body['editor_state']['date_drafts'][key]={'base':'','value':'2026-1','error':'Incomplete date'}
        self.put(body);self.assert_code('working_copy_partial_dates',lambda:self.save())
        self.assertEqual(self.counts()['records'],0)
        body['request_id']=str(uuid4());body['expected_revision']=1
        body['editor_state']['date_drafts']={key.replace(', 1, 1,',', 1, 2,'):{'base':'','value':'2026-1','error':'Incomplete'}}
        self.assert_code('working_copy_date_draft_owner_invalid',lambda:self.put(body))

    def test_cas_and_two_concurrent_writers(self):
        self.put();barrier=threading.Barrier(2);results=[]
        def write(n):
            body=self.payload(expected_revision=1);body['content']['reason']='Concurrent '+str(n)
            barrier.wait()
            try:results.append(self.put(body)['revision'])
            except HTTPException as exc:results.append(exc.detail)
        threads=[threading.Thread(target=write,args=(n,)) for n in range(2)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(20);self.assertFalse(thread.is_alive())
        self.assertCountEqual(results,[2,'working_copy_revision_changed'])

    def test_failed_autosave_audit_rolls_back_payload_and_receipt(self):
        body=self.payload()
        with patch.object(wc,'log_event',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.put(body)
        with self.sessions() as db:
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_working_copies')).scalar_one(),0)
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_working_copy_receipts')).scalar_one(),0)

    def test_archive_exactly_once_even_after_ack_loss(self):
        state=self.put();body={'request_id':str(uuid4()),'expected_actor_id':self.user.id,'expected_revision':state['revision'],'expected_payload_sha256':state['payload_sha256']}
        first=self.save(body=body);before=self.counts();second=self.save(body=body)
        self.assertTrue(second['replayed']);self.assertEqual(first['record_id'],second['record_id']);self.assertEqual(self.counts(),before)
        self.assertEqual(before['records'],1);self.assertEqual(before['record_datasets'],1)
        self.assertEqual(self.inspect()['status'],'closed')

    def test_archive_audit_failure_cannot_close_copy_or_leave_a_version(self):
        self.put();before=self.counts()
        with patch.object(canonical,'log_event',side_effect=RuntimeError('synthetic archive audit failure')):
            with self.assertRaises(RuntimeError):self.save()
        self.assertEqual(self.counts(),before);self.assertEqual(self.inspect()['status'],'open')

    def test_edit_noop_completes_without_extra_dataset_and_replays(self):
        self.put();new=self.save();rid=new['record_id'];base=new['dataset_id'];self.key=uuid4()
        body=self.payload(mode='edit',record_id=rid,base_dataset_id=base)
        self.put(body);before=self.counts();result=self.save()
        self.assertEqual(result['dataset_id'],base);self.assertEqual(self.counts(),before)

    def test_shared_record_copy_reuses_one_row_across_authorised_staff(self):
        self.put();new=self.save();self.key=uuid4()
        body=self.payload(mode='edit',record_id=new['record_id'],base_dataset_id=new['dataset_id'])
        date_key=json.dumps([new['record_id'],body['profile_id'],1,1,'signature_date',False])
        body['editor_state']['date_drafts'][date_key]={'base':'','value':'2026-','error':'Incomplete date'}
        first=self.put(body)
        with self.sessions() as db:
            current=wc.inspect_copy(db,self.key,self.other)
            self.assertEqual(current['payload_sha256'],first['payload_sha256'])
            self.assertEqual(json.loads(next(iter(current['editor_state']['date_drafts'])))[3],self.other.id)
            recovery=wc.list_copies(db,self.other,body['profile_id'],'edit',new['record_id'])
            self.assertEqual(recovery['items'][0]['id'],str(self.key))
        other_body=deepcopy(body);other_body['expected_actor_id']=self.other.id
        self.assert_code('existing_working_copy',lambda:self.put(other_body,key=uuid4(),user=self.other))
        second=deepcopy(body);second.update(request_id=str(uuid4()),expected_revision=1,expected_actor_id=self.other.id)
        second['editor_state']=current['editor_state'];second['content']['reason']='Shared staff continued review'
        self.assertEqual(self.put(second,user=self.other)['revision'],2)
        stale=deepcopy(body);stale.update(request_id=str(uuid4()),expected_revision=1)
        self.assert_code('working_copy_revision_changed',lambda:self.put(stale))

    def test_stale_base_and_mrn_keep_working_payload(self):
        self.put();new=self.save();self.key=uuid4()
        self.put(self.payload(mode='edit',record_id=new['record_id'],base_dataset_id=new['dataset_id']))
        with self.sessions() as db:
            db.execute(text("UPDATE records SET mrn='SYNTHETIC-MRN' WHERE id=:id"),{'id':new['record_id']});db.commit()
        current=self.inspect();self.assertFalse(current['source_current']);self.assertFalse(current['can_restore'])
        self.assert_code('working_copy_source_changed',lambda:self.save(current))
        self.assertEqual(self.inspect()['status'],'open')

    def test_start_empty_record_completes_once_in_same_transaction(self):
        with self.sessions() as db:
            rid=db.execute(text("INSERT INTO records(client_id,record_type,status,lrn,created_at,updated_at) VALUES(1,'EX','draft','SYN-EMPTY',now(),now()) RETURNING id")).scalar_one()
            db.commit()
        self.put(self.payload(mode='start',record_id=rid))
        state=self.inspect();body={'request_id':str(uuid4()),'expected_actor_id':self.user.id,'expected_revision':state['revision'],'expected_payload_sha256':state['payload_sha256']}
        result=self.save(body=body);again=self.save(body=body)
        self.assertEqual(result['record_id'],rid);self.assertEqual(result['dataset_id'],again['dataset_id']);self.assertTrue(again['replayed'])
        self.assertEqual(self.counts()['record_datasets'],1)

    def test_byte_limit_rejects_before_any_receipt_or_canonical_write(self):
        body=self.payload();body['content']['editor_metadata']['goods_identity_v1']=['x'*2_000_000]
        self.assert_code('working_copy_too_large',lambda:self.put(body))
        self.assertEqual(self.counts()['records'],0)
        with self.sessions() as db:self.assertEqual(db.execute(text('SELECT count(*) FROM record_working_copies')).scalar_one(),0)

    def test_cookie_actor_change_rejects_frozen_put_and_archive_before_any_mutation(self):
        body=self.payload()
        self.assert_code('working_copy_actor_changed',lambda:self.put(body,user=self.other))
        self.assertEqual(self.counts()['records'],0)
        self.put(body);archived=self.save()
        self.key=uuid4();self.put(self.payload(mode='edit',record_id=archived['record_id'],base_dataset_id=archived['dataset_id']))
        current=self.inspect()
        frozen={'request_id':str(uuid4()),'expected_actor_id':self.user.id,'expected_revision':current['revision'],'expected_payload_sha256':current['payload_sha256']}
        before=self.counts()
        with self.sessions() as db:
            self.assert_code('working_copy_actor_changed',lambda:wc.archive_copy(db,self.key,self.other,frozen,_request()))
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_working_copy_receipts WHERE working_copy_id=:id'),{'id':str(self.key)}).scalar_one(),1)
        self.assertEqual(self.counts(),before);self.assertEqual(self.inspect()['revision'],current['revision'])

    def test_migration_replay_rollback_and_reenable_preserve_all_rows(self):
        self.put();before=self.inspect();self.migrate();self.migrate(rollback=True);self.migrate(rollback=True)
        self.assert_code('working_copy_disabled',lambda:self.inspect())
        self.migrate();after=self.inspect();self.assertEqual(after['content'],before['content']);self.assertEqual(after['revision'],before['revision'])

    def test_migration_rejects_drift(self):
        with self.sessions() as db:
            db.execute(text('ALTER TABLE record_working_copies ADD COLUMN unexpected TEXT'));db.commit()
        with self.assertRaises(Exception):self.migrate()

    def test_capacity_reserves_final_archive_receipt(self):
        self.put()
        with patch.object(wc,'MAX_RECEIPTS',2):
            body=self.payload(expected_revision=1)
            self.assert_code('working_copy_receipt_limit',lambda:self.put(body))
            self.assertEqual(self.save()['status'],'closed')

    def test_router_origin_headers_errors_and_no_store(self):
        app=FastAPI();app.include_router(router,prefix='/api')
        app.dependency_overrides[get_current_user]=lambda:self.user
        def db():
            with self.sessions() as session:
                try:yield session
                except Exception:session.rollback();raise
        app.dependency_overrides[get_db]=db
        with TestClient(app) as client:
            url='/api/record-templates/working-copies/'+str(self.key)
            for headers,status in [({},403),({'Origin':'https://foreign.invalid','X-Record-Form-Action':'working-copy'},403),({'Origin':'http://testserver','X-Record-Form-Action':'working-copy'},200)]:
                response=client.put(url,json=self.payload(),headers=headers)
                self.assertEqual(response.status_code,status,response.text);self.assertEqual(response.headers['cache-control'],'no-store')
            response=client.put(url,json={},headers={'Origin':'http://testserver','X-Record-Form-Action':'working-copy'})
            self.assertEqual(response.status_code,422);self.assertEqual(response.headers['cache-control'],'no-store')


if __name__=='__main__':unittest.main()
