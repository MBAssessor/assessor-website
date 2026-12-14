import json,unittest
from uuid import uuid4
from sqlalchemy import text
from fastapi import HTTPException
from test_record_templates import TestTemplates
from test_records_api import _request,_User,_Role
from app.api.v1.endpoints.record_templates import save,get_template_draft,copy_archive_template,ArchiveCopyIn,TemplateEdit,edit_template_draft

class TestArchiveCopy(TestTemplates):
    def source(self,db):
        row=save(self.payload,_request(),db,self.admin);state=get_template_draft(row['id'],db,self.admin)
        return row,ArchiveCopyIn(request_id=uuid4(),source_dataset_id=state['dataset_id'])
    def test_copy_new_lrn_no_mrn_same_client_original_unchanged(self):
        with self.SessionLocal() as db:
            src,payload=self.source(db)
            db.execute(text("UPDATE records SET client_id=2,mrn='ORIGINAL',is_archived=TRUE,status='released' WHERE id=:id"),{'id':src['id']});db.commit()
            before=dict(db.execute(text('SELECT * FROM records WHERE id=:id'),{'id':src['id']}).mappings().one())
            out=copy_archive_template(src['id'],payload,_request(),db,self.admin)
            self.assertEqual(out['client_id'],2);self.assertNotEqual(out['lrn'],src['lrn']);self.assertIsNone(out['mrn']);self.assertEqual(out['status'],'draft')
            after=dict(db.execute(text('SELECT * FROM records WHERE id=:id'),{'id':src['id']}).mappings().one());self.assertEqual(before,after)
            tree=get_template_draft(out['id'],db,self.admin)['declaration'];self.assertIn('Test goods',json.dumps(tree))
            self.assertEqual(db.execute(text('SELECT order_id FROM record_links WHERE record_id=:id'),{'id':out['id']}).scalar(),None)
    def test_retries_create_only_one_copy(self):
        with self.SessionLocal() as db:
            src,payload=self.source(db)
            first=copy_archive_template(src['id'],payload,_request(),db,self.admin)
            second=copy_archive_template(src['id'],payload,_request(),db,self.admin)
            self.assertEqual(first['id'],second['id']);self.assertTrue(second['replayed'])
            self.assertEqual(db.execute(text('SELECT last_seq FROM lrn_sequences')).scalar(),2)
    def test_copy_uses_selected_saved_version(self):
        with self.SessionLocal() as db:
            src,payload=self.source(db)
            edit_template_draft(src['id'],TemplateEdit(base_dataset_id=payload.source_dataset_id,changes=[{'path':[0,0,0],'value':'Newer goods'}],reason='Changed'),_request(),db,self.admin)
            out=copy_archive_template(src['id'],payload,_request(),db,self.admin)
            serialized=json.dumps(get_template_draft(out['id'],db,self.admin)['declaration'])
            self.assertIn('Test goods',serialized);self.assertNotIn('Newer goods',serialized)
    def test_dataset_must_belong_to_source(self):
        with self.SessionLocal() as db:
            src,payload=self.source(db)
            with self.assertRaises(HTTPException) as e:copy_archive_template(self.rid,payload,_request(),db,self.admin)
            self.assertEqual(e.exception.status_code,404)
    def test_client_cannot_copy_or_see_copy_action(self):
        with self.SessionLocal() as db:
            src,payload=self.source(db);client=_User(id=2,client_id=1,role=_Role('client'))
            self.assertFalse(get_template_draft(src['id'],db,client)['can_copy'])
            with self.assertRaises(HTTPException) as e:copy_archive_template(src['id'],payload,_request(),db,client)
            self.assertEqual(e.exception.status_code,403)
    def test_request_key_collision_different_client_is_conflict(self):
        with self.SessionLocal() as db:
            src,payload=self.source(db);copy_archive_template(src['id'],payload,_request(),db,self.admin)
            db.execute(text('UPDATE records SET client_id=2 WHERE id=:id'),{'id':src['id']});db.commit()
            with self.assertRaises(HTTPException) as e:copy_archive_template(src['id'],payload,_request(),db,self.admin)
            self.assertEqual(e.exception.status_code,409)

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(TestArchiveCopy(name) for name in TestArchiveCopy.__dict__ if name.startswith('test_'))
