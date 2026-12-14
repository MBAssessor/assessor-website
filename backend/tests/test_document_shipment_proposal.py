"""Pure catalog/worksheet tests: no DB connection, server, or source mutation."""
from copy import deepcopy
from decimal import localcontext
import unittest
from unittest.mock import patch

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register.shipment_proposal import build_proposal
from app.services.ex_editor_metadata import _reconcile_goods_metadata


LINE = '9386d7a7-3ea5-4785-82fc-ecff16a223e8'
INV = '58407555-67ec-4131-879e-e0bc442382b0'


def choice(value):
    return {'value': value, 'logical_document_id': INV, 'page': 2,
            'reason': 'Synthetic reviewed source choice'}


def projection():
    return {'binding': {'source_fingerprint': 'a' * 64, 'registry_revision': 2,
                        'goods_revision': 1, 'shipment_revision': 1, 'shipment_receipt_sha256': 'b' * 64},
            'fields': {name: choice(value) for name, value in {
                'currency': 'EUR', 'total_amount': '7245.00', 'incoterm': 'FCA',
                'incoterm_place': 'Vilnius', 'gross_weight': '21390',
                'net_weight': '20700', 'package_count': 23, 'vehicle': 'SYN-TRUCK'}.items()},
            'lines': [{'line_id': LINE, 'logical_document_id': INV, 'description': 'Synthetic chicken product',
                       'quantity': '20700', 'unit': 'kg', 'unit_price': '0.350',
                       'line_amount': '7245.00', 'currency': 'EUR', 'net_weight': '20700',
                       'mass_unit': 'kg', 'hs_code': '02071410', 'manual_reason': 'Synthetic visual review'}]}


def leaf(tree, *path):
    for tag in path:
        tree = next(n for n in tree['children'] if n['tag'] == tag)
    return tree['text']


