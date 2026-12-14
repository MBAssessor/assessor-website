"""Additive worksheet model and immutable pre-extension receipt compatibility."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.domain.document_register import goods, reviews


LINE = '00000000-0000-4000-8000-000000000001'
INVOICE = '00000000-0000-4000-8000-000000000002'
REQUEST = '00000000-0000-4000-8000-000000000003'


def legacy_line():
    # Exact shape of the old GoodsLine dump, including all old null defaults.
    return {'line_id': LINE, 'logical_document_id': INVOICE, 'description': 'Goods',
            'quantity': None, 'unit': None, 'unit_price': None, 'line_amount': '1',
            'currency': 'EUR', 'origin': None, 'hs_code': None, 'net_weight': None,
            'mass_unit': None, 'conditions': None, 'field_provenance': {},
            'manual_reason': 'Manually checked original'}


def legacy_request():
    return {'request_id': REQUEST, 'expected_revision': 0, 'expected_registry_revision': 1,
            'expected_source_fingerprint': 'a' * 64, 'reviewed': True, 'reason': 'Checked original',
            'lines': [legacy_line()], 'invoice_totals': [{'logical_document_id': INVOICE,
                'currency': 'EUR', 'goods_total': '1', 'field_provenance': None,
                'manual_reason': 'Checked original'}], 'groups': []}


class GoodsPackageModelTests(unittest.TestCase):
    def test_legacy_serialized_request_is_unchanged_including_old_null_defaults(self):
        request = legacy_request()
        self.assertEqual(goods.GoodsSaveIn.model_validate(request).model_dump(mode='json'), request)
        self.assertEqual(goods.GoodsLine.model_validate(legacy_line()).model_dump(mode='json'), legacy_line())
        self.assertEqual(goods.GoodsLine.model_validate({**legacy_line(), 'gross_weight': None,
            'packages': None}).model_dump(mode='json'), legacy_line())

    def test_old_hash_chained_ledger_validates_without_rewrite(self):
        draft = SimpleNamespace(id=19, extracted_data={})
        request = legacy_request()
        entry = {'revision': 1, 'draft_id': 19, 'client_id': 1, 'actor_id': 1,
                 'recorded_at': '2026-10-26T12:00:00+00:00', 'request': request,
                 'report': {'scope': 'historical-report-preserved'},
                 'intent_sha256': goods._intent(draft, 1, 1, request),
                 'previous_receipt_sha256': None}
        entry['receipt_sha256'] = reviews._bounded(entry)
        ledger = {'version': 1, 'revision': 1, 'entries': [entry]}
        draft.extracted_data = {goods.KEY: deepcopy(ledger)}
        self.assertEqual(goods._ledger(draft, 1), ledger)
        self.assertEqual(draft.extracted_data[goods.KEY], ledger)

    def test_explicit_gross_and_package_roundtrip(self):
        item = {**legacy_line(), 'gross_weight': '1.250000', 'mass_unit': 'kg',
                'packages': [{'package_id': 'PALLET-1', 'type_code': 'PX', 'count': 1,
                              'marks': 'A1', 'parent_package_id': None}]}
        self.assertEqual(goods.GoodsLine.model_validate(item).model_dump(mode='json'), item)
        self.assertEqual(goods.GoodsLine.model_validate(item).gross_weight, '1.250000')

    def test_gross_requires_kg_and_must_cover_net(self):
        for changes in ({'gross_weight': '1'}, {'gross_weight': '1', 'mass_unit': 'g'},
                        {'gross_weight': '1', 'net_weight': '2', 'mass_unit': 'kg'},
                        {'gross_weight': 1.0, 'mass_unit': 'kg'}, {'mass_unit': 'kg'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                goods.GoodsLine.model_validate({**legacy_line(), **changes})

    def test_packages_are_bounded_strict_and_do_not_mean_official_validation(self):
        valid = {'package_id': 'PALLET-1', 'type_code': 'EURO pallet', 'count': 23}
        self.assertEqual(goods.GoodsPackage.model_validate(valid).type_code, 'EURO pallet')
        for changes in ({'count': True}, {'count': 0}, {'package_id': 'bad id'},
                        {'parent_package_id': 'PALLET-1'}, {'count': 1.5}, {'count': 1_000_000_001}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                goods.GoodsPackage.model_validate({**valid, **changes})
        with self.assertRaises(ValueError):
            goods.GoodsLine.model_validate({**legacy_line(), 'packages': [valid, valid]})

    def test_adapter_reports_legacy_unknown_and_explicit_package_values(self):
        state = {'revision': 1, 'source_current': True}
        registry = {INVOICE: {'document_kind': 'invoice', 'document_id': 40,
                              'page_start': 2, 'page_end': 2}}
        source = {'source_fingerprint': 'a' * 64, 'files': [{'document_id': 40, 'state': 'available'}]}
        request = legacy_request()
        with patch.object(goods, '_registry', return_value=(state, registry)):
            report = goods._report(None, SimpleNamespace(id=19), [], 1, source, request)
        self.assertIsNone(report['gross_weight_kg'])
        self.assertIsNone(report['package_summary']['total_root_count'])
        request['lines'][0].update({'gross_weight': '2', 'net_weight': '1', 'mass_unit': 'kg',
            'packages': [{'package_id': 'P1', 'count': 23, 'type_code': 'EURO pallet'}]})
        request = goods.GoodsSaveIn.model_validate(request).model_dump(mode='json')
        with patch.object(goods, '_registry', return_value=(state, registry)):
            report = goods._report(None, SimpleNamespace(id=19), [], 1, source, request)
        self.assertEqual(report['gross_weight_kg'], '2')
        self.assertEqual(report['net_weight_kg'], '1')
        self.assertEqual(report['package_summary']['total_root_count'], 23)
        self.assertFalse(report['provenance_verified'])
        self.assertTrue(report['contains_manual_values'])

    def test_new_request_ledger_roundtrip_and_tampering_remains_detected(self):
        draft = SimpleNamespace(id=19, extracted_data={})
        request = legacy_request()
        request['lines'][0].update({'gross_weight': '2', 'mass_unit': 'kg',
            'packages': [{'package_id': 'P1', 'count': 1, 'type_code': 'PX'}]})
        request = goods.GoodsSaveIn.model_validate(request).model_dump(mode='json')
        entry = {'revision': 1, 'draft_id': 19, 'client_id': 1, 'actor_id': 1,
                 'recorded_at': '2026-10-28T12:00:00+00:00', 'request': request,
                 'report': {'scope': 'report-preserved'},
                 'intent_sha256': goods._intent(draft, 1, 1, request),
                 'previous_receipt_sha256': None}
        entry['receipt_sha256'] = reviews._bounded(entry)
        ledger = {'version': 1, 'revision': 1, 'entries': [entry]}
        draft.extracted_data = {goods.KEY: deepcopy(ledger)}
        self.assertEqual(goods._ledger(draft, 1), ledger)
        draft.extracted_data[goods.KEY]['entries'][0]['request']['lines'][0]['packages'][0]['count'] = 2
        with self.assertRaisesRegex(Exception, 'document_goods_history_invalid'):
            goods._ledger(draft, 1)


if __name__ == '__main__':
    unittest.main()
