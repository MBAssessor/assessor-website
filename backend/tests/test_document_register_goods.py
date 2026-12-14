"""Synthetic shipment worksheet tests using existing isolated fixture only."""
from copy import deepcopy
from uuid import uuid4
from unittest.mock import patch
import unittest

from pydantic import ValidationError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.models import User
from sqlalchemy import event
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from datetime import timedelta
from app.models.document_ingest import DocumentIngest

import test_document_register_reviews as fixtures
from app.domain.document_register import goods, preview
from app.domain.declarations import attachment_packager as packages


class DocumentRegisterGoodsTests(unittest.TestCase):
    def test_retired_price_warning_projection_preserves_historical_report(self):
        stored={'warnings':[{'code':'quantity_price_differs_from_line_amount','line_id':'legacy'}],
                'arithmetic_consistent':False,'original_lines':[{'unit_price':'999','line_amount':'1'}]}
        before=deepcopy(stored)
        active=goods._active_report(stored)
        self.assertTrue(active['arithmetic_consistent'])
        self.assertEqual(active['warnings'],[])
        self.assertEqual(stored,before)
        stored['warnings'].append({'code':'invoice_mismatch'})
        self.assertFalse(goods._active_report(stored)['arithmetic_consistent'])

    def test_http_origin_error_codes_and_exact_replay(self):
        app = FastAPI()
        app.include_router(router, prefix='/api/admin/order_drafts')
        with self.helper.fixture.sessions() as db:
            actor = db.get(User, 1); _ = actor.role; db.expunge(actor)
        app.dependency_overrides[get_current_user] = lambda: actor
        base = '/api/admin/order_drafts/1/document_register/goods'
        headers = {'Origin':'http://testserver', 'X-Document-Register-Action':'goods'}
        payload = self.payload()
        with TestClient(app) as client:
            self.assertEqual(client.post(base,json=payload).status_code,403)
            saved = client.post(base,json=payload,headers=headers)
            self.assertEqual(saved.status_code,200,saved.text)
            replay = client.post(base,json=payload,headers=headers)
            self.assertEqual(replay.json()['operation_receipt'], saved.json()['operation_receipt'])
            conflict = client.post(base,json=self.payload(),headers=headers)
            self.assertEqual(conflict.status_code,409)
            self.assertEqual(conflict.json()['detail'],'document_goods_revision_changed')
            invalid = self.payload(expected_revision=1)
            invalid['lines'].append(deepcopy(invalid['lines'][0]))
            bad = client.post(base,json=invalid,headers=headers)
            self.assertEqual(bad.status_code,422)
            self.assertEqual(bad.json()['detail'],'document_register_validation_failed')
            pdf = client.get('/api/admin/order_drafts/1/document_register/pdf_lines')
            self.assertEqual(pdf.status_code,200,pdf.text)
            self.assertFalse(pdf.json()['complete'])

    def setUp(self):
        self.helper = fixtures.DocumentRegisterReviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.saved = self.helper.save(self.helper.payload())
        self.invoice = next(row for row in self.saved['documents'] if row['document_kind'] == 'invoice')

    def payload(self, **changes):
        payload = {'request_id': str(uuid4()), 'expected_revision': 0,
            'expected_registry_revision': self.saved['revision'],
            'expected_source_fingerprint': self.saved['source_fingerprint'], 'reviewed': True,
            'reason': 'Synthetic staff worksheet', 'groups': [],
            'lines': [{'line_id': str(uuid4()), 'logical_document_id': self.invoice['logical_id'],
                'description': 'Synthetic product', 'quantity': '3', 'unit': 'pcs',
                'unit_price': '0.1', 'line_amount': '0.3', 'currency': 'EUR',
                'net_weight': '2.5', 'mass_unit': 'kg', 'field_provenance': {},
                'manual_reason': 'Synthetic original reviewed manually'}],
            'invoice_totals': [{'logical_document_id': self.invoice['logical_id'], 'currency': 'EUR',
                'goods_total': '0.3', 'manual_reason': 'Synthetic invoice total reviewed'}]}
        payload.update(changes)
        return payload

    def test_decimal_exact_originals_preserved_and_one_audit(self):
        before = self.helper.helper.snapshot()
        result = goods.save_goods(1, 1, self.payload())
        self.assertTrue(result['report']['arithmetic_consistent'])
        self.assertEqual(result['report']['invoice_reconciliation'][0]['line_amount_sum'], '0.3')
        self.assertEqual(result['report']['net_weight_kg'], '2.5')
        self.assertTrue(result['report']['contains_manual_values'])
        self.assertFalse(result['report']['provenance_verified'])
        self.assertFalse(result['can_apply'] or result['ready_for_submission'] or result['report']['complete'])
        after = self.helper.helper.snapshot()
        self.assertEqual(before[0]['summary'], after[0]['summary'])
        self.assertEqual(before[1:3], after[1:3])
        self.assertEqual(before[3] + 1, after[3])

    def test_mismatch_recorded_but_never_complete(self):
        payload = self.payload()
        payload['invoice_totals'][0]['goods_total'] = '0.4'
        result = goods.save_goods(1, 1, payload)
        self.assertFalse(result['report']['arithmetic_consistent'])
        self.assertFalse(result['report']['complete'])
        self.assertEqual(result['report']['invoice_reconciliation'][0]['status'], 'mismatch')

    def test_replay_original_receipt_after_later_edit(self):
        payload = self.payload()
        first = goods.save_goods(1, 1, payload)
        second = deepcopy(payload)
        second.update(request_id=str(uuid4()), expected_revision=1, reason='Another manual review')
        goods.save_goods(1, 1, second)
        before = self.helper.helper.snapshot()
        replay = goods.save_goods(1, 1, payload)
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['operation_receipt'], first['operation_receipt'])
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_bad_provenance_rejected_even_when_manual_reason_present(self):
        payload = self.payload()
        payload['lines'][0]['field_provenance'] = {'description': {
            'document_id': 1, 'page': 2, 'start': 0, 'end': 3, 'raw_value': 'BAD'}}
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            goods.save_goods(1, 1, payload)

    def test_unknown_float_boolean_and_decimal_limits_rejected(self):
        cases = []
        value = self.payload(); value['extra'] = True; cases.append(value)
        value = self.payload(); value['lines'][0]['line_amount'] = 0.3; cases.append(value)
        value = self.payload(); value['reviewed'] = 1; cases.append(value)
        value = self.payload(); value['lines'][0]['conditions'] = {'rate': 1.1}; cases.append(value)
        value = self.payload(); value['lines'][0]['line_amount'] = '1\n'; cases.append(value)
        for value in cases:
            with self.subTest(value=value), self.assertRaises((ValidationError, ValueError)):
                goods.save_goods(1, 1, value)

    def test_foreign_client_denied(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            goods.save_goods(1, 2, self.payload())

    def test_audit_failure_rolls_back(self):
        before = self.helper.helper.snapshot()
        def fail(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().lower().startswith('insert into audit_log'):
                raise RuntimeError('Synthetic goods audit failure')
        event.listen(self.helper.fixture.engine, 'before_cursor_execute', fail)
        try:
            with self.assertRaisesRegex(RuntimeError, 'goods audit failure'):
                goods.save_goods(1, 1, self.payload())
        finally:
            event.remove(self.helper.fixture.engine, 'before_cursor_execute', fail)
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_stale_registry_revision_and_goods_revision(self):
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            goods.save_goods(1, 1, self.payload(expected_registry_revision=2))
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            goods.save_goods(1, 1, self.payload(expected_revision=1))

    def test_analyze_does_not_persist(self):
        before = self.helper.helper.snapshot()
        result = goods.analyze_goods(1, 1, self.payload())
        self.assertTrue(result['report']['arithmetic_consistent'])
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_missing_source_or_reason_and_wrong_invoice_rejected(self):
        payload = self.payload()
        payload['lines'][0]['manual_reason'] = None
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            goods.save_goods(1, 1, payload)
        payload = self.payload()
        payload['lines'][0]['logical_document_id'] = next(row['logical_id'] for row in self.saved['documents'] if row['document_kind'] == 'cmr')
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            goods.save_goods(1, 1, payload)

    def test_valid_citation_is_bound_to_confirmed_page(self):
        with self.helper.fixture.sessions() as db:
            source = db.scalar(select(DocumentIngest)).extraction['review']
        raw = 'INV-002'
        start = source['text'].index(raw)
        payload = self.payload()
        payload['lines'][0]['field_provenance'] = {'description': {
            'document_id': 1, 'page': 2, 'start': start, 'end': start + len(raw), 'raw_value': raw}}
        result = goods.save_goods(1, 1, payload)
        proof = result['report']['original_lines'][0]['source']['field_provenance']['description']
        self.assertEqual(proof['source_sha256'], source['source_sha256'])

    def test_changed_source_revokes_current_state_and_save(self):
        payload = self.payload()
        goods.save_goods(1, 1, payload)
        with self.helper.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.updated_at = job.updated_at + timedelta(seconds=1)
            db.commit()
        self.assertFalse(goods.inspect_goods(1, 1)['source_current'])
        payload.update(request_id=str(uuid4()), expected_revision=1)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            goods.save_goods(1, 1, payload)

    def test_stale_source_exact_replay_keeps_original_receipt(self):
        payload = self.payload()
        saved = goods.save_goods(1, 1, payload)
        with self.helper.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.updated_at = job.updated_at + timedelta(seconds=1)
            db.commit()
        result = goods.save_goods(1, 1, payload)
        self.assertEqual(result['operation_receipt'], saved['operation_receipt'])
        self.assertFalse(result['source_current'])

    def test_explicit_homogeneous_group_and_no_implicit_grouping(self):
        payload = self.payload()
        first = payload['lines'][0]
        first.update(origin='LT', hs_code='010121', conditions={'procedure': 'staff reviewed'})
        second = deepcopy(first)
        second['line_id'] = str(uuid4())
        payload['lines'].append(second)
        payload['invoice_totals'][0]['goods_total'] = '0.6'
        payload['groups'] = [{'group_id': 'staff-group-1', 'line_ids': [first['line_id'], second['line_id']],
            'reviewed_conditions': True, 'reason': 'Reviewed compatible conditions'}]
        result = goods.save_goods(1, 1, payload)
        self.assertEqual(result['report']['groups'][0]['line_amount_sum'], '0.6')
        self.assertEqual(result['report']['groups'][0]['quantity_sum'], '6')
        self.assertEqual(result['report']['net_weight_kg'], '5')
        self.assertFalse(result['report']['groups'][0]['legal_validity_confirmed'])
        payload['groups'] = []
        payload.update(expected_revision=1, request_id=str(uuid4()))
        result = goods.save_goods(1, 1, payload)
        self.assertEqual(result['report']['groups'], [])
        self.assertEqual(len(result['report']['ungrouped_line_ids']), 2)

    def test_unknown_or_missing_group_conditions_cannot_be_aggregated(self):
        payload = self.payload()
        line = payload['lines'][0]
        payload['groups'] = [{'group_id': 'staff-group-1', 'line_ids': [line['line_id']],
            'reviewed_conditions': True, 'reason': 'Reviewed compatible conditions'}]
        before = self.helper.helper.snapshot()
        with self.assertRaises(ValueError):
            goods.save_goods(1, 1, payload)
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_receipt_replay_does_not_require_source_locks_or_availability(self):
        payload = self.payload()
        saved = goods.save_goods(1, 1, payload)
        before = self.helper.helper.snapshot()
        errors = [packages.DeclarationAttachmentValidationError(['document_register_review_budget']),
            packages.DeclarationAttachmentConflictError('document_source_unavailable'),
            SQLAlchemyError('Synthetic busy source'), OSError('Synthetic unavailable original')]
        for error in errors:
            with self.subTest(error=type(error).__name__), patch.object(preview, 'inspect_register_in_session', side_effect=error) as probe:
                replay = goods.save_goods(1, 1, payload)
                self.assertTrue(replay['replayed'])
                self.assertFalse(replay['source_current'] or replay['can_edit'])
                self.assertEqual(saved['operation_receipt'], replay['operation_receipt'])
                self.assertNotIn('lock_sources', probe.call_args.kwargs)
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_reused_receipt_conflicts_before_source_io(self):
        payload = self.payload()
        goods.save_goods(1, 1, payload)
        with patch.object(preview, 'inspect_register_in_session', side_effect=AssertionError('source IO')):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                goods.save_goods(1, 1, dict(payload, reason='Different intent'))

    def cited_payload(self):
        self.helper.helper.seed_review(1, ['CMR\nDocument No: CMR-001\nProduct 3 pcs 0.1 0.3 EUR LT',
            'Commercial Invoice\nInvoice No: INV-002\nProduct 3 pcs 0.1 0.3 EUR',
            'Commercial Invoice\nInvoice No: INV-003\nProduct 3 pcs 0.1 0.3 EUR'])
        self.saved = self.helper.save(self.helper.payload(revision=1))
        self.invoice = next(row for row in self.saved['documents'] if row['document_kind'] == 'invoice')
        payload = self.payload()
        line = payload['lines'][0]
        line.update(description='Product', net_weight=None, mass_unit=None, manual_reason=None)
        with self.helper.fixture.sessions() as db:
            self.review = deepcopy(db.scalar(select(DocumentIngest)).extraction['review'])
        for field in ('description', 'quantity', 'unit', 'unit_price', 'line_amount', 'currency'):
            line['field_provenance'][field] = self.citation(line[field], 2)
        return payload

    def citation(self, value, page_number):
        page = next(page for page in self.review['pages'] if page['page'] == page_number)
        start = self.review['text'].index(value, page['start'], page['end'])
        return {'document_id': 1, 'page': page_number, 'start': start, 'end': start + len(value), 'raw_value': value}

    def test_commercial_fields_require_selected_invoice_segment_or_manual_relationship_reason(self):
        payload = self.cited_payload()
        before = self.helper.helper.snapshot()
        for page_number in (1, 3):
            for field in ('description', 'quantity', 'unit', 'line_amount', 'currency'):
                changed = deepcopy(payload)
                changed['lines'][0]['field_provenance'][field] = self.citation(changed['lines'][0][field], page_number)
                with self.subTest(field=field, page=page_number), self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'invoice_relationship_reason_required'):
                    goods.save_goods(1, 1, changed)
        self.assertEqual(before, self.helper.helper.snapshot())
        result = goods.save_goods(1, 1, payload)
        self.assertTrue(result['report']['citations_validated'])

    def test_supporting_certificate_values_require_manual_relationship_reason(self):
        payload = self.cited_payload()
        line = payload['lines'][0]
        line['origin'] = 'LT'
        line['field_provenance']['origin'] = self.citation('LT', 1)
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'invoice_relationship_reason_required'):
            goods.save_goods(1, 1, payload)
        line['manual_reason'] = 'Staff matched supporting document to this invoice line'
        result = goods.save_goods(1, 1, payload)
        self.assertTrue(result['report']['citations_validated'])
        self.assertTrue(result['report']['contains_manual_values'])
        self.assertFalse(result['report']['provenance_verified'])


if __name__ == '__main__':
    unittest.main()
