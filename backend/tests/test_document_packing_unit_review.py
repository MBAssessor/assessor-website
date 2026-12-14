"""Real isolated PG13 goods/history/link integration; no application fixtures."""
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
import os
import unittest
from pydantic import ValidationError
from sqlalchemy import select
from app.models import User, OrderDraft
from app.models.document_ingest import DocumentIngest
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods, preview, reviews, document_links as links
from app.domain.document_register import packing_allocation as allocation
from app.domain.document_register.packing_analysis import analyze_packing
from test_document_packing_analysis import comma_fixture
from test_document_layout_tables import context, word
from test_document_register_reviews import DocumentRegisterReviewTests
from test_document_links import link_payload


class PackingUnitReviewTests(unittest.TestCase):
    def setUp(self):
        if not os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            self.skipTest('Requires random private PG13 schema')
        self.helper = DocumentRegisterReviewTests(); self.helper.setUp()
        self.addCleanup(self.helper.doCleanups); self.fixture = self.helper.fixture
        _, _, first_layout = comma_fixture(unit='kr')
        specs = [(w['text'], w['left'], w['top'], w['width'], w['height'], w['confidence']) for w in first_layout['words']]
        specs = [word('Packing', 1, 1), word('List', 40, 1), word('No:', 80, 1), word('PACK-1', 115, 1)] + specs
        review, _, layout = context([specs, [word('Commercial', 1, 1), word('Invoice', 80, 1),
            word('No:', 145, 1), word('INV-002', 180, 1)]])
        self.helper.helper.seed_review(1, [review['text'][p['start']:p['end']] for p in review['pages']])
        with self.fixture.sessions() as db:
            receipt = db.scalar(select(DocumentIngest))
            layout['source_sha256'] = receipt.sha256
            receipt.extraction = {**receipt.extraction, 'layout_v1': layout}; db.commit()
        self.registry = self.helper.save(self.helper.payload())
        self.link = links.record_link(1, 1, link_payload(self.registry))
        self.invoice = next(d for d in self.registry['documents'] if d['document_kind'] == 'invoice')
        self.packing = next(d for d in self.registry['documents'] if d['document_kind'] == 'packing_list')
        self.initial = {'request_id': str(uuid4()), 'expected_revision': 0,
            'expected_registry_revision': self.registry['revision'], 'expected_source_fingerprint': self.registry['source_fingerprint'],
            'reviewed': True, 'reason': 'Synthetic saved INV row', 'lines': [{
                'line_id': str(uuid4()), 'logical_document_id': self.invoice['logical_id'], 'description': 'Synthetic goods',
                'line_amount': '1', 'currency': 'EUR', 'net_weight': '1800', 'mass_unit': 'kg',
                'manual_reason': 'Synthetic original invoice reviewed'}],
            'invoice_totals': [{'logical_document_id': self.invoice['logical_id'], 'currency': 'EUR',
                'goods_total': '1', 'manual_reason': 'Synthetic invoice total'}]}
        self.saved = goods.save_goods(1, 1, self.initial)
        with self.fixture.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1, lock=False)
            doc = docs[0]; current_review, receipt = preview._source(db, draft, doc, client)
            self.analysis = analyze_packing(current_review, {'logical_document_id': self.packing['logical_id'],
                'document_id': doc.id, 'source_sha256': doc.sha256, 'document_kind': 'packing_list',
                'page_start': 1, 'page_end': 1}, receipt.extraction['layout_v1'])

    def payload(self):
        result = deepcopy(self.initial)
        result.update(request_id=str(uuid4()), expected_revision=1, lines=deepcopy(self.saved['lines']))
        line = result['lines'][0]; analysis = self.analysis
        line.update(gross_weight='1860.25', manual_reason='All physical pallets reviewed against saved INV',
            packages=[{'package_id': f"pallet:{analysis['source_sha256'][:16]}:{row['package_id']}",
                'type_code': 'PX', 'count': 1, 'marks': row['package_id'], 'parent_package_id': None} for row in analysis['rows']],
            packing_allocation={'version': 1, 'packing_logical_id': self.packing['logical_id'],
                'source_sha256': analysis['source_sha256'], 'source_fingerprint': result['expected_source_fingerprint'],
                'packing_review_fingerprint': analysis['review_fingerprint'], 'registry_revision': result['expected_registry_revision'],
                'goods_revision': 1, 'link_revision': self.link['revision'], 'link_receipt_sha256': self.link['links'][0]['receipt_sha256'],
                'unit': 'kg', 'unit_reviewed': True, 'original_page': 1, 'reason': 'Printed kg visually confirmed on original'})
        return result

    def snapshot(self):
        return self.helper.helper.snapshot()

    def test_save_records_manual_unit_once_without_rewriting_ocr_and_exact_replay(self):
        before = self.snapshot(); request = self.payload()
        result = goods.save_goods(1, 1, request)
        decision = result['report']['packing_unit_decisions'][0]
        self.assertEqual(decision['actor_id'], 1); self.assertFalse(decision['is_ocr_fact'])
        self.assertEqual(decision['kind'], 'operator_original_unit_review')
        self.assertEqual(decision['unit'], 'kg'); self.assertEqual(decision['physical_package_count'], 2)
        self.assertEqual(before[1:3], self.snapshot()[1:3])
        self.assertEqual(self.snapshot()[3], before[3]+1)
        after = self.snapshot(); replay = goods.save_goods(1, 1, request)
        self.assertEqual(replay['operation_receipt'], result['operation_receipt']); self.assertEqual(after, self.snapshot())
        # No new operator decision is fabricated on a later unchanged save.
        later = deepcopy(request); later.update(request_id=str(uuid4()), expected_revision=2)
        kept = goods.save_goods(1, 1, later)
        self.assertEqual(kept['report']['packing_unit_decisions'], result['report']['packing_unit_decisions'])

    def test_source_link_registry_goods_and_analysis_changes_reject_without_write(self):
        for key, value in [('source_sha256', '0'*64), ('source_fingerprint', '0'*64),
                ('packing_review_fingerprint', '0'*64), ('registry_revision', 7), ('goods_revision', 7),
                ('link_revision', 7), ('link_receipt_sha256', '0'*64), ('original_page', 2)]:
            body = self.payload(); body['lines'][0]['packing_allocation'][key] = value; before = self.snapshot()
            with self.subTest(key=key), self.assertRaises(packages.DeclarationAttachmentConflictError):
                goods.save_goods(1, 1, body)
            self.assertEqual(before, self.snapshot())

    def test_missing_manual_review_false_alias_and_actor_forgery_rejected(self):
        for changes in [{'unit_reviewed': False}, {'unit_reviewed': 1}, {'version': True}, {'actor_id': 9}, {'reason': 'x'}, {'original_page': 21}]:
            body = self.payload(); body['lines'][0]['packing_allocation'].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValidationError): goods.save_goods(1, 1, body)

    def test_same_packing_document_cannot_be_allocated_to_two_fresh_goods_lines(self):
        body=self.payload(); other=deepcopy(body['lines'][0]); other['line_id']=str(uuid4())
        body['lines'].append(other); body['invoice_totals'][0]['goods_total']='2'; before=self.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError): goods.save_goods(1,1,body)
        self.assertEqual(before,self.snapshot())

    def test_carried_old_plus_new_allocation_cannot_double_the_same_document(self):
        first=self.payload(); goods.save_goods(1,1,first)
        body=deepcopy(first); body.update(request_id=str(uuid4()),expected_revision=2)
        other=deepcopy(body['lines'][0]); other['line_id']=str(uuid4()); other['packing_allocation']['goods_revision']=2
        body['lines'].append(other); body['invoice_totals'][0]['goods_total']='2'; before=self.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError): goods.save_goods(1,1,body)
        self.assertEqual(before,self.snapshot())

    def test_partial_rows_wrong_mass_or_foreign_actor_never_authorized(self):
        for mutate in [lambda line: line.update(gross_weight='1801'), lambda line: line['packages'].pop()]:
            body=self.payload(); mutate(body['lines'][0]); before=self.snapshot()
            with self.assertRaises(packages.DeclarationAttachmentConflictError): goods.save_goods(1, 1, body)
            self.assertEqual(before,self.snapshot())
        with self.assertRaises(packages.DeclarationAttachmentAccessError): goods.save_goods(1, 2, self.payload())

    def test_revocation_during_validation_rolls_back_decision(self):
        actual = goods.validate_allocations; changed = False
        def validate(*args, **kwargs):
            nonlocal changed
            result = actual(*args, **kwargs)
            if not changed:
                changed = True
                with self.fixture.sessions() as db: db.get(User, 1).is_active=False; db.commit()
            return result
        before = self.snapshot()
        with patch.object(goods, 'validate_allocations', side_effect=validate):
            with self.assertRaises(packages.DeclarationAttachmentAccessError): goods.save_goods(1, 1, self.payload())
        self.assertEqual(before,self.snapshot())
