"""R589LT is collection-local, observational and independent of XSD format checks."""
import copy
import re
import unittest

from app.services.customs_forms import blank, inspect, profile
from app.services.ex_sequence_validation import validate_sequence_conditions
from test_ex_goods_validation import put_at

SPEC = profile('ex-ie515-3.10')
COLLECTIONS = [
    'DeferredPayments', 'Authorisation', 'Declarant.ContactPerson', 'Representative.ContactPerson',
    'GoodsShipment.PreviousDocument', 'GoodsShipment.AdditionalInformation',
    'GoodsShipment.SupportingDocument', 'GoodsShipment.AdditionalReference',
    'GoodsShipment.AdditionalSupplyChainActor', 'GoodsShipment.Consignment.TransportDocument',
    'GoodsShipment.Consignment.CountryOfRoutingOfConsignment',
    'GoodsShipment.Consignment.LocationOfGoods.ContactPerson',
    'GoodsShipment.Consignment.DepartureTransportMeans', 'GoodsShipment.Consignment.TransportEquipment',
    'GoodsShipment.Consignment.TransportEquipment.Seal',
    'GoodsShipment.Consignment.TransportEquipment.GoodsReference',
    'GoodsShipment.GoodsItem.AdditionalProcedure', 'GoodsShipment.GoodsItem.PreviousDocument',
    'GoodsShipment.GoodsItem.AdditionalInformation', 'GoodsShipment.GoodsItem.SupportingDocument',
    'GoodsShipment.GoodsItem.AdditionalReference', 'GoodsShipment.GoodsItem.TransportDocument',
    'GoodsShipment.GoodsItem.Authorisation', 'GoodsShipment.GoodsItem.AdditionalSupplyChainActor',
    'GoodsShipment.GoodsItem.DutiesAndTaxes', 'GoodsShipment.GoodsItem.DutiesAndTaxes.TaxBase',
    'GoodsShipment.GoodsItem.Packaging', 'GoodsShipment.GoodsItem.DangerousGoods',
    'GoodsShipment.GoodsItem.CommodityCode.TARICAdditionalCode',
    'GoodsShipment.GoodsItem.CommodityCode.NationalAdditionalCode',
    'GoodsShipment.GoodsItem.Gun', 'GoodsShipment.GoodsItem.Gun.SerialNumber',
]
TARGET = 'GoodsShipment[1]/GoodsItem[1]/SupportingDocument'


def sequence(tree, collection, values):
    for index, raw in enumerate(values, 1):
        put_at(tree, collection + f'[{index}]/sequenceNumber', raw)


def target_results(result, collection):
    prefix = 'Declaration/' + re.sub(r'\[\d+\]', '', collection.replace('.', '/'))
    return tuple([row for row in result[i]
                  if re.sub(r'\[\d+\]', '', row['path']).startswith(prefix + '/')]
                 for i in [0, 1])


