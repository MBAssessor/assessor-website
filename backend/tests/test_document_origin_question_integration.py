"""Current question previews are read-only and retain existing task receipts."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
import unittest

from app.domain.document_register import reconciliation as subject
from app.domain.document_register import reconciliation_answers as answers
from app.domain.document_register import reconciliation_jobs as jobs
from app.domain.preparation import saved_forms
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft
import test_document_shipment as fixtures
from test_document_origin_questions import source


class OriginQuestionIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.ShipmentTests(); self.base.setUp()
        self.addCleanup(self.base.doCleanups)

    def test_current_preview_repeated_read_never_writes_or_duplicates(self):
        before = self.base.snapshot()
        first = subject.inspect_reconciliation(1, 1)
        again = subject.inspect_reconciliation(1, 1)
        self.assertEqual(first['export_origin_questions'], again['export_origin_questions'])
        self.assertEqual(first['export_origin_questions']['scope'], 'export_origin_questions')
        self.assertFalse(first['export_origin_questions']['can_send'])
        self.assertEqual(self.base.snapshot(), before)

    def test_ocr_scenario_and_trader_country_are_not_export_confirmation(self):
        draft = SimpleNamespace(id=1, extracted_data={'scenario': 'EXPORT', 'seller_country': 'LT', 'buyer_country': 'UZ'})
        self.assertEqual(subject._export_context(None, draft, 1), 'unconfirmed')

    def test_only_verified_same_client_saved_form_link_confirms_export(self):
        draft = SimpleNamespace(id=1)
        db = MagicMock()
        with patch.object(saved_forms, '_ledger', return_value={'items': [{'record_id': 8}]}), patch.object(saved_forms, '_verified_row', return_value=None):
            self.assertEqual(subject._export_context(db, draft, 1), 'unconfirmed')
        with patch.object(saved_forms, '_ledger', return_value={'items': [{'record_id': 8}]}), patch.object(saved_forms, '_verified_row', return_value={'record_id':8}) as verified:
            self.assertEqual(subject._export_context(db, draft, 1), 'verified_export')
            verified.assert_called_once_with(db, {'record_id':8}, 1, 1)

    def test_missing_origin_is_prepared_with_existing_current_context_no_receipt_write(self):
        result, registry = source()
        binding = {'source_fingerprint': 'a'*64, 'registry_revision': 1, 'goods_revision': 2}
        with patch.object(subject, '_export_context', return_value='verified_export'):
            value = subject._origin_question_preview(None, SimpleNamespace(id=1, extracted_data={}), 1,
                result, {'documents': registry}, {'lines': []}, binding)
        self.assertEqual(len(value['questions']), 1)
        self.assertEqual(value['questions'][0]['invoice_line_id'], 'line0')
        self.assertFalse(value['questions'][0]['requires_export_confirmation'])

    def test_existing_answer_suppresses_only_exact_current_item_and_origin_receipt(self):
        result, registry = source()
        binding = {'source_fingerprint': 'a'*64, 'registry_revision': 1, 'goods_revision': 2}
        line = {'line_id': 'saved-1', 'origin': 'LT'}
        entry = {'request': {'action':'answer','fields':['origin'],'line_id':'saved-1','task_id':result['tasks'][0]['task_id']},
            'binding': {**binding,'proposal_fingerprint':result['proposal_fingerprint'],'line_sha256':answers._hash(line),'automation_snapshot_id':'c'*64,'goods_receipt_sha256':'b'*64},
            'task': {'subject_id':'line0'}}
        for change, expected in [(None,0), ('goods_revision',1), ('source_fingerprint',1), ('line_sha256',1), ('proposal_fingerprint',1), ('automation_snapshot_id',1), ('goods_receipt_sha256',1)]:
            receipt = deepcopy(entry)
            if change: receipt['binding'][change] = 99 if change=='goods_revision' else '0'*64
            with patch.object(answers, '_load', return_value={'version':1,'revision':1,'entries':[receipt]}), patch.object(subject, '_export_context', return_value='verified_export'), patch.object(jobs, '_load', return_value={'snapshots':[{'snapshot_id':'c'*64}]}):
                value = subject._origin_question_preview(None,None,1,result,{'documents':registry},{'lines':[line],'history':[{'receipt_sha256':'b'*64}]},binding)
            self.assertEqual(len(value['questions']), expected, change)

    def test_changed_answer_history_during_read_fails_closed_without_writes(self):
        before = self.base.snapshot()
        original = answers._load
        calls = 0
        def changed(*args):
            nonlocal calls
            value = original(*args); calls += 1
            if calls > 1:value = {**value, 'revision': value['revision']+1}
            return value
        with patch.object(answers, '_load', side_effect=changed):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                subject.inspect_reconciliation(1,1)
        self.assertEqual(self.base.snapshot(), before)

    def test_current_origin_answer_does_not_hide_unresolved_certificate_relation_or_loading_date(self):
        result, registry = source()
        binding = {'source_fingerprint':'a'*64,'registry_revision':1,'goods_revision':2}
        # Country LT has a complete, current answer receipt, e.g. accepted from
        # the export veterinary source. A separate B/N certificate still needs
        # its relation and differing loading date reviewed independently.
        line = {'line_id':'saved-1','origin':'LT'}
        entry = {'request':{'action':'answer','fields':['origin'],'line_id':'saved-1',
                            'task_id':result['tasks'][0]['task_id']},
            'binding':{**binding,'proposal_fingerprint':result['proposal_fingerprint'],
                'line_sha256':answers._hash(line),'automation_snapshot_id':'c'*64,'goods_receipt_sha256':'b'*64},
            'task':{'subject_id':'line0'}}
        before_db = self.base.snapshot()
        for confirmed in (False,True):
            documents=deepcopy(registry)
            documents[0]['issue_date']='2026-10-27'
            documents.append({'logical_id':'origin-cert','document_id':2,'page_start':3,'page_end':3,
                'document_kind':'origin_certificate','document_number':'B/N','confirmed':confirmed,
                'document_date':'2026-10-09','document_date_role':'loading'})
            before=deepcopy((result,documents,line,entry))
            with self.subTest(confirmed=confirmed), \
                    patch.object(answers,'_load',return_value={'version':1,'revision':1,'entries':[entry]}), \
                    patch.object(subject,'_export_context',return_value='verified_export'), \
                    patch.object(jobs,'_load',return_value={'snapshots':[{'snapshot_id':'c'*64}]}):
                value=subject._origin_question_preview(None,None,1,result,{'documents':documents},
                    {'lines':[line],'history':[{'receipt_sha256':'b'*64}]},binding)
            self.assertEqual(len(value['questions']),1)
            question=value['questions'][0]
            self.assertEqual(question['question_kind'],'origin_document_review')
            self.assertIn('sertifikato ryšį',question['question'])
            self.assertNotIn('Prašome nurodyti šios prekės kilmės šalį',question['question'])
            if confirmed:
                self.assertIn('2026-10-09',question['question'])
                self.assertIn('2026-10-27',question['question'])
                self.assertIn('datų skirtumą',question['question'])
            self.assertEqual((result,documents,line,entry),before)
        self.assertEqual(self.base.snapshot(),before_db)

    def test_changed_task_snapshot_during_read_fails_closed_without_writes(self):
        before = self.base.snapshot()
        original = jobs._load
        calls = 0
        def changed(*args):
            nonlocal calls
            value = original(*args); calls += 1
            if calls > 1:value = {**value, 'snapshots': [{'snapshot_id':'f'*64}]}
            return value
        with patch.object(jobs, '_load', side_effect=changed):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                subject.inspect_reconciliation(1,1)
        self.assertEqual(self.base.snapshot(), before)
