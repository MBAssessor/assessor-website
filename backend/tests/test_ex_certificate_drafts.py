import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_certificate_validation import supporting, consignee, ODS
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExCertificateDrafts(TestCustomsForms):
    def test_incomplete_certificate_save_resume_same_lrn_and_immutable_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            for item in [1, 2]:
                supporting(tree, item=item)
                consignee(tree, item, 'Gavėjas ' + str(item))
            supporting(tree, 'C644', 'BAD', item=2, index=2)
            report = inspect(initial['customs_form_id'], tree)
            rules = {r for i in report['issues'] if i.get('kind') == 'conditional' for r in i['rules']}
            self.assertTrue({'R1224LT', 'R1226LT', 'R1232LT'} <= rules)
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Pradėti sertifikato duomenys')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual((saved['lrn'], saved['version_no']), (out['lrn'], 2))
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
            self.assertEqual(preview(db, self.admin), allocation)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            corrected = copy.deepcopy(tree)
            consignee(corrected, 2, 'Gavėjas 1')
            supporting(corrected, 'C644', 'COI.LT.2026.1234567/1', item=2, index=2, line='1')
            report = inspect(initial['customs_form_id'], corrected)
            self.assertFalse(any(i.get('kind') == 'conditional' and set(i['rules']) & {'R1224LT', 'R1226LT', 'R1232LT'} for i in report['issues']))
            self.assertFalse(report['ready_for_submission'])
            final = edit_customs_form(out['id'], CustomsFormEdit(base_dataset_id=restored['dataset_id'], declaration=corrected, reason='Papildyti sertifikato duomenys'), _request(), db, self.admin)
            self.assertEqual((final['lrn'], final['version_no']), (out['lrn'], 3))
            self.assertEqual(preview(db, self.admin), allocation)
            for old_id, expected in [(restored['dataset_id'], tree), (initial['dataset_id'], initial['declaration'])]:
                old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': old_id}).scalar_one())
                self.assertEqual(old['metadata']['declaration_template'], expected)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id': out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExCertificateDrafts('test_incomplete_certificate_save_resume_same_lrn_and_immutable_history')])
