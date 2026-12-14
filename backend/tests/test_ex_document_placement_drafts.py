import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_document_placement import previous, transport, remove_row, SHIP, ITEM, PLACEMENT_RULES
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExDocumentPlacementDrafts(TestCustomsForms):
    def test_invalid_placement_saves_and_resumes_with_same_lrn_and_immutable_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            previous(tree, None, 1, 'C651')
            previous(tree, 2, 1, 'C651')
            previous(tree, 2, 2, 'C658')
            transport(tree, None)
            transport(tree, 1)
            report = inspect(initial['customs_form_id'], tree)
            actual = {r for i in report['issues'] if i.get('kind')=='conditional' for r in i['rules']}
            self.assertTrue(PLACEMENT_RULES <= actual)
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Pildomi dokumentų ryšiai')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual((saved['lrn'], saved['version_no']), (out['lrn'], 2))
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            corrected = copy.deepcopy(tree)
            remove_row(corrected, SHIP + '/PreviousDocument[1]')
            remove_row(corrected, SHIP + '/GoodsItem[2]/PreviousDocument[2]')
            remove_row(corrected, ITEM + '/TransportDocument[1]')
            report = inspect(initial['customs_form_id'], corrected)
            self.assertFalse(any(i.get('kind')=='conditional' and set(i['rules']) & PLACEMENT_RULES for i in report['issues']))
            final = edit_customs_form(out['id'], CustomsFormEdit(base_dataset_id=restored['dataset_id'], declaration=corrected, reason='Patikslinta dokumentų vieta'), _request(), db, self.admin)
            self.assertEqual((final['lrn'], final['version_no']), (out['lrn'], 3))
            self.assertEqual(preview(db, self.admin), allocation)
            self.assertEqual(get_template_draft(out['id'], db, self.admin)['declaration'], corrected)
            for old_id, expected in [(restored['dataset_id'], tree), (initial['dataset_id'], initial['declaration'])]:
                old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id':old_id}).scalar_one())
                self.assertEqual(old['metadata']['declaration_template'], expected)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id':out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExDocumentPlacementDrafts('test_invalid_placement_saves_and_resumes_with_same_lrn_and_immutable_history')])
