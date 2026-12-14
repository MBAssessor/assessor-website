"""Source-bound save/apply/group mapping through the isolated preparation fixture.

The existing fixture accepts only its private PG socket/schema or RAM SQLite.
No source/currentness/authentication seam is mocked by these tests.
"""
from copy import deepcopy
from uuid import uuid4
import json
import unittest

from sqlalchemy import text
from starlette.requests import Request

from app.api.v1.endpoints import record_templates as records_api
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods, reviews, shipment
from app.models import OrderDraft, User
import test_document_register_goods as fixtures
from test_document_shipment_save import record_tables


def child(node, tag):
    return next(item for item in node['children'] if item['tag'] == tag)


def leaf(node, *path):
    for tag in path:
        node = child(node, tag)
    return node['text']


class ShipmentIntegratedMappingTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.DocumentRegisterGoodsTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fx = self.base.helper.fixture
        self.base.saved = reviews.apply_review(1, 1, self.base.helper.apply_payload(self.base.saved))
        self.invoice = next(row for row in self.base.saved['documents'] if row['document_kind'] == 'invoice')

    def snapshot(self):
        return self.base.helper.helper.snapshot()

    def line(self, invoice=None, *, amount='0.3', quantity='3', net='2.5', gross='3', count=1, package_id=None):
        result = self.base.payload()['lines'][0]
        result.update(logical_document_id=(invoice or self.invoice)['logical_id'],
                      quantity=quantity, unit='kg', unit_price='0.1', line_amount=amount,
                      origin='LT', hs_code='02071410', net_weight=net, gross_weight=gross,
                      mass_unit='kg', conditions={'procedure': '10', 'previous_procedure': '00'},
                      packages=[{'package_id': package_id or str(uuid4()), 'type_code': 'PX',
                                 'count': count, 'marks': 'Synthetic reviewed packing', 'parent_package_id': None}])
        return result

    def save_goods(self, lines, totals, groups=None, *, expected_revision=0):
        body = self.base.payload(lines=lines, invoice_totals=totals, groups=groups or [],
                                 expected_revision=expected_revision)
        return goods.save_goods(1, 1, body)

    def total(self, invoice=None, amount='0.3', currency='EUR'):
        return {'logical_document_id': (invoice or self.invoice)['logical_id'], 'currency': currency,
                'goods_total': amount, 'manual_reason': 'Synthetic invoice total checked against source'}

    def shipment_payload(self, saved, values=None, line_ids=None):
        return {'request_id': str(uuid4()), 'expected_revision': 0,
                'expected_registry_revision': self.base.saved['revision'],
                'expected_goods_revision': saved['revision'],
                'expected_source_fingerprint': saved['source_fingerprint'],
                'line_ids': line_ids if line_ids is not None else [row['line_id'] for row in saved['lines']],
                'fields': [{'field': name, 'value': value,
                            'logical_document_id': self.invoice['logical_id'],
                            'page': self.invoice['page_start'], 'reason': 'Synthetic shipment source reviewed'}
                           for name, value in (values or {}).items()],
                'reviewed': True, 'reason': 'Synthetic selected shipment scope reviewed'}

    def seed_two_invoices(self):
        # New OCR review and registry decisions are created via the existing
        # fixture/service paths; old decisions remain as history and go stale.
        self.base.helper.helper.seed_review(1, [
            'Commercial Invoice\nInvoice No: SYN-INV-A\nIssue date: 2026-10-24',
            'Commercial Invoice\nInvoice No: SYN-INV-B\nIssue date: 2026-10-25'])
        body = self.base.helper.payload(revision=self.base.saved['revision'])
        saved = self.base.helper.save(body)
        self.base.saved = reviews.apply_review(1, 1, self.base.helper.apply_payload(saved))
        invoices = [row for row in self.base.saved['documents'] if row['document_kind'] == 'invoice']
        self.assertEqual(len(invoices), 2)
        self.invoice = self.base.invoice = invoices[0]
        return invoices

    def test_legacy_goods_receipt_remains_unchanged_on_inspect_and_replay(self):
        body = self.base.payload()
        saved = goods.save_goods(1, 1, body)
        before = self.snapshot()
        with self.fx.sessions() as db:
            stored = deepcopy(db.get(OrderDraft, 1).extracted_data[goods.KEY])
        self.assertNotIn('gross_weight', stored['entries'][0]['request']['lines'][0])
        self.assertNotIn('packages', stored['entries'][0]['request']['lines'][0])
        read = goods.inspect_goods(1, 1)
        replay = goods.save_goods(1, 1, body)
        self.assertEqual(saved['operation_receipt'], replay['operation_receipt'])
        self.assertEqual(saved['lines'], read['lines'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(before, self.snapshot())
        with self.fx.sessions() as db:
            self.assertEqual(stored, db.get(OrderDraft, 1).extracted_data[goods.KEY])

    def test_reviewed_two_line_group_maps_one_stable_item_and_keeps_original_rows(self):
        lines = [self.line(count=1), self.line(amount='0.2', quantity='2', net='1.5', gross='2', count=2)]
        group = {'group_id': str(uuid4()), 'line_ids': [row['line_id'] for row in lines],
                 'reviewed_conditions': True, 'reason': 'Same code origin units and procedures checked'}
        before = self.snapshot()
        saved = self.save_goods(lines, [self.total(amount='0.5')], [group])
        after_goods = self.snapshot()
        self.assertEqual(before[1:3], after_goods[1:3])
        self.assertEqual(after_goods[3], before[3] + 1)
        self.assertEqual(saved['report']['package_summary']['total_root_count'], 3)
        applied = shipment.apply_shipment(1, 1, self.shipment_payload(saved, {
            'currency': 'EUR', 'total_amount': '0.5', 'net_weight': '4',
            'gross_weight': '5', 'package_count': '3'}))
        self.assertTrue(applied['current'])
        after_apply = self.snapshot()
        self.assertEqual(after_apply[3], after_goods[3] + 1)
        self.assertEqual(before[1:3], after_apply[1:3])
        proposal = shipment.build_shipment_proposal(1, 1, {'expected_revision': 1, 'reviewed': True})
        self.assertEqual(proposal, shipment.build_shipment_proposal(1, 1, {'expected_revision': 1, 'reviewed': True}))
        self.assertEqual(after_apply, self.snapshot())
        self.assertEqual(proposal['worksheet']['lines'], saved['lines'])
        self.assertEqual(len(proposal['worksheet']['lines']), 2)
        items = [node for node in child(proposal['declaration'], 'GoodsShipment')['children'] if node['tag'] == 'GoodsItem']
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(leaf(item, 'netMass'), '4')
        self.assertEqual(leaf(item, 'grossMass'), '5')
        self.assertEqual(leaf(item, 'countryOfOrigin'), 'LT')
        self.assertEqual(leaf(item, 'CommodityCode', 'harmonisedSystemSubheadingCode'), '020714')
        self.assertEqual(leaf(item, 'CommodityCode', 'combinedNomenclatureCode'), '10')
        packaging = [node for node in item['children'] if node['tag'] == 'Packaging']
        self.assertEqual(len(packaging), 2)
        self.assertEqual(sorted(leaf(node, 'numberOfPackages') for node in packaging), ['1', '2'])
        self.assertTrue(all(leaf(node, 'typeOfPackages') == 'PX' for node in packaging))
        gid = proposal['initial_goods_identity'][0]['goods_id']
        self.assertNotIn(gid, [row['line_id'] for row in lines])
        self.assertEqual(proposal['initial_mif_invoice'], [{'goods_id': gid, 'invoice_amount_text': '0.5'}])
        self.assertEqual(set(proposal['register_goods'][0]['source_line_ids']), set(group['line_ids']))
        self.assertFalse(proposal['ready_for_submission'])

    def test_shared_physical_package_rejects_omitted_associated_line_without_writes(self):
        lines = [self.line(package_id='SHARED-PALLET'), self.line(package_id='SHARED-PALLET')]
        saved = self.save_goods(lines, [self.total(amount='0.6')])
        self.assertEqual(saved['report']['package_summary']['total_root_count'], 1)
        before = self.snapshot()
        body = self.shipment_payload(saved, line_ids=[lines[0]['line_id']])
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'package_scope_incomplete'):
            shipment.apply_shipment(1, 1, body)
        self.assertEqual(before, self.snapshot())

    def test_multiple_invoice_same_currency_requires_full_aggregate_line_coverage(self):
        first, second = self.seed_two_invoices()
        lines = [self.line(first), self.line(second),
                 self.line(second, amount='0.1', quantity='1', net='0.5', gross='0.5')]
        saved = self.save_goods(lines, [self.total(first), self.total(second, amount='0.4')])
        values = {'currency': 'EUR', 'total_amount': '0.7', 'net_weight': '5.5', 'gross_weight': '6.5', 'package_count': '3'}
        body = self.shipment_payload(saved, values, line_ids=[row['line_id'] for row in lines[:2]])
        before = self.snapshot()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'aggregate_scope_incomplete'):
            shipment.apply_shipment(1, 1, body)
        self.assertEqual(before, self.snapshot())
        applied = shipment.apply_shipment(1, 1, self.shipment_payload(saved, values))
        self.assertTrue(applied['current'])
        proposal = shipment.build_shipment_proposal(1, 1, {'expected_revision': 1, 'reviewed': True})
        self.assertEqual(len(proposal['worksheet']['lines']), 3)
        self.assertEqual(len(proposal['initial_goods_identity']), 3)
        self.assertEqual(leaf(proposal['declaration'], 'totalAmountInvoiced'), '0.7')
        self.assertFalse(proposal['ready_for_submission'])

    def test_multiple_invoice_mixed_currency_is_not_summed_or_projected(self):
        first, second = self.seed_two_invoices()
        lines = [self.line(first), {**self.line(second), 'currency': 'USD'}]
        saved = self.save_goods(lines, [self.total(first), self.total(second, currency='USD')])
        self.assertTrue(saved['report']['arithmetic_consistent'])
        before = self.snapshot()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'one_invoice_currency_required'):
            shipment.apply_shipment(1, 1, self.shipment_payload(saved))
        self.assertEqual(before, self.snapshot())

    def test_group_actual_records_save_keeps_derived_identity_mif_and_source_members(self):
        record_tables(self.fx.engine)
        lines = [self.line(count=1), self.line(amount='0.2', quantity='2', net='1.5', gross='2', count=2)]
        group = {'group_id': str(uuid4()), 'line_ids': [row['line_id'] for row in lines],
                 'reviewed_conditions': True, 'reason': 'Group checked against both original invoice rows'}
        saved = self.save_goods(lines, [self.total(amount='0.5')], [group])
        shipment.apply_shipment(1, 1, self.shipment_payload(saved, {
            'currency': 'EUR', 'total_amount': '0.5', 'net_weight': '4',
            'gross_weight': '5', 'package_count': '3'}))
        proposal = shipment.build_shipment_proposal(1, 1, {'expected_revision': 1, 'reviewed': True})
        self.assertIsNone(proposal['register_goods'][0]['logical_document_id'])
        binding = proposal['binding']
        reference = {'source_kind': 'document_register_shipment', 'draft_id': 1,
            'expected_shipment_revision': binding['shipment_revision'],
            'expected_shipment_receipt_sha256': binding['shipment_receipt_sha256'],
            'expected_source_fingerprint': binding['source_fingerprint'],
            'expected_proposal_fingerprint': proposal['proposal_fingerprint'], 'reviewed_scope': True}
        payload = records_api.CustomsFormIn(profile_id=proposal['profile_id'],
            declaration=deepcopy(proposal['declaration']), request_id=uuid4(), preparation_source=reference,
            goods_identity_v1=proposal['initial_goods_identity'], mif_item_invoice_v1=proposal['initial_mif_invoice'])
        request = Request({'type': 'http', 'headers': [], 'client': ('127.0.0.1', 1234)})
        before = self.snapshot()
        with self.fx.sessions() as db:
            goods_before = deepcopy(db.get(OrderDraft, 1).extracted_data[goods.KEY])
            result = records_api.save_customs_form(payload, request, db, db.get(User, 1))
            dataset = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets')).scalar_one())
            source = dataset['metadata']['preparation_source_v1']['document_register_shipment']
            self.assertEqual(source['binding'], binding)
            self.assertEqual(len(source['register_goods']), 1)
            saved_group = source['register_goods'][0]
            self.assertIsNone(saved_group['logical_document_id'])
            self.assertEqual(set(saved_group['source_line_ids']), set(group['line_ids']))
            self.assertEqual(saved_group['source_invoice_ids'], [self.invoice['logical_id']])
            self.assertEqual(saved_group['identity_state'], 'preserved')
            self.assertTrue(all(field['state'] == 'preserved' for field in saved_group['saved_fields']))
            self.assertEqual(source['mif_item_invoice'][0]['saved_value'], '0.5')
            self.assertEqual(source['mif_item_invoice'][0]['state'], 'preserved')
            self.assertEqual(dataset['metadata']['goods_identity_v1'], proposal['initial_goods_identity'])
            self.assertEqual(dataset['metadata']['mif_item_invoice_v1'], proposal['initial_mif_invoice'])
            self.assertEqual(db.get(OrderDraft, 1).extracted_data[goods.KEY], goods_before)
            self.assertEqual(result['status'], 'draft')
            self.assertIsNone(result['mrn'])
            replay = records_api.save_customs_form(payload, request, db, db.get(User, 1))
            self.assertTrue(replay['replayed'])
            self.assertEqual(replay['id'], result['id'])
            self.assertEqual(db.execute(text('SELECT count(*) FROM records')).scalar_one(), 1)
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_datasets')).scalar_one(), 1)
        self.assertEqual(before[1:3], self.snapshot()[1:3])

    def test_complete_goods_gross_and_packages_cannot_be_overridden_by_common_aggregate(self):
        lines = [self.line(count=1), self.line(amount='0.2', quantity='2', net='1.5', gross='2', count=2)]
        saved = self.save_goods(lines, [self.total(amount='0.5')])
        values = {'currency': 'EUR', 'total_amount': '0.5', 'net_weight': '4',
                  'gross_weight': '5', 'package_count': '3'}
        before = self.snapshot()
        for field, invalid, error in [('gross_weight', '5.1', 'gross_weight_conflict'),
                                      ('package_count', '4', 'package_count_conflict')]:
            with self.subTest(field=field):
                body = self.shipment_payload(saved, {**values, field: invalid})
                with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, error):
                    shipment.apply_shipment(1, 1, body)
                self.assertEqual(before, self.snapshot())


if __name__ == '__main__':
    unittest.main()
