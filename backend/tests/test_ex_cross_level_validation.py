"""Narrow evidence tests for official iMDAS III 3.10 cross-level rules."""
import copy
import unittest

from app.services.customs_forms import blank, profile
from app.services.ex_cross_level_validation import validate_cross_level_conditions
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import put_at


SHIP = 'GoodsShipment[1]'


def entry(tree, place, group, number=1, **changes):
    defaults = {
        'SupportingDocument': {'type': '9AP0', 'referenceNumber': 'REF'},
        'AdditionalInformation': {'code': '00100', 'text': 'A'},
        'AdditionalReference': {'type': 'Y001', 'referenceNumber': 'REF'},
        'PreviousDocument': {'type': 'C605', 'referenceNumber': 'REF'},
        'AdditionalSupplyChainActor': {'role': 'CS', 'identificationNumber': 'LT123'},
    }
    for field, value in (defaults[group] | changes).items():
        put_at(tree, f'{place}/{group}[{number}]/{field}', value)


class CrossLevelTests(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_cross_level_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(result[2]['rules'], ['R606LT', 'R607LT', 'R608LT',
                                               'R610LT', 'R611LT', 'R765LT'])
        self.assertFalse(result[2]['complete'])
        return result

    def test_cross_level_and_nonduplicates_for_all_five_groups(self):
        for group, rule in [('SupportingDocument', 'R606LT'),
                            ('AdditionalInformation', 'R607LT'),
                            ('AdditionalReference', 'R608LT'),
                            ('PreviousDocument', 'R610LT'),
                            ('AdditionalSupplyChainActor', 'R611LT')]:
            with self.subTest(group=group):
                tree = document(procedures=('10', '10'))
                entry(tree, SHIP, group)
                entry(tree, SHIP + '/GoodsItem[1]', group)
                issues, conditions, _ = self.check(tree)
                self.assertEqual(len(issues), 0 if rule in ('R606LT', 'R607LT', 'R608LT') else 1)
                self.assertEqual([c['rules'] for c in conditions], [[rule]])
                self.assertEqual(conditions[0]['status'], 'pending' if not issues else 'constraint')
                self.assertIn('GoodsItem[1]', conditions[0]['path'])
                # A different key does not create this cross-level finding.
                field = {'AdditionalInformation': 'text',
                         'AdditionalSupplyChainActor': 'identificationNumber'}.get(group, 'referenceNumber')
                put_at(tree, SHIP + '/GoodsItem[1]/' + group + '[1]/' + field,
                       'B' if field == 'text' else 'LT456' if field == 'identificationNumber' else 'OTHER')
                self.assertEqual(self.check(tree)[0:2], ([], []))

    def test_all_items_and_per_shipment_isolation(self):
        for group, rule in [('SupportingDocument', 'R606LT'),
                            ('AdditionalInformation', 'R607LT'),
                            ('AdditionalReference', 'R608LT'),
                            ('PreviousDocument', 'R610LT'),
                            ('AdditionalSupplyChainActor', 'R611LT')]:
            with self.subTest(group=group):
                tree = document(procedures=('10', '10'))
                for index in (1, 2):
                    entry(tree, SHIP + f'/GoodsItem[{index}]', group)
                issues, conditions, _ = self.check(tree)
                self.assertEqual(len(issues), 0 if rule in ('R606LT', 'R607LT', 'R608LT') else 2)
                self.assertEqual(len(conditions), 2)
                self.assertTrue(all(c['rules'] == [rule] for c in conditions))
                self.assertEqual([c['path'].split('/')[2] for c in conditions],
                                 ['GoodsItem[1]', 'GoodsItem[2]'])
                other = document(procedures=('10', '10'))
                second = copy.deepcopy(next(c for c in other['children'] if c['tag'] == 'GoodsShipment'))
                tree['children'].append(second)
                self.assertEqual(len(self.check(tree)[1]), 2)

    def test_item_specific_document_fields_exclude_r606_and_r610(self):
        for group, field, value in [('SupportingDocument', 'documentLineItemNumber', '1'),
                                    ('SupportingDocument', 'quantity', '2'),
                                    ('PreviousDocument', 'goodsItemIdentifier', '1'),
                                    ('PreviousDocument', 'numberOfPackages', '3')]:
            tree = document(procedures=('10', '10'))
            entry(tree, SHIP, group)
            for index in (1, 2):
                entry(tree, SHIP + f'/GoodsItem[{index}]', group, **{field: value})
            self.assertEqual(self.check(tree)[0:2], ([], []), (group, field))

    def test_invalid_item_specific_data_and_nested_identity_are_pending(self):
        for group, field, raw in [('SupportingDocument', 'quantity', 'garbage'),
                                  ('SupportingDocument', 'measurementUnitAndQualifier', 'XXXX'),
                                  ('PreviousDocument', 'numberOfPackages', '-1'),
                                  ('PreviousDocument', 'goodsItemIdentifier', '0')]:
            with self.subTest(group=group, field=field):
                tree = document(procedures=('10', '10'))
                entry(tree, SHIP, group)
                for index in (1, 2):
                    entry(tree, SHIP + f'/GoodsItem[{index}]', group, **{field: raw})
                issues, conditions, _ = self.check(tree)
                self.assertFalse(issues)
                self.assertTrue(any(c['status'] == 'pending' and c['path'].endswith('/' + field + '[1]')
                                    for c in conditions))
        tree = document(procedures=('10', '10'))
        entry(tree, SHIP, 'PreviousDocument')
        entry(tree, SHIP + '/GoodsItem[1]', 'PreviousDocument')
        shipment = next(c for c in tree['children'] if c['tag'] == 'GoodsShipment')
        goods = next(c for c in shipment['children'] if c['tag'] == 'GoodsItem')
        previous = next(c for c in goods['children'] if c['tag'] == 'PreviousDocument')
        reference = next(c for c in previous['children'] if c['tag'] == 'referenceNumber')
        reference['children'].append({'tag': 'unexpected', 'text': 'x', 'children': []})
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        self.assertTrue(any(c['status'] == 'pending' and c['path'].endswith('/referenceNumber[1]')
                            for c in conditions))
        tree = document(procedures=('10', '10'))
        entry(tree, SHIP, 'PreviousDocument')
        entry(tree, SHIP + '/GoodsItem[1]', 'PreviousDocument', numberOfPackages='')
        shipment = next(c for c in tree['children'] if c['tag'] == 'GoodsShipment')
        goods = next(c for c in shipment['children'] if c['tag'] == 'GoodsItem')
        previous = next(c for c in goods['children'] if c['tag'] == 'PreviousDocument')
        packages = next(c for c in previous['children'] if c['tag'] == 'numberOfPackages')
        packages['children'].append({'tag': 'unexpected', 'text': 'x', 'children': []})
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        self.assertTrue(any(c['status'] == 'pending' and c['path'].endswith('/numberOfPackages[1]')
                            for c in conditions))

    def test_tp_pending_only_on_matches_and_additional_reference_exceptions(self):
        for group in ('SupportingDocument', 'AdditionalInformation', 'AdditionalReference'):
            tree = document()
            entry(tree, SHIP, group)
            entry(tree, SHIP + '/GoodsItem[1]', group)
            self.assertEqual(self.check(tree)[1][0]['status'], 'pending')
        for code in ('Y798', 'Y799', 'Y163', 'Y121'):
            tree = document(procedures=('10', '10'))
            entry(tree, SHIP, 'AdditionalReference', type=code)
            for index in (1, 2):
                entry(tree, SHIP + f'/GoodsItem[{index}]', 'AdditionalReference', type=code)
            self.assertEqual(self.check(tree)[0:2], ([], []), code)

    def test_unknown_key_classifier_and_existing_invalid_field_are_pending(self):
        for kwargs, change in [({}, {'type': 'XXXX'}),
                               ({'unavailable_lists': ['444COM']}, {}),
                               ({'existing_issues': [{'path': 'Declaration/' + SHIP +
                                    '/GoodsItem[1]/PreviousDocument[1]/referenceNumber[1]'}]}, {})]:
            tree = document()
            entry(tree, SHIP, 'PreviousDocument')
            entry(tree, SHIP + '/GoodsItem[1]', 'PreviousDocument', **change)
            issues, conditions, _ = self.check(tree, **kwargs)
            self.assertFalse(issues)
            self.assertTrue(any(c['status'] == 'pending' for c in conditions))

    def test_unknown_all_item_row_does_not_claim_complete_comparison(self):
        tree = document(procedures=('10', '10'))
        entry(tree, SHIP + '/GoodsItem[1]', 'PreviousDocument', type='XXXX')
        entry(tree, SHIP + '/GoodsItem[2]', 'PreviousDocument')
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        self.assertTrue(any(c['status'] == 'pending' for c in conditions))

    def test_r765_whole_group_and_single_item_ambiguity(self):
        tree = document(procedures=('10', '10'))
        for index in (1, 2):
            put_at(tree, SHIP + f'/GoodsItem[{index}]/Consignee[1]/identificationNumber', 'LT123')
        issues, conditions, _ = self.check(tree)
        self.assertEqual(len(issues), 2)
        self.assertTrue(all(i['rules'] == ['R765LT'] and i['source_pages'] == [461] for i in issues))
        put_at(tree, SHIP + '/GoodsItem[2]/Consignee[1]/identificationNumber', 'LT456')
        self.assertEqual(self.check(tree)[0:2], ([], []))
        one = document()
        put_at(one, SHIP + '/GoodsItem[1]/Consignee[1]/identificationNumber', 'LT123')
        self.assertEqual(self.check(one)[1][0]['status'], 'pending')

    def test_r765_complete_name_address_equality_uses_country_classifier(self):
        tree = document(procedures=('10', '10'))
        for index in (1, 2):
            base = SHIP + f'/GoodsItem[{index}]/Consignee[1]'
            for field, text in [('name', 'Company'),
                                ('Address[1]/streetAndNumber', 'Main Street 1'),
                                ('Address[1]/postcode', '12345'),
                                ('Address[1]/city', 'Vilnius'),
                                ('Address[1]/country', 'LT')]:
                put_at(tree, base + '/' + field, text)
        issues, conditions, coverage = self.check(tree)
        self.assertEqual(len(issues), 2)
        self.assertTrue(all(issue['rules'] == ['R765LT'] for issue in issues))
        self.assertFalse(any(c['status'] == 'pending' for c in conditions))
        self.assertNotIn('505COM', coverage['unavailable_lists'])
        put_at(tree, SHIP + '/GoodsItem[2]/Consignee[1]/Address[1]/city', 'Kaunas')
        self.assertEqual(self.check(tree)[0:2], ([], []))
        put_at(tree, SHIP + '/GoodsItem[2]/Consignee[1]/Address[1]/city', 'Vilnius')
        issues, conditions, _ = self.check(tree, unavailable_lists=['505COM'])
        self.assertFalse(issues)
        self.assertTrue(any(c['status'] == 'pending' for c in conditions))

    def test_r765_absent_or_incomplete_is_not_equal_to_absent_or_complete(self):
        tree = document(procedures=('10', '10'))
        self.assertEqual(self.check(tree)[0:2], ([], []))
        put_at(tree, SHIP + '/GoodsItem[1]/Consignee[1]/name', 'Company')
        put_at(tree, SHIP + '/GoodsItem[2]/Consignee[1]/name', 'Company')
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        self.assertEqual([c['status'] for c in conditions], ['pending', 'pending'])
        put_at(tree, SHIP + '/GoodsItem[1]/Consignee[1]/identificationNumber', 'LT123')
        put_at(tree, SHIP + '/GoodsItem[2]/Consignee[1]/identificationNumber', 'LT123')
        self.assertFalse(self.check(tree)[0])

    def test_malformed_profile_and_group_remain_incomplete(self):
        spec = copy.deepcopy(SPEC)
        ship = next(c for c in spec['tree']['children'] if c['tag'] == 'GoodsShipment')
        ship['children'] = [c for c in ship['children'] if c['tag'] != 'PreviousDocument']
        result = validate_cross_level_conditions(spec, document())
        self.assertFalse(result[0])
        self.assertEqual(len(result[1]), 6)
        self.assertTrue(all(c['status'] == 'pending' and c['path'] == 'Declaration'
                            and c['source_pages'] == [] for c in result[1]))
        self.assertFalse(result[2]['complete'])
        tree = document()
        next(c for c in tree['children'] if c['tag'] == 'GoodsShipment')['children'] = None
        result = self.check(tree)
        self.assertFalse(result[0])
        self.assertTrue(any(c['status'] == 'pending' for c in result[1]))
        other = profile('im-ie415-3.10')
        self.assertEqual(validate_cross_level_conditions(other, blank(other['tree']))[2]['rules'], [])

    def test_profile_facet_source_and_parent_multiplicity_drift_is_root_pending(self):
        for change in ('facet', 'source', 'multiplicity'):
            with self.subTest(change=change):
                spec = copy.deepcopy(SPEC)
                shipment = next(c for c in spec['tree']['children'] if c['tag'] == 'GoodsShipment')
                previous = next(c for c in shipment['children'] if c['tag'] == 'PreviousDocument')
                if change == 'facet':
                    next(c for c in previous['children'] if c['tag'] == 'referenceNumber')['facets']['maxLength'] = '71'
                elif change == 'source':
                    previous['source_page'] = 999
                else:
                    shipment['max'] = 2
                issues, conditions, coverage = validate_cross_level_conditions(spec, document())
                self.assertFalse(issues)
                self.assertEqual(len(conditions), 6)
                self.assertEqual({tuple(c['source_pages']) for c in conditions}, {()})
                self.assertTrue(all(c['status'] == 'pending' and c['path'] == 'Declaration'
                                    for c in conditions))
                self.assertFalse(coverage['complete'])

    def test_single_item_r610_r611_scope_is_pending(self):
        for group, rule in [('PreviousDocument', 'R610LT'),
                            ('AdditionalSupplyChainActor', 'R611LT')]:
            tree = document()
            entry(tree, SHIP + '/GoodsItem[1]', group)
            issues, conditions, _ = self.check(tree)
            self.assertFalse(issues)
            self.assertEqual(len(conditions), 1)
            self.assertEqual((conditions[0]['rules'], conditions[0]['status']), ([rule], 'pending'))

    def test_two_all_item_identities_have_stable_order(self):
        tree = document(procedures=('10', '10'))
        for item_index in (1, 2):
            for document_index, reference in ((1, 'REF-B'), (2, 'REF-A')):
                entry(tree, SHIP + f'/GoodsItem[{item_index}]', 'PreviousDocument',
                      number=document_index, referenceNumber=reference)
        paths = [c['path'] for c in self.check(tree)[1]]
        self.assertEqual(paths, [
            'Declaration/GoodsShipment[1]/GoodsItem[1]/PreviousDocument[2]/referenceNumber[1]',
            'Declaration/GoodsShipment[1]/GoodsItem[2]/PreviousDocument[2]/referenceNumber[1]',
            'Declaration/GoodsShipment[1]/GoodsItem[1]/PreviousDocument[1]/referenceNumber[1]',
            'Declaration/GoodsShipment[1]/GoodsItem[2]/PreviousDocument[1]/referenceNumber[1]',
        ])


if __name__ == '__main__':
    unittest.main()
