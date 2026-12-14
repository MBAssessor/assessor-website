import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_special_validation import vehicle_code, vehicle, licence, reference, item_path
from test_ex_goods_validation import put_at
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExSpecialDrafts(TestCustomsForms):
    def test_vehicle_and_incomplete_e013_save_resume_same_lrn_and_immutable_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            vehicle_code(tree, 2)
            vehicle(tree, 2, brand='000', yearOfProduction='99', typeOfFuel='06')
            licence(tree, item=2)
            reference(tree, 'Y798', 'bad', item=2)
            put_at(tree, 'Exporter/identificationNumber', 'LT999999999999999')
            report = inspect(initial['customs_form_id'], tree)
            found = {r for i in report['issues'] if i.get('kind') == 'conditional' for r in i['rules']}
            self.assertTrue({'R921LT', 'R922LT', 'R923LT', 'R1212LT'} <= found)
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Neužbaigti transporto priemonės ir E013 duomenys')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(saved['lrn'], out['lrn'])
            self.assertEqual(saved['version_no'], 2)
            self.assertEqual(preview(db, self.admin), allocation)
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            original = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': initial['dataset_id']}).scalar_one())
            self.assertEqual(original['metadata']['declaration_template'], initial['declaration'])
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id': out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExSpecialDrafts('test_vehicle_and_incomplete_e013_save_resume_same_lrn_and_immutable_history')])
