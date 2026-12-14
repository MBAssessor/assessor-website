import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_ex_conditional_validation import put
from test_records_api import _request
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import (
    CustomsFormEdit, edit_customs_form, get_template_draft, preview,
)


class TestConditionalDrafts(TestCustomsForms):
    def test_incomplete_conditional_values_save_resume_same_lrn_and_keep_history(self):
        with self.SessionLocal() as db:
            out, state, _ = self.create_form(db)
            original_id = state['dataset_id']
            tree = copy.deepcopy(state['declaration'])
            put(tree, 'declarationType', 'CO')
            put(tree, 'security', '2')  # R724LT prohibited; preserve for later correction.
            put(tree, 'totalAmountInvoiced', '0')  # R725LT requires missing currency.
            put(tree, 'internalCurrencyUnit', 'EUR')  # R967LT prohibited.
            report = inspect(state['customs_form_id'], tree)
            self.assertTrue({'R724LT', 'R725LT', 'R967LT'} <= {i['rules'][0] for i in report['issues'] if i.get('kind') == 'conditional'})
            before_lrn = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=original_id, declaration=tree, reason='Dalinis EX juodraštis')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(saved['lrn'], out['lrn'])
            self.assertEqual(saved['version_no'], 2)
            self.assertEqual(preview(db, self.admin), before_lrn)
            with self.assertRaises(HTTPException) as error:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(error.exception.status_code, 409)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            original = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': original_id}).scalar_one())
            self.assertEqual(original['metadata']['declaration_template'], state['declaration'])
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id': out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestConditionalDrafts('test_incomplete_conditional_values_save_resume_same_lrn_and_keep_history')])