class TestExSequenceConditions(unittest.TestCase):
    def check(self, tree, spec=SPEC, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_sequence_conditions(spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(result[2]['complete'])
        return result

    def test_exact_32_profile_bindings_are_repeatable_and_marked(self):
        found = []
        def collect(node):
            for field in node['children']:
                if field['tag'] == 'sequenceNumber':
                    self.assertIn('R589LT', field['rules'])
                    self.assertGreater(node['max'], 1)
                    self.assertFalse(field['system'])
                    found.append(node['path'].removeprefix('IE515.Declaration.'))
                collect(field)
        collect(SPEC['tree'])
        self.assertEqual(found, COLLECTIONS)

    def test_all_32_collections_accept_normal_order_and_report_gap_duplicate_start_reverse(self):
        variants = [(['1', '2', '3'], 0), (['1', '9', '3'], 1),
                    (['1', '1', '3'], 1), (['2', '3', '4'], 3), (['3', '2', '1'], 2)]
        for collection in COLLECTIONS:
            for values, count in variants:
                with self.subTest(collection=collection, values=values):
                    tree = blank(SPEC['tree'])
                    sequence(tree, collection.replace('.', '/'), values)
                    issues, conditions = target_results(self.check(tree), collection)
                    # Nested sequence fields may be empty; only this exact group is asserted.
                    issues = [i for i in issues if i['path'].endswith('/sequenceNumber[1]')
                              and re.sub(r'\[\d+\]', '', i['path']) == 'Declaration/' + collection.replace('.', '/') + '/sequenceNumber']
                    conditions = [c for c in conditions if re.sub(r'\[\d+\]', '', c['path']) == 'Declaration/' + collection.replace('.', '/') + '/sequenceNumber']
                    self.assertEqual(len(issues), count)
                    self.assertEqual(len(conditions), 3)
                    self.assertTrue(all(c['status'] == 'constraint' for c in conditions))

    def test_integer_value_equality_and_no_lexical_normalization(self):
        tree = blank(SPEC['tree'])
        sequence(tree, TARGET, [' +001 ', '02', '+3'])
        issues, _ = target_results(self.check(tree), TARGET)
        self.assertFalse(issues)
        sequence(tree, TARGET, ['1', '+01', '3'])
        issues, _ = target_results(self.check(tree), TARGET)
        self.assertEqual(len(issues), 1)
        self.assertIn('kartojasi', issues[0]['message'])

    def test_missing_empty_noninteger_overflow_and_unicode_digits_stay_pending(self):
        for raw in ['', ' ', 'abc', '1.0', '1.5', '100000', '١']:
            with self.subTest(raw=raw):
                tree = blank(SPEC['tree']);sequence(tree, TARGET, ['1', raw, '3'])
                issues, conditions = target_results(self.check(tree), TARGET)
                self.assertFalse(issues)
                self.assertEqual([c['status'] for c in conditions], ['constraint', 'pending', 'constraint'])
        tree = blank(SPEC['tree']);sequence(tree, TARGET, ['1', '2', '3'])
        parent = next(n for n in self._walk(tree) if n['tag'] == 'SupportingDocument'
                      and any(c.get('text') == '2' for c in n['children']))
        parent['children'] = [c for c in parent['children'] if c['tag'] != 'sequenceNumber']
        issues, conditions = target_results(self.check(tree), TARGET)
        self.assertFalse(issues)
        self.assertEqual(conditions[1]['status'], 'pending')

    def test_huge_leading_zero_input_is_safe_and_value_valid(self):
        tree = blank(SPEC['tree']);sequence(tree, TARGET, ['0' * 5000 + '1', '2', '3'])
        self.assertFalse(target_results(self.check(tree), TARGET)[0])

    def test_zero_negative_and_start_from_two_are_real_sequence_violations(self):
        for raw in ['0', '-1', '2']:
            tree = blank(SPEC['tree']);sequence(tree, TARGET, [raw])
            issues, conditions = target_results(self.check(tree), TARGET)
            self.assertEqual(len(issues), 1)
            self.assertEqual(conditions[0]['status'], 'constraint')

    def test_existing_invalid_scalar_is_pending_without_zero_or_duplicate_inference(self):
        tree = blank(SPEC['tree']);sequence(tree, TARGET, ['1', '2', '3'])
        path = 'Declaration/GoodsShipment[1]/GoodsItem[1]/SupportingDocument[2]/sequenceNumber[1]'
        issues, conditions = target_results(self.check(tree, existing_issues=[{'path': path}]), TARGET)
        self.assertFalse(issues)
        self.assertEqual(conditions[1]['status'], 'pending')

    def test_gs_gi_document_types_and_nested_parent_instances_are_independent(self):
        tree = blank(SPEC['tree'])
        collections = ['GoodsShipment/SupportingDocument', TARGET,
                       'GoodsShipment/GoodsItem[2]/SupportingDocument',
                       'GoodsShipment/GoodsItem[1]/PreviousDocument',
                       'GoodsShipment/Consignment/TransportEquipment[1]/Seal',
                       'GoodsShipment/Consignment/TransportEquipment[2]/Seal',
                       'GoodsShipment/GoodsItem[1]/Gun[1]/SerialNumber',
                       'GoodsShipment/GoodsItem[1]/Gun[2]/SerialNumber']
        for collection in collections:sequence(tree, collection, ['1', '2', '3'])
        self.assertFalse(self.check(tree)[0])
        put_at(tree, TARGET + '[2]/sequenceNumber', '9')
        issues = self.check(tree)[0]
        self.assertEqual([i['path'] for i in issues],
                         ['Declaration/GoodsShipment[1]/GoodsItem[1]/SupportingDocument[2]/sequenceNumber[1]'])

    def test_profile_marking_is_required_and_other_profiles_do_not_inherit_rule(self):
        tree = blank(SPEC['tree']);sequence(tree, TARGET, ['2'])
        spec = copy.deepcopy(SPEC)
        for n in self._walk(spec['tree']):
            if n['tag'] == 'sequenceNumber':n['rules'] = []
        self.assertEqual(self.check(tree, spec)[:2], ([], []))
        for identifier in ['im-ie415-3.10', 'tr-cc015c-4.00', 'ex-ie615-3.10']:
            spec = profile(identifier)
            result = self.check(blank(spec['tree']), spec)
            self.assertEqual((result[0], result[1], result[2]['rules']), ([], [], []))

    def test_inspect_cycle_and_partial_contract_keep_whole_ordered_tree_unchanged(self):
        tree = blank(SPEC['tree']);sequence(tree, TARGET, ['1', '2', '3'])
        before = copy.deepcopy(tree)
        counts = []
        for raw in ['2', '9', '2']:
            put_at(tree, TARGET + '[2]/sequenceNumber', raw)
            snapshot = copy.deepcopy(tree)
            report = inspect(SPEC['id'], tree)
            self.assertEqual(tree, snapshot)
            counts.append(len([i for i in report['issues'] if i.get('kind') == 'conditional' and i['rules'] == ['R589LT']]))
            self.assertFalse(report['ready_for_submission'])
            self.assertFalse(report['business_rules_checked'])
            self.assertFalse(report['conditional_checks']['complete'])
            self.assertEqual(report['conditional_checks']['rules'].count('R589LT'), 1)
            self.assertEqual(report['conditional_checks']['pending_fields'],
                             len({c['path'] for c in report['field_conditions'] if c['status'] == 'pending'}))
        self.assertEqual(counts, [0, 1, 0])
        self.assertEqual(tree, before)

    @staticmethod
    def _walk(node):
        yield node
        for child in node['children']:yield from TestExSequenceConditions._walk(child)


if __name__ == '__main__':unittest.main()
