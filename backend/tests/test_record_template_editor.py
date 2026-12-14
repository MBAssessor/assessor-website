import json
import unittest
from unittest.mock import patch
from sqlalchemy import text
from fastapi import HTTPException
from test_record_templates import TestTemplates
from test_records_api import _request,_User,_Role
from app.api.v1.endpoints.record_templates import save,edit_template_draft,get_template_draft,TemplateEdit

class TestTemplateEditor(TestTemplates):
    def setup_copy(self,db):
        out=save(self.payload,_request(),db,self.admin)
        state=get_template_draft(out['id'],db,self.admin)
        payload=TemplateEdit(base_dataset_id=state['dataset_id'],changes=[{'path':[0,0,0],'value':'Changed goods'}],reason='Correct description')
        return out,state,payload

    def test_version_preserves_previous_and_lrn(self):
        with self.SessionLocal() as db:
            out,state,payload=self.setup_copy(db)
            result=edit_template_draft(out['id'],payload,_request(),db,self.admin)
            self.assertEqual(result['version_no'],2);self.assertEqual(result['lrn'],out['lrn'])
            old=db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),{'id':state['dataset_id']}).scalar_one()
            self.assertIn('Test goods',old);self.assertNotIn('Changed goods',old)
            self.assertIn('Changed goods',json.dumps(result['declaration']))
            self.assertEqual(db.execute(text('SELECT last_seq FROM lrn_sequences')).scalar(),1)
            meta=json.loads(db.execute(text("SELECT meta_json FROM audit_log WHERE event_type='record.template_edited'")).scalar_one())
            self.assertEqual(meta['changes'][0]['before'],'Test goods')

    def test_stale_version_cannot_overwrite(self):
        with self.SessionLocal() as db:
            out,state,payload=self.setup_copy(db)
            edit_template_draft(out['id'],payload,_request(),db,self.admin)
            with self.assertRaises(HTTPException) as exc:edit_template_draft(out['id'],payload,_request(),db,self.admin)
            self.assertEqual(exc.exception.status_code,409)
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_datasets WHERE record_id=:id'),{'id':out['id']}).scalar(),2)

    def test_unchanged_is_noop(self):
        with self.SessionLocal() as db:
            out,state,payload=self.setup_copy(db);payload.changes[0].value='Test goods'
            self.assertEqual(edit_template_draft(out['id'],payload,_request(),db,self.admin)['dataset_id'],state['dataset_id'])

    def test_invalid_path_and_group_rejected(self):
        for path in ([-1],[500],[0],[0,0]):
            with self.subTest(path=path),self.SessionLocal() as db:
                out,state,payload=self.setup_copy(db);payload.changes[0].path=path
                with self.assertRaises(HTTPException) as exc:edit_template_draft(out['id'],payload,_request(),db,self.admin)
                self.assertEqual(exc.exception.status_code,422);db.rollback()

    def test_locked_and_final_records_rejected(self):
        for sql in ("is_archived=TRUE","mrn='ASSIGNED'","status='released'"):
            with self.subTest(sql=sql),self.SessionLocal() as db:
                out,state,payload=self.setup_copy(db)
                db.execute(text('UPDATE records SET '+sql+' WHERE id=:id'),{'id':out['id']});db.commit()
                self.assertFalse(get_template_draft(out['id'],db,self.admin)['can_edit'])
                with self.assertRaises(HTTPException) as exc:edit_template_draft(out['id'],payload,_request(),db,self.admin)
                self.assertEqual(exc.exception.status_code,409)
                db.execute(text("UPDATE records SET is_archived=FALSE,mrn=NULL,status='draft' WHERE id=:id"),{'id':out['id']});db.commit()

    def test_client_permissions_and_scope(self):
        with self.SessionLocal() as db:
            out,state,payload=self.setup_copy(db);own=_User(id=2,client_id=1,role=_Role('client'));other=_User(id=3,client_id=2,role=_Role('client'))
            self.assertFalse(get_template_draft(out['id'],db,own)['can_edit'])
            with self.assertRaises(HTTPException) as exc:edit_template_draft(out['id'],payload,_request(),db,own)
            self.assertEqual(exc.exception.status_code,403)
            with self.assertRaises(HTTPException) as exc:get_template_draft(out['id'],db,other)
            self.assertEqual(exc.exception.status_code,404)

    def test_audit_failure_rolls_back_new_version(self):
        with self.SessionLocal() as db:
            out,state,payload=self.setup_copy(db)
            with patch('app.api.v1.endpoints.record_templates.log_event',side_effect=RuntimeError('audit')):
                with self.assertRaises(RuntimeError):edit_template_draft(out['id'],payload,_request(),db,self.admin)
            db.rollback();self.assertEqual(get_template_draft(out['id'],db,self.admin)['dataset_id'],state['dataset_id'])

    def test_frozen_dataset_rejected(self):
        with self.SessionLocal() as db:
            out,state,payload=self.setup_copy(db)
            db.execute(text("UPDATE record_datasets SET status='frozen' WHERE id=:id"),{'id':state['dataset_id']});db.commit()
            with self.assertRaises(HTTPException) as exc:edit_template_draft(out['id'],payload,_request(),db,self.admin)
            self.assertEqual(exc.exception.status_code,409)

    def test_party_summary_updated_and_links_version_changed(self):
        self.payload.declaration={'tag':'Declaration','children':[{'tag':tag,'children':[{'tag':'name','text':'Old'},{'tag':'identificationNumber','text':'LT123'}]} for tag in ('Declarant','Representative')]}
        with self.SessionLocal() as db:
            out=save(self.payload,_request(),db,self.admin);state=get_template_draft(out['id'],db,self.admin)
            payload=TemplateEdit(base_dataset_id=state['dataset_id'],changes=[{'path':[0,0],'value':'New declarant'},{'path':[1,0],'value':'New rep'}],reason='Verified parties')
            edit_template_draft(out['id'],payload,_request(),db,self.admin)
            snapshot=db.execute(text('SELECT declarant_snapshot_json FROM records WHERE id=:id'),{'id':out['id']}).scalar_one()
            self.assertEqual(json.loads(snapshot)['name'],'New declarant')
            link=db.execute(text('SELECT representative_name,version FROM record_links WHERE record_id=:id'),{'id':out['id']}).one()
            self.assertEqual(tuple(link),('New rep',2))

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(TestTemplateEditor(name) for name in TestTemplateEditor.__dict__ if name.startswith('test_'))
