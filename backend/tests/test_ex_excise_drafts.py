import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_document_placement import previous
from test_ex_excise_validation import national
from app.services.customs_forms import inspect
from app.services.ex_excise_validation import PAGES
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExExciseDrafts(TestCustomsForms):
    def test_partial_excise_data_saves_resumes_and_corrects_without_changing_lrn_or_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            previous(tree,1,1,'C651')
            national(tree,1,'X999')
            national(tree,2,'X101')
            report=inspect(initial['customs_form_id'],tree)
            rules={r for i in report['issues'] if i.get('kind')=='conditional' for r in i['rules']}
            self.assertTrue(set(PAGES)<=rules)
            allocation=preview(db,self.admin)
            payload=CustomsFormEdit(base_dataset_id=initial['dataset_id'],declaration=tree,reason='Pildomi akcizų duomenys')
            saved=edit_customs_form(out['id'],payload,_request(),db,self.admin)
            self.assertEqual((saved['lrn'],saved['version_no']),(out['lrn'],2))
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'],payload,_request(),db,self.admin)
            self.assertEqual(stale.exception.status_code,409)
        with self.SessionLocal() as db:
            reopened=get_template_draft(out['id'],db,self.admin)
            self.assertEqual(reopened['declaration'],tree)
            corrected=copy.deepcopy(tree)
            national(corrected,1,'X101')
            previous(corrected,2,1,'C658')
            report=inspect(initial['customs_form_id'],corrected)
            self.assertFalse(any(i.get('kind')=='conditional' and set(i['rules']) & set(PAGES) for i in report['issues']))
            final=edit_customs_form(out['id'],CustomsFormEdit(base_dataset_id=reopened['dataset_id'],declaration=corrected,reason='Suderinti dokumentų ir kodų duomenys'),_request(),db,self.admin)
            self.assertEqual((final['lrn'],final['version_no']),(out['lrn'],3))
            self.assertEqual(preview(db,self.admin),allocation)
            self.assertEqual(get_template_draft(out['id'],db,self.admin)['declaration'],corrected)
            for old_id,expected in [(reopened['dataset_id'],tree),(initial['dataset_id'],initial['declaration'])]:
                old=json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),{'id':old_id}).scalar_one())
                self.assertEqual(old['metadata']['declaration_template'],expected)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'),{'id':out['id']}).scalar_one())


def load_tests(loader,tests,pattern):
    return unittest.TestSuite([TestExExciseDrafts('test_partial_excise_data_saves_resumes_and_corrects_without_changing_lrn_or_history')])
