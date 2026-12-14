import copy
import json
import unittest
from fastapi import HTTPException
from sqlalchemy import text
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_goods_validation import goods, put_at
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExGoodsDrafts(TestCustomsForms):
    def test_incomplete_second_item_survives_save_resume_without_new_lrn(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = goods(copy.deepcopy(initial['declaration']))
            goods(tree, 2, gross='0', net='25', packages=(('BX', '0', 'NOT-SHARED'),))
            put_at(tree, 'GoodsShipment/GoodsItem[2]/SupportingDocument/amount', '0')
            report = inspect(initial['customs_form_id'], tree)
            self.assertTrue({'R910LT', 'R926LT', 'R1223LT'} <= {i['rules'][0] for i in report['issues'] if i.get('kind') == 'conditional'})
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Dalinis antros EX prekės pildymas')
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
            old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': initial['dataset_id']}).scalar_one())
            self.assertEqual(old['metadata']['declaration_template'], initial['declaration'])
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id': out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExGoodsDrafts('test_incomplete_second_item_survives_save_resume_without_new_lrn')])
