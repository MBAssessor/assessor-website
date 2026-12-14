import copy
import json
import unittest
from sqlalchemy import text
from fastapi import HTTPException
from test_customs_forms import TestCustomsForms
from test_records_api import _request
from test_ex_document_validation import document_row, SHIP, ARC
from test_ex_goods_validation import put_at
from app.services.customs_forms import inspect
from app.api.v1.endpoints.record_templates import CustomsFormEdit, edit_customs_form, get_template_draft, preview


class TestExDocumentDrafts(TestCustomsForms):
    def test_unfinished_documents_resume_without_mutating_lrn_order_or_history(self):
        with self.SessionLocal() as db:
            out, initial, _ = self.create_form(db)
            tree = copy.deepcopy(initial['declaration'])
            put_at(tree, 'additionalDeclarationType', 'X')
            parent = SHIP + '/GoodsItem[2]'
            document_row(tree, parent + '/PreviousDocument', 1, 'C651', 'unfinished', item='')
            document_row(tree, parent + '/SupportingDocument', 1, '9AP0', 'LOCAL', sequence='7')
            document_row(tree, parent + '/SupportingDocument', 2, 'N380', 'INVOICE', sequence='3')
            report = inspect(initial['customs_form_id'], tree)
            rules = {r for i in report['issues'] if i.get('kind')=='conditional' for r in i['rules']}
            self.assertTrue({'R750LT','R932LT','R933LT','R1043LT'} <= rules)
            allocation = preview(db, self.admin)
            payload = CustomsFormEdit(base_dataset_id=initial['dataset_id'], declaration=tree, reason='Pildomi ankstesni dokumentai')
            saved = edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual((saved['lrn'], saved['version_no']), (out['lrn'], 2))
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], payload, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
        with self.SessionLocal() as db:
            restored = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(restored['declaration'], tree)
            corrected = copy.deepcopy(tree)
            document_row(corrected, SHIP + '/PreviousDocument', 1, 'NMRN', '26LTTEST00000000001')
            document_row(corrected, parent + '/PreviousDocument', 1, 'C651', ARC, item='9')
            document_row(corrected, parent + '/SupportingDocument', 1, 'N380', 'INVOICE', sequence='1')
            document_row(corrected, parent + '/SupportingDocument', 2, '9AP0', 'LOCAL', sequence='2')
            report = inspect(initial['customs_form_id'], corrected)
            self.assertFalse(any(i.get('kind')=='conditional' and set(i['rules']) & {'R750LT','R932LT','R933LT','R1043LT'} for i in report['issues']))
            final = edit_customs_form(out['id'], CustomsFormEdit(base_dataset_id=restored['dataset_id'], declaration=corrected, reason='Patikslintos dokumentų nuorodos'), _request(), db, self.admin)
            self.assertEqual((final['lrn'], final['version_no']), (out['lrn'], 3))
            self.assertEqual(preview(db, self.admin), allocation)
            self.assertEqual(get_template_draft(out['id'], db, self.admin)['declaration'], corrected)
            for old_id, expected in [(restored['dataset_id'], tree), (initial['dataset_id'], initial['declaration'])]:
                old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id':old_id}).scalar_one())
                self.assertEqual(old['metadata']['declaration_template'], expected)
            self.assertIsNone(db.execute(text('SELECT mrn FROM records WHERE id=:id'), {'id':out['id']}).scalar_one())


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([TestExDocumentDrafts('test_unfinished_documents_resume_without_mutating_lrn_order_or_history')])
