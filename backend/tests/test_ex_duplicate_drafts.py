import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_duplicate_validation import entry, SHIP
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExDuplicateDrafts(TestCustomsForms):
    def test_save_resume_correct_duplicate_keeps_lrn_all_rows_and_old_versions(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            collection = SHIP + '/GoodsItem[2]/TransportDocument'
            entry(tree, collection, 1)
            entry(tree, collection, 2)
            report = inspect(initial['customs_form_id'], tree)
            self.assertTrue(any(i.get('kind') == 'conditional' and 'R1233LT' in i['rules'] for i in report['issues']))
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Tikslinami pasikartojantys dokumentai')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual((saved['lrn'], saved['version_no']), (out['lrn'], 2))
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            corrected = copy.deepcopy(tree)
            entry(corrected, collection, 2, referenceNumber='DOC-456')
            report = inspect(initial['customs_form_id'], corrected)
            self.assertFalse(any(i.get('kind') == 'conditional' and 'R1233LT' in i['rules'] for i in report['issues']))
            final = edit_customs_form(out['id'], CustomsFormEdit(base_dataset_id=restored['dataset_id'], declaration=corrected, reason='Patikslintas dokumento numeris'), _request(), db, self.admin)
            self.assertEqual((final['lrn'], final['version_no']), (out['lrn'], 3))
            self.assertEqual(preview(db, self.admin), allocation)
            self.assertEqual(get_template_draft(out['id'], db, self.admin)['declaration'], corrected)
            for old_id, expected in [(restored['dataset_id'], tree), (initial['dataset_id'], initial['declaration'])]:
                old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': old_id}).scalar_one())
                self.assertEqual(old['metadata']['declaration_template'], expected)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id': out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExDuplicateDrafts('test_save_resume_correct_duplicate_keeps_lrn_all_rows_and_old_versions')])
