import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_tax_validation import tax_row, ITEM, BASE
from test_ex_goods_validation import put_at
from app.services.customs_forms import inspect
from app.services.ex_tax_validation import PAGES
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExTaxDrafts(TestCustomsForms):
    def test_partial_tax_data_saves_resumes_and_corrects_with_same_lrn_and_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = tax_row(copy.deepcopy(initial['declaration']), quantity='2', amount='5', units='3', total='')
            report = inspect(initial['customs_form_id'], tree)
            rules = {r for i in report['issues'] if i.get('kind') == 'conditional' for r in i['rules']}
            self.assertTrue(set(PAGES) <= rules)
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Pildomi mokesčių duomenys')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual((saved['lrn'],saved['version_no']), (out['lrn'],2))
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code,409)
        with self.SessionLocal() as db:
            reopened = get_template_draft(out['id'],db,self.admin)
            self.assertEqual(reopened['declaration'],tree)
            corrected = copy.deepcopy(tree)
            for suffix, v in [('/amount',''),('/quantity','3'),('/measurementUnitAndQualifier','KGM')]:
                put_at(corrected, BASE+suffix, v)
            put_at(corrected, ITEM+'/totalDutiesAndTaxesAmount','1')
            report = inspect(initial['customs_form_id'],corrected)
            self.assertFalse(any(i.get('kind') == 'conditional' and set(i['rules']) & set(PAGES) for i in report['issues']))
            final = edit_customs_form(out['id'],CustomsFormEdit(base_dataset_id=reopened['dataset_id'],declaration=corrected,reason='Suderinti mokesčio bazės duomenys'),_request(),db,self.admin)
            self.assertEqual((final['lrn'],final['version_no']), (out['lrn'],3))
            self.assertEqual(preview(db,self.admin),allocation)
            self.assertEqual(get_template_draft(out['id'],db,self.admin)['declaration'],corrected)
            for old_id,expected in [(reopened['dataset_id'],tree),(initial['dataset_id'],initial['declaration'])]:
                old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),{'id':old_id}).scalar_one())
                self.assertEqual(old['metadata']['declaration_template'],expected)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'),{'id':out['id']}).scalar_one())


def load_tests(loader,tests,pattern):
    return unittest.TestSuite([TestExTaxDrafts('test_partial_tax_data_saves_resumes_and_corrects_with_same_lrn_and_history')])
