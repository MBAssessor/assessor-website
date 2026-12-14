import json
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import text
from fastapi import HTTPException
from test_record_links import TestRecordLinks
from test_records_api import _request, _User, _Role
from app.api.v1.endpoints.record_templates import save, preview, TemplateIn
from app.customs.dataset.validator import validate_dataset_v1

class TestTemplates(TestRecordLinks):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with cls.engine.begin() as c:
            c.execute(text('CREATE TABLE order_submissions(id INTEGER PRIMARY KEY,lrn TEXT)'))
            sql=(Path(__file__).parents[1]/'app/db/migrations/0188_record_template_copies.sql').read_text()
            for statement in sql.split(';'):
                if statement.strip() not in ('','BEGIN','COMMIT'):c.execute(text(statement))

    def setUp(self):
        with self.engine.begin() as c:
            c.execute(text('DELETE FROM record_template_copies'))
            c.execute(text('DELETE FROM order_submissions'))
        super().setUp()
        self.payload=TemplateIn(request_id=uuid4(),record_type='EX',source_name='example.xml',declaration={
            'tag':'Declaration','children':[{'tag':'mrn','text':'OLD-MRN'},{'tag':'lrn','text':'OLD-LRN'},
                {'tag':'GoodsShipment','children':[{'tag':'GoodsItem','children':[{'tag':'descriptionOfGoods','text':'Test goods'}]}]}]})

    def test_preview_and_cancel_do_not_consume(self):
        with self.SessionLocal() as db:
            a=preview(db,self.admin);b=preview(db,self.admin)
            self.assertEqual(a,b)
            self.assertEqual(db.execute(text('SELECT count(*) FROM lrn_sequences')).scalar(),0)

    def test_copy_clears_identity_preserves_goods_and_retry(self):
        with self.SessionLocal() as db:
            out=save(self.payload,_request(),db,self.admin)
            self.assertIsNone(out['mrn'])
            data=json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE record_id=:id'),{'id':out['id']}).scalar_one())
            self.assertIn('Test goods',json.dumps(data))
            self.assertNotIn('OLD-MRN',json.dumps(data));self.assertNotIn('OLD-LRN',json.dumps(data))
            self.assertFalse(validate_dataset_v1(data)['ok'])
            replay=save(self.payload,_request(),db,self.admin)
            self.assertEqual(replay['id'],out['id']);self.assertTrue(replay['replayed'])
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_template_copies')).scalar(),1)

    def test_save_rechecks_preliminary_and_archived_numbers(self):
        with self.SessionLocal() as db:
            old=preview(db,self.admin)['lrn'];used=old[:-5]+'00009'
            db.execute(text('UPDATE records SET lrn=:lrn,is_archived=TRUE WHERE id=:id'),{'id':self.rid,'lrn':used});db.commit()
            out=save(self.payload,_request(),db,self.admin)
            self.assertTrue(out['lrn'].endswith('00010'))

    def test_failed_audit_rolls_back_record_and_number(self):
        with self.SessionLocal() as db:
            before=db.execute(text('SELECT count(*) FROM records')).scalar()
            with patch('app.api.v1.endpoints.record_templates.log_event',side_effect=RuntimeError('audit')):
                with self.assertRaises(RuntimeError):save(self.payload,_request(),db,self.admin)
            db.rollback()
            self.assertEqual(db.execute(text('SELECT count(*) FROM records')).scalar(),before)
            self.assertEqual(db.execute(text('SELECT count(*) FROM lrn_sequences')).scalar(),0)

    def test_same_request_different_data_rejected(self):
        with self.SessionLocal() as db:
            save(self.payload,_request(),db,self.admin)
            self.payload.source_name='changed.xml'
            with self.assertRaises(HTTPException) as e:save(self.payload,_request(),db,self.admin)
            self.assertEqual(e.exception.status_code,409)

    def test_client_cannot_create_template(self):
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as e:save(self.payload,_request(),db,_User(id=2,client_id=2,role=_Role('client')))
            self.assertEqual(e.exception.status_code,403)

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(TestTemplates(name) for name in TestTemplates.__dict__ if name.startswith('test_'))
