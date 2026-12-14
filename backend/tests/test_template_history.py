import json,unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_record_templates import TestTemplates
from test_records_api import _request,_User,_Role
from app.api.v1.endpoints.record_templates import save,edit_template_draft,get_template_draft,template_history,TemplateEdit

class TestHistory(TestTemplates):
    def make(self,db):
        out=save(self.payload,_request(),db,self.admin)
        state=get_template_draft(out['id'],db,self.admin)
        edit_template_draft(out['id'],TemplateEdit(base_dataset_id=state['dataset_id'],changes=[{'path':[0,0,0],'value':'Updated goods'}],goods_operations=[{'action':'copy','path':[0,0]}],reason='Verified invoice'),_request(),db,self.admin)
        return out['id']
    def test_history_is_scoped_read_only_and_contains_changes(self):
        with self.SessionLocal() as db:
            rid=self.make(db)
            before=db.execute(text('SELECT count(*) FROM audit_log')).scalar()
            out=template_history(rid,None,20,db,self.admin)
            self.assertEqual(len(out['items']),2);self.assertEqual(out['items'][0]['version_no'],2)
            edit=out['items'][0];self.assertEqual(edit['reason'],'Verified invoice')
            self.assertEqual(edit['changes'][0]['before'],'Test goods');self.assertEqual(edit['changes'][0]['after'],'Updated goods')
            self.assertEqual(edit['goods_operations'][0]['action'],'copy')
            self.assertNotIn('_audit_',json.dumps(out));self.assertNotIn('user_agent',json.dumps(out));self.assertNotIn('"row"',json.dumps(out))
            self.assertEqual(db.execute(text('SELECT count(*) FROM audit_log')).scalar(),before)
    def test_pagination_has_no_duplicate_and_reaches_creation(self):
        with self.SessionLocal() as db:
            rid=self.make(db);first=template_history(rid,None,1,db,self.admin)
            second=template_history(rid,first['next_before_id'],1,db,self.admin)
            self.assertNotEqual(first['items'][0]['id'],second['items'][0]['id']);self.assertIsNone(second['next_before_id'])
            self.assertEqual(second['items'][0]['version_no'],1)
    def test_other_record_events_are_not_included(self):
        with self.SessionLocal() as db:
            rid=self.make(db)
            self.payload.request_id=__import__('uuid').uuid4();other=save(self.payload,_request(),db,self.admin)
            out=template_history(other['id'],None,20,db,self.admin)
            self.assertEqual(len(out['items']),1);self.assertEqual(out['items'][0]['version_no'],1)
    def test_foreign_client_denied_and_own_client_allowed(self):
        with self.SessionLocal() as db:
            rid=self.make(db)
            with self.assertRaises(HTTPException) as exc:template_history(rid,None,20,db,_User(id=2,client_id=2,role=_Role('client')))
            self.assertEqual(exc.exception.status_code,404)
            self.assertEqual(len(template_history(rid,None,20,db,_User(id=2,client_id=1,role=_Role('client')))['items']),2)
    def test_no_template_audit_returns_empty_not_fabricated_history(self):
        with self.SessionLocal() as db:self.assertEqual(template_history(self.rid,None,20,db,self.admin),{'items':[],'next_before_id':None})

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(TestHistory(name) for name in TestHistory.__dict__ if name.startswith('test_'))