class ShipmentProposalTests(unittest.TestCase):
    def build(self, value=None):
        return build_proposal(draft_id=19, client_id=1, projection=projection() if value is None else value)

    def test_maps_only_real_catalog_fields_and_validates_existing_mif_contract(self):
        original = projection(); before = deepcopy(original)
        with patch.object(packages, 'SessionLocal', side_effect=AssertionError('Pure helper must not use DB')):
            result = self.build(original)
        self.assertEqual(original, before)
        tree = result['declaration']; item = ('GoodsShipment', 'GoodsItem')
        self.assertEqual(leaf(tree, 'invoiceCurrency'), 'EUR')
        self.assertEqual(leaf(tree, 'totalAmountInvoiced'), '7245.00')
        # A source-bound total alone cannot resolve the catalog's conditional
        # shipment-mass context. Preserve the reviewed value in the worksheet;
        # do not bypass that gate just to populate the XML leaf.
        self.assertEqual(leaf(tree, 'GoodsShipment', 'Consignment', 'grossMass'), '')
        self.assertEqual(result['worksheet']['fields']['gross_weight']['value'], '21390')
        gross_group = next(group for group in result['collection_transfer']['groups']
                           if group['group'] == 'gross_mass')
        self.assertEqual(gross_group['status'], 'blocked')
        self.assertEqual(gross_group['reason'], 'collection_target_invalid_or_condition_pending')
        self.assertEqual(leaf(tree, *item, 'descriptionOfGoods'), 'Synthetic chicken product')
        self.assertEqual(leaf(tree, *item, 'netMass'), '20700')
        self.assertEqual(leaf(tree, *item, 'supplementaryUnits'), '')
        self.assertEqual(leaf(tree, *item, 'CommodityCode', 'harmonisedSystemSubheadingCode'), '020714')
        self.assertEqual(leaf(tree, *item, 'CommodityCode', 'combinedNomenclatureCode'), '10')
        self.assertIn('shipment_supplementary_reference_unknown', result['blockers'])
        self.assertEqual(result['initial_goods_identity'], [{'goods_id': LINE, 'path': 'Declaration/GoodsShipment[1]/GoodsItem[1]'}])
        self.assertEqual(result['initial_mif_invoice'], [{'goods_id': LINE, 'invoice_amount_text': '7245.00'}])
        _reconcile_goods_metadata(tree, identities=result['initial_goods_identity'], invoices=result['initial_mif_invoice'])
        self.assertEqual(result['worksheet']['unmapped_fields'], ['net_weight', 'package_count', 'vehicle'])
        self.assertFalse(result['record_created'] or result['ready_for_submission'] or result['handoff_available'])

    def test_deterministic_fingerprint_and_no_result_aliasing(self):
        original = projection(); first = self.build(original); second = self.build(original)
        self.assertEqual(first, second)
        first['worksheet']['lines'][0]['description'] = 'Changed result only'
        first['applied_fields'][0]['choice']['reason'] = 'Changed'
        self.assertEqual(original, projection())
        changed = deepcopy(original); changed['binding']['shipment_revision'] += 1
        self.assertNotEqual(second['proposal_fingerprint'], self.build(changed)['proposal_fingerprint'])

    def test_exact_decimal_arithmetic_ignores_ambient_precision(self):
        with localcontext() as context:
            context.prec = 1
            ordinary = self.build()
        self.assertEqual(ordinary['initial_mif_invoice'][0]['invoice_amount_text'], '7245.00')
        value = projection(); value['lines'][0].update(quantity='0.3', unit_price='0.3', line_amount='0.09')
        value['fields']['total_amount'] = choice('0.09')
        with localcontext() as context:
            context.prec = 1
            result = self.build(value)
        self.assertEqual(result['initial_mif_invoice'][0]['invoice_amount_text'], '0.09')

    def test_mif_long_fraction_retained_unmapped_without_rounding(self):
        value = projection(); value['lines'][0].update(quantity=None, unit_price=None, line_amount='7245.001')
        del value['fields']['total_amount']
        result = self.build(value)
        self.assertEqual(result['initial_mif_invoice'], [])
        self.assertEqual(result['worksheet']['lines'][0]['line_amount'], '7245.001')
        self.assertIn('mif_invoice_amount_precision_requires_review', result['blockers'])

    def test_missing_optional_mass_never_inherits_whole_shipment_mass(self):
        value = projection(); value['lines'][0].update(net_weight=None, mass_unit=None)
        result = self.build(value)
        self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem', 'netMass'), '')
        self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem', 'grossMass'), '')

    def test_multiple_selected_rows_keep_order_identity_and_exact_per_item_amounts(self):
        value = projection()
        value['fields'] = {'currency': choice('EUR'), 'total_amount': choice('12.00')}
        value['lines'][0].update(quantity='2', unit_price='3.00', line_amount='6.00',
                                 net_weight=None, mass_unit=None)
        second = deepcopy(value['lines'][0]); second['line_id'] = 'b3ba2ebd-6c99-449f-b9b3-949806aa557b'
        second['description'] = 'Second selected original line'; value['lines'].append(second)
        result = self.build(value)
        shipment = next(n for n in result['declaration']['children'] if n['tag'] == 'GoodsShipment')
        items = [n for n in shipment['children'] if n['tag'] == 'GoodsItem']
        self.assertEqual([leaf(n, 'goodsItemNumber') for n in items], ['1', '2'])
        self.assertEqual([leaf(n, 'descriptionOfGoods') for n in items],
                         ['Synthetic chicken product', 'Second selected original line'])
        self.assertEqual([n['goods_id'] for n in result['initial_goods_identity']], [LINE, second['line_id']])
        self.assertEqual([n['invoice_amount_text'] for n in result['initial_mif_invoice']], ['6.00', '6.00'])
        self.assertEqual(result['worksheet']['lines'][1]['quantity'], '2')

    def test_unselected_scalar_fields_are_never_inferred_from_goods(self):
        value = projection(); value['fields'] = {}
        result = self.build(value)
        self.assertEqual(result['applied_fields'], [])
        self.assertEqual(leaf(result['declaration'], 'invoiceCurrency'), '')
        self.assertEqual(leaf(result['declaration'], 'totalAmountInvoiced'), '')

    def test_unknown_binding_extra_fields_boolean_ids_and_no_lines_rejected(self):
        mutations = [lambda p: p.update(extra=True), lambda p: p['binding'].update(goods_revision=True),
                     lambda p: p['binding'].update(shipment_receipt_sha256='c' * 63),
                     lambda p: p['fields'].update(unknown=choice('x')),
                     lambda p: p['fields']['vehicle'].update(value='TRUCK\nCONTROL'),
                     lambda p: p['fields']['currency'].update(page=True), lambda p: p.update(lines=[])]
        for mutate in mutations:
            value = projection(); mutate(value)
            with self.subTest(mutate=mutate), self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.build(value)
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            build_proposal(draft_id=True, client_id=1, projection=projection())

    def test_mismatched_currency_sum_and_line_math_fail_closed(self):
        mutations = [lambda p: p['fields']['currency'].update(value='USD'),
                     lambda p: p['fields']['total_amount'].update(value='7244.00'),
                     lambda p: p['fields']['net_weight'].update(value='22000')]
        for mutate in mutations:
            value = projection(); mutate(value)
            with self.subTest(mutate=mutate), self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.build(value)

    def test_legacy_unit_price_mismatch_does_not_block_proposal(self):
        value=projection(); value['lines'][0]['unit_price']='9999999999999999.999999'
        before=deepcopy(value)
        result=self.build(value)
        self.assertEqual(value,before)
        self.assertNotIn('unit_price',str(result.get('worksheet',{}).get('unmapped_fields',[])))

    def test_duplicate_line_or_mixed_currency_is_not_summed(self):
        for change in ({}, {'line_id': 'b3ba2ebd-6c99-449f-b9b3-949806aa557b', 'currency': 'USD'}):
            value = projection(); value['lines'].append({**value['lines'][0], **change})
            with self.subTest(change=change), self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.build(value)

    def test_location_requires_term_and_is_never_truncated(self):
        value = projection(); value['fields']['incoterm_place']['value'] = 'A' * 36
        with self.assertRaises(packages.DeclarationAttachmentValidationError):self.build(value)
        value = projection(); del value['fields']['incoterm']
        with self.assertRaises(packages.DeclarationAttachmentValidationError):self.build(value)


if __name__ == '__main__':
    unittest.main()
