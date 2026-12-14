"""R1029LT: IE515 Carrier group presence; content validation remains separate."""
import copy
import unittest

from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC, CON, document, put

TARGET = CON + '/Carrier[1]'
TYPE = 'Declaration/additionalDeclarationType[1]'
IDENT = TARGET + '/identificationNumber[1]'


def rows(node, tag):
    return [c for c in node['children'] if c['tag'] == tag]


def consignment(tree):
    return rows(rows(tree, 'GoodsShipment')[0], 'Consignment')[0]


class TestCarrierRequirement(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        issues, conditions, coverage = validate_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(coverage['complete'])
        return ([i for i in issues if i['rules'] == ['R1029LT']],
                [c for c in conditions if c['rules'] == ['R1029LT']], coverage)

    def test_d_missing_group_precise_diagnostic(self):
        issues, conditions, coverage = self.check(document(additional='D'))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]['path'], TARGET)
        self.assertEqual(issues[0]['source_pages'], [499])
        self.assertEqual(conditions[0]['status'], 'required')
        self.assertEqual(coverage['rules'].count('R1029LT'), 1)

    def test_d_present_identification_satisfies_presence(self):
        tree = document(additional='D')
        put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', 'LTSYNTHETIC')
        issues, conditions, _ = self.check(tree)
        self.assertEqual(issues, [])
        self.assertEqual(conditions[0]['status'], 'required')

    def test_empty_group_is_present_content_missing_separately(self):
        tree = document(additional='D')
        consignment(tree)['children'].append({'tag': 'Carrier', 'text': '', 'children': []})
        self.assertEqual(self.check(tree)[0], [])
        before = copy.deepcopy(tree)
        result = inspect(SPEC['id'], tree)
        self.assertEqual(tree, before)
        self.assertFalse(any(i['rules'] == ['R1029LT'] for i in result['issues']))
        self.assertTrue(any(i['path'].startswith(TARGET + '/identificationNumber') for i in result['issues']))
        self.assertFalse(result['business_rules_checked'])
        self.assertFalse(result['ready_for_submission'])

    def test_blank_identification_not_a_missing_group(self):
        tree = document(additional='D')
        put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', '')
        self.assertEqual(self.check(tree)[0], [])
        result = inspect(SPEC['id'], tree)
        self.assertTrue(any(i['path'] == IDENT for i in result['issues']))
        self.assertFalse(any(i['rules'] == ['R1029LT'] for i in result['issues']))

    def test_non_d_no_requirement_from_this_rule(self):
        # A has a separate R761LT requirement, outside this R1029-only change.
        for additional in ['A', 'B', 'C', 'E', 'F', 'X', 'Y', 'Z', 'U', 'V']:
            with self.subTest(additional=additional):
                issues, conditions, _ = self.check(document(additional=additional))
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]['status'], 'optional')

    def test_missing_and_invalid_type_pending(self):
        for additional, kwargs in [('', {}), ('?', {'existing_issues': [{'path': TYPE}]}),
                                   ('D', {'existing_issues': [{'path': TYPE}]}),
                                   ('D', {'existing_issues': [{'path': TYPE.removesuffix('[1]')}]}),
                                   ('D', {'unavailable_lists': ['17CMP']}),
                                   ('D', {'unavailable_lists': ['snapshot']})]:
            with self.subTest(additional=additional, kwargs=kwargs):
                issues, conditions, _ = self.check(document(additional=additional), **kwargs)
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]['status'], 'pending')
        tree = document(additional='D')
        tree['children'] = [c for c in tree['children'] if c['tag'] != 'additionalDeclarationType']
        self.assertEqual(self.check(tree)[1][0]['status'], 'pending')

    def test_public_pipeline_invalid_type_does_not_select_a_branch(self):
        for additional in ['?', 'DD', ' D ', '', 'd']:
            tree = document(additional=additional)
            result = inspect(SPEC['id'], tree)
            c = next(c for c in result['field_conditions'] if c['rules'] == ['R1029LT'])
            self.assertEqual(c['status'], 'pending', additional)
            self.assertFalse(any(i['rules'] == ['R1029LT'] for i in result['issues']))

    def test_present_invalid_content_keeps_presence_satisfied(self):
        tree = document(additional='D')
        put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', 'X' * 18)
        result = inspect(SPEC['id'], tree)
        self.assertTrue(any(i['path'] == IDENT for i in result['issues']))
        self.assertFalse(any(i['rules'] == ['R1029LT'] for i in result['issues']))
        self.assertEqual(next(c for c in result['field_conditions'] if c['rules'] == ['R1029LT'])['status'], 'required')

    def test_each_consignment_has_its_own_presence_check(self):
        tree = document(additional='D')
        second = copy.deepcopy(consignment(tree))
        rows(tree, 'GoodsShipment')[0]['children'].append(second)
        put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', 'LTSYNTHETIC')
        issues, conditions, _ = self.check(tree)
        self.assertEqual([i['path'] for i in issues],
                         ['Declaration/GoodsShipment[1]/Consignment[2]/Carrier[1]'])
        self.assertEqual(len(conditions), 2)
        # maxOccurs remains enforced by the existing structural checker.

    def test_missing_consignment_not_fabricated_by_carrier_rule(self):
        tree = document(additional='D')
        shipment = rows(tree, 'GoodsShipment')[0]
        shipment['children'] = [c for c in shipment['children'] if c['tag'] != 'Consignment']
        self.assertEqual(self.check(tree)[:2], ([], []))
        result = inspect(SPEC['id'], tree)
        self.assertTrue(any(i['path'].endswith('/Consignment') for i in result['issues']))

    def test_other_profile_and_exact_model_restore(self):
        other = dict(SPEC, id='other')
        self.assertEqual(validate_conditions(other, document())[:2], ([], []))
        tree = document(additional='D')
        put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', 'LTSYNTHETIC')
        before = copy.deepcopy(tree)
        original = self.check(tree)
        consignment(tree)['children'] = [c for c in consignment(tree)['children'] if c['tag'] != 'Carrier']
        self.assertEqual(len(self.check(tree)[0]), 1)
        self.assertEqual(self.check(before), original)


if __name__ == '__main__':
    unittest.main()
