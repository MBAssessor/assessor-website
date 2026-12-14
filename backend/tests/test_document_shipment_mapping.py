"""EX catalog projection checks; trusted reference evidence is supplied by adapter."""
from copy import deepcopy
import unittest

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register.shipment_proposal import build_proposal
from test_document_shipment_proposal import projection, choice, leaf, LINE


class ShipmentMappingTests(unittest.TestCase):
    def build(self, data=None, requirements=None, groups=None):
        return build_proposal(draft_id=19, client_id=1,
                              projection=projection() if data is None else data,
                              unit_requirements=requirements, reviewed_groups=groups)

    def requirement(self, **changes):
        return {LINE: {'state': 'optional', 'code': '0207141000', 'date': '2026-10-28',
                       'unit': 'kg', 'source': 'snapshot-sha256:' + 'a' * 64, **changes}}

    def test_code_parts_origin_and_explicit_item_gross(self):
        data = projection()
        data['lines'][0].update(origin='LT', gross_weight='21390')
        result = self.build(data)
        item = ('GoodsShipment', 'GoodsItem')
        self.assertEqual(leaf(result['declaration'], *item, 'countryOfOrigin'), 'LT')
        self.assertEqual(leaf(result['declaration'], *item, 'grossMass'), '21390')
        self.assertNotIn('origin', result['register_goods'][0]['unmapped_fields'])
        self.assertFalse(result['ready_for_submission'])

    def test_hs6_does_not_invent_cn_and_taric_suffix_never_becomes_additional_code(self):
        for code in ('020714', '0207141099'):
            data = projection(); data['lines'][0]['hs_code'] = code
            result = self.build(data)
            self.assertIn('hs_code', result['register_goods'][0]['unmapped_fields'])
            self.assertEqual(result['worksheet']['lines'][0]['hs_code'], code)
            item = next(n for n in result['declaration']['children'] if n['tag'] == 'GoodsShipment')
            self.assertNotIn('taricAdditionalCode', str(item))
            if len(code) == 6:
                self.assertIn('shipment_combined_nomenclature_missing', result['blockers'])
                self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem',
                                      'CommodityCode', 'combinedNomenclatureCode'), '')
            else:
                self.assertIn('shipment_taric_suffix_not_representable', result['blockers'])

    def test_supplementary_quantity_requires_matching_dated_unit_reference(self):
        result = self.build(requirements=self.requirement())
        self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem',
                              'supplementaryUnits'), '20700')
        self.assertNotIn('quantity', result['register_goods'][0]['unmapped_fields'])
        self.assertNotIn('unit', result['register_goods'][0]['unmapped_fields'])
        self.assertEqual(result['unit_requirements'], self.requirement())
        self.assertFalse(result['ready_for_submission'])
        for changes in ({'state': 'unknown'}, {'state': 'prohibited'}, {'unit': 'pcs'},
                        {'code': '0207142000'}, {'unit': None}):
            with self.subTest(changes=changes):
                result = self.build(requirements=self.requirement(**changes))
                self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem',
                                      'supplementaryUnits'), '')
                self.assertIn('quantity', result['register_goods'][0]['unmapped_fields'])

    def test_reference_changes_fingerprint_without_mutating_input(self):
        data, reference = projection(), self.requirement()
        before = deepcopy((data, reference))
        a = self.build(data, reference)
        b = self.build(data, self.requirement(date='2026-10-27'))
        self.assertEqual((data, reference), before)
        self.assertNotEqual(a['proposal_fingerprint'], b['proposal_fingerprint'])

    def test_untrusted_conditions_never_authorize_supplementary_units(self):
        data = projection()
        data['lines'][0]['conditions'] = {'unit': 'kg', 'tariff_approved': True}
        result = self.build(data)
        self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem',
                              'supplementaryUnits'), '')
        self.assertIn('conditions', result['register_goods'][0]['unmapped_fields'])

    def test_reference_shape_and_date_reject_missing_bad_or_foreign_entries(self):
        for value in (True, {LINE: {}}, self.requirement(date='2026-02-30'),
                      self.requirement(unit=True), self.requirement(state=[]),
                      self.requirement(source='x\ncontrol'),
                      {'foreign': self.requirement()[LINE]}):
            with self.subTest(value=value), self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.build(requirements=value)

    def test_same_currency_multi_invoice_keeps_identity_and_original_amounts(self):
        data = projection()
        second = deepcopy(data['lines'][0])
        second.update(line_id='5b9f8d11-e366-4085-946c-c543236b17a0',
                      logical_document_id='c3b2a9e0-e366-4085-946c-c543236b17a0')
        data['lines'].append(second)
        data['fields'] = {'currency': choice('EUR'), 'total_amount': choice('14490.00')}
        result = self.build(data)
        self.assertEqual([r['logical_document_id'] for r in result['register_goods']],
                         [data['lines'][0]['logical_document_id'], second['logical_document_id']])
        self.assertEqual([r['invoice_amount_text'] for r in result['initial_mif_invoice']],
                         ['7245.00', '7245.00'])

    def test_exclusive_packages_map_without_inferring_shared_or_nested_allocations(self):
        data = projection()
        package = {'package_id': 'pallet-set-1', 'type_code': 'PX', 'count': 23,
                   'marks': 'TEST', 'parent_package_id': None}
        data['lines'][0]['packages'] = [package]
        result = self.build(data)
        self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem',
                              'Packaging', 'numberOfPackages'), '23')
        for change in ({'type_code': 'EURO-pallet'}, {'count': 100000000},
                       {'parent_package_id': 'container-1'}):
            modified = deepcopy(data); modified['lines'][0]['packages'][0].update(change)
            result = self.build(modified)
            self.assertIn('packages', result['register_goods'][0]['unmapped_fields'])
            self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem',
                                  'Packaging', 'numberOfPackages'), '')
        shared = deepcopy(data)
        second = deepcopy(shared['lines'][0])
        second['line_id'] = '5b9f8d11-e366-4085-946c-c543236b17a0'
        shared['lines'].append(second); shared['fields'] = {}
        result = self.build(shared)
        self.assertTrue(all('packages' in row['unmapped_fields'] for row in result['register_goods']))

    def test_package_hierarchy_crossing_lines_and_conflicting_shared_definitions(self):
        data = projection(); data['fields'] = {}
        root = {'package_id': 'pallet-1', 'type_code': 'PX', 'count': 1,
                'marks': None, 'parent_package_id': None}
        data['lines'][0]['packages'] = [root]
        second = deepcopy(data['lines'][0])
        second['line_id'] = '5b9f8d11-e366-4085-946c-c543236b17a0'
        second['packages'] = [{**root, 'package_id': 'boxes-1', 'type_code': 'CT',
                                'count': 10, 'parent_package_id': 'pallet-1'}]
        data['lines'].append(second)
        result = self.build(data)
        self.assertTrue(all('packages' in row['unmapped_fields'] for row in result['register_goods']))
        second['packages'] = [{**root, 'count': 2}]
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(data)

    def grouped_data(self):
        data = projection(); data['fields'] = {}
        data['lines'][0].update(origin='LT', conditions={'procedure': 'reviewed-test'},
                                unit='KGM', gross_weight='21390', packages=[{
                                    'package_id': 'shared-set', 'type_code': 'PX', 'count': 23,
                                    'marks': 'TEST', 'parent_package_id': None}])
        second = deepcopy(data['lines'][0])
        second.update(line_id='5b9f8d11-e366-4085-946c-c543236b17a0',
                      logical_document_id='c3b2a9e0-e366-4085-946c-c543236b17a0',
                      description='Second reviewed product description')
        data['lines'].append(second)
        groups = [{'group_id': 'reviewed-group', 'line_ids': [line['line_id'] for line in data['lines']],
                   'reviewed_conditions': True, 'reason': 'Explicit compatible goods grouping review'}]
        requirements = {line['line_id']: self.requirement(unit='KGM')[LINE] for line in data['lines']}
        return data, groups, requirements

    def test_explicit_group_maps_one_derived_item_and_retains_all_original_sources(self):
        data, groups, requirements = self.grouped_data()
        before = deepcopy((data, groups, requirements))
        result = self.build(data, requirements, groups)
        self.assertEqual((data, groups, requirements), before)
        self.assertEqual(len(result['register_goods']), 1)
        entry = result['register_goods'][0]
        self.assertIsNone(entry['logical_document_id'])
        self.assertEqual(entry['source_line_ids'], groups[0]['line_ids'])
        self.assertEqual(set(entry['source_invoice_ids']), {line['logical_document_id'] for line in data['lines']})
        self.assertEqual(result['worksheet']['lines'], self.build(data)['worksheet']['lines'])
        item = ('GoodsShipment', 'GoodsItem')
        self.assertEqual(leaf(result['declaration'], *item, 'netMass'), '41400')
        self.assertEqual(leaf(result['declaration'], *item, 'grossMass'), '42780')
        self.assertEqual(leaf(result['declaration'], *item, 'supplementaryUnits'), '41400')
        self.assertEqual(leaf(result['declaration'], *item, 'Packaging', 'numberOfPackages'), '23')
        self.assertEqual(result['initial_mif_invoice'][0]['invoice_amount_text'], '14490')
        self.assertEqual(entry['field_provenance'], {})
        self.assertEqual(entry['derivation']['line_amount'], 'sum_source_line_amounts')
        self.assertEqual(self.build(data, requirements, groups)['initial_goods_identity'], result['initial_goods_identity'])
        self.assertFalse(result['ready_for_submission'])

    def test_partial_unreviewed_and_incompatible_groups_are_rejected(self):
        data, groups, requirements = self.grouped_data()
        mutations = [lambda d, g: d['lines'].pop(),
                     lambda d, g: g[0].update(reviewed_conditions=False),
                     lambda d, g: d['lines'][1].update(origin='UZ'),
                     lambda d, g: g.append(deepcopy(g[0]))]
        for mutate in mutations:
            modified, selected = deepcopy(data), deepcopy(groups)
            mutate(modified, selected)
            # Reference entries are restricted to actually selected source rows.
            refs = {row['line_id']: requirements[row['line_id']] for row in modified['lines']}
            with self.subTest(mutate=mutate), self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.build(modified, refs, selected)

    def test_group_partial_masses_and_reference_conflict_stay_unknown(self):
        data, groups, requirements = self.grouped_data()
        data['lines'][1].pop('gross_weight')
        requirements[data['lines'][1]['line_id']] = {**requirements[LINE], 'date': '2026-10-27'}
        result = self.build(data, requirements, groups)
        self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem', 'grossMass'), '')
        self.assertEqual(leaf(result['declaration'], 'GoodsShipment', 'GoodsItem', 'supplementaryUnits'), '')
        self.assertIn('shipment_group_mass_incomplete', result['blockers'])
        self.assertIn('shipment_supplementary_reference_unknown', result['blockers'])

    def test_group_package_shared_with_an_ungrouped_item_is_not_allocated(self):
        data, groups, requirements = self.grouped_data()
        third = deepcopy(data['lines'][0]); third['line_id'] = '76f8e6a2-59a4-4b3c-a411-e53257303bc1'
        data['lines'].append(third)
        result = self.build(data, requirements, groups)
        self.assertEqual(len(result['register_goods']), 2)
        self.assertTrue(all('packages' in row['unmapped_fields'] for row in result['register_goods']))
        self.assertIn('shipment_group_package_allocation_incomplete', result['blockers'])


if __name__ == '__main__':
    unittest.main()
