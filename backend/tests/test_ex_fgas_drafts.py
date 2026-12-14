import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_special_validation import reference, item_path
from test_ex_goods_validation import put_at
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExFgasDrafts(TestCustomsForms):
    def test_incomplete_fgas_save_resume_correct_same_lrn_and_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            reference(tree, 'Y123', '', item=2)
            put_at(tree, 'Exporter/identificationNumber', 'LT999999999999999')
            report = inspect(initial['customs_form_id'], tree)
            self.assertTrue(any(i.get('kind') == 'conditional' and 'R1221LT' in i['rules'] for i in report['issues']))
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Neužbaigti FGAS duomenys')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(saved['lrn'], out['lrn'])
            self.assertEqual(saved['version_no'], 2)
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
            self.assertEqual(preview(db, self.admin), allocation)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            corrected = copy.deepcopy(tree)
            reference(corrected, 'Y123', 'REG-FGAS', item=2)
            reference(corrected, 'Y121', '12.345', item=2, index=2)
            put_at(corrected, 'Exporter/identificationNumber', 'LTTEST12345')
            put_at(corrected, item_path(2) + 'Consignee/name', 'Bandomasis gavėjas')
            put_at(corrected, item_path(2) + 'Procedure/requestedProcedure', '10')
            put_at(corrected, item_path(2) + 'Procedure/previousProcedure', '00')
            report = inspect(initial['customs_form_id'], corrected)
            self.assertFalse(any(i.get('kind') == 'conditional' and 'R1221LT' in i['rules'] for i in report['issues']))
            final = edit_customs_form(out['id'], CustomsFormEdit(base_dataset_id=restored['dataset_id'], declaration=corrected, reason='Papildyti FGAS duomenys'), _request(), db, self.admin)
            self.assertEqual(final['version_no'], 3)
            self.assertEqual(final['lrn'], out['lrn'])
            self.assertEqual(preview(db, self.admin), allocation)
            old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': restored['dataset_id']}).scalar_one())
            self.assertEqual(old['metadata']['declaration_template'], tree)
            original = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': initial['dataset_id']}).scalar_one())
            self.assertEqual(original['metadata']['declaration_template'], initial['declaration'])
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id': out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExFgasDrafts('test_incomplete_fgas_save_resume_correct_same_lrn_and_history')])
