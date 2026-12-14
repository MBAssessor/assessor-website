import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_information_validation import information, SHIP
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExInformationDrafts(TestCustomsForms):
    def test_incomplete_text_and_order_survive_save_resume_with_lrn_and_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            parent = SHIP + '/GoodsItem[2]'
            information(tree, parent, 1, 'L9D33', ' 12 mėn. ')
            information(tree, parent, 2, '00100', 'AAAAAAAA')
            report = inspect(initial['customs_form_id'], tree)
            reported = {r for i in report['issues'] if i.get('kind')=='conditional' for r in i['rules']}
            self.assertTrue({'R580LT','R596LT','R751LT','R1234LT'} <= reported)
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Pildoma papildoma informacija')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual((saved['lrn'], saved['version_no']), (out['lrn'], 2))
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            corrected = copy.deepcopy(tree)
            information(corrected, parent, 1, '00100', '')
            information(corrected, parent, 2, 'L9D33', '12')
            report = inspect(initial['customs_form_id'], corrected)
            self.assertFalse(any(i.get('kind')=='conditional' and set(i['rules']) & {'R580LT','R596LT','R751LT','R1234LT'} for i in report['issues']))
            final = edit_customs_form(out['id'], CustomsFormEdit(base_dataset_id=restored['dataset_id'], declaration=corrected, reason='Patikslinta papildoma informacija'), _request(), db, self.admin)
            self.assertEqual((final['lrn'], final['version_no']), (out['lrn'], 3))
            self.assertEqual(preview(db, self.admin), allocation)
            self.assertEqual(get_template_draft(out['id'], db, self.admin)['declaration'], corrected)
            for old_id, expected in [(restored['dataset_id'], tree), (initial['dataset_id'], initial['declaration'])]:
                old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id':old_id}).scalar_one())
                self.assertEqual(old['metadata']['declaration_template'], expected)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id':out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExInformationDrafts('test_incomplete_text_and_order_survive_save_resume_with_lrn_and_history')])
