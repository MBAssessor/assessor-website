"""R761LT group presence for A; distinct from R1029LT and content validation."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC, CON, document, put

TARGET = CON + '/Carrier[1]'
TYPE = 'Declaration/additionalDeclarationType[1]'


def rows(node, tag):
    return [c for c in node['children'] if c['tag'] == tag]


def consignment(tree):
    return rows(rows(tree, 'GoodsShipment')[0], 'Consignment')[0]


class TestCarrierARequirement(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        issues, conditions, coverage = validate_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(coverage['complete'])
        return issues, conditions, coverage

    def rule(self, tree, **kwargs):
        issues, conditions, coverage = self.check(tree, **kwargs)
        return ([x for x in issues if x['rules'] == ['R761LT']],
                [x for x in conditions if x['rules'] == ['R761LT']], coverage)

    def test_a_missing_group_precise_rule_path_pages(self):
        issues, conditions, coverage = self.rule(document(additional='A'))
        self.assertEqual([i['path'] for i in issues], [TARGET])
        self.assertEqual(issues[0]['source_pages'], [459, 460])
        self.assertEqual(conditions[0]['status'], 'required')
        self.assertEqual(conditions[0]['rules'], ['R761LT'])
        self.assertEqual(coverage['rules'].count('R761LT'), 1)

    def test_present_and_empty_carrier_satisfy_presence(self):
        for carrier in [{'tag': 'Carrier', 'text': '', 'children': []},
                        {'tag': 'Carrier', 'text': '', 'children': [
                            {'tag': 'identificationNumber', 'text': 'LTSYNTHETIC', 'children': []}]}]:
            with self.subTest(carrier=carrier):
                tree = document(additional='A')
                consignment(tree)['children'].append(copy.deepcopy(carrier))
                issues, conditions, _ = self.rule(tree)
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]['status'], 'required')
                result = inspect(SPEC['id'], tree)
                self.assertFalse(any(i['rules'] == ['R761LT'] for i in result['issues']))
                if not carrier['children']:
                    self.assertTrue(any(i['path'].startswith(TARGET + '/identificationNumber') for i in result['issues']))

    def test_blank_or_invalid_content_is_separate(self):
        for value in ['', 'X' * 18]:
            tree = document(additional='A')
            put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', value)
            result = inspect(SPEC['id'], tree)
            self.assertFalse(any(i['rules'] == ['R761LT'] for i in result['issues']))
            self.assertTrue(any(i['path'] == TARGET + '/identificationNumber[1]' for i in result['issues']))
            self.assertFalse(result['business_rules_checked'])
            self.assertFalse(result['ready_for_submission'])

    def test_validated_non_a_and_d_have_distinct_rules(self):
        for value in ['B', 'D', 'Z']:
            result = inspect(SPEC['id'], document(additional=value))
            a = next(c for c in result['field_conditions'] if c['rules'] == ['R761LT'])
            d = next(c for c in result['field_conditions'] if c['rules'] == ['R1029LT'])
            self.assertEqual(a['status'], 'optional')
            self.assertEqual(d['status'], 'required' if value == 'D' else 'optional')
            self.assertFalse(any(i['rules'] == ['R761LT'] for i in result['issues']))
            self.assertEqual([i['path'] for i in result['issues'] if i['rules'] == ['R1029LT']],
                             [TARGET] if value == 'D' else [])
            self.assertEqual(d['source_pages'], [499])

    def test_missing_invalid_and_unavailable_type_pending(self):
        for value, kwargs in [('', {}), ('?', {'existing_issues': [{'path': TYPE}]}),
                              ('A', {'existing_issues': [{'path': TYPE.removesuffix('[1]')}]}),
                              ('A', {'unavailable_lists': ['17CMP']}),
                              ('A', {'unavailable_lists': ['snapshot']})]:
            issues, conditions, _ = self.rule(document(additional=value), **kwargs)
            self.assertEqual(issues, [])
            self.assertEqual(conditions[0]['status'], 'pending')
        tree = document(additional='A')
        tree['children'] = [c for c in tree['children'] if c['tag'] != 'additionalDeclarationType']
        self.assertEqual(self.rule(tree)[1][0]['status'], 'pending')

    def test_raw_padded_and_invalid_public_type_pending(self):
        for value in [' A ', 'AA', '?', 'a']:
            tree = document(additional=value)
            result = inspect(SPEC['id'], tree)
            for rule in ['R761LT', 'R1029LT']:
                condition = next(c for c in result['field_conditions'] if c['rules'] == [rule])
                self.assertEqual(condition['status'], 'pending', value)
                self.assertFalse(any(i['rules'] == [rule] for i in result['issues']))

    def test_duplicate_type_pending_direct_structural_rejection_public(self):
        tree = document(additional='A')
        node = rows(tree, 'additionalDeclarationType')[0]
        tree['children'].append(copy.deepcopy(node))
        before = copy.deepcopy(tree)
        issues, conditions, _ = self.check(tree)
        for rule in ['R761LT', 'R1029LT']:
            self.assertEqual(next(c for c in conditions if c['rules'] == [rule])['status'], 'pending')
            self.assertFalse(any(i['rules'] == [rule] for i in issues))
        with self.assertRaises(HTTPException) as raised:
            inspect(SPEC['id'], tree)
        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn('additionalDeclarationType', raised.exception.detail)
        self.assertEqual(tree, before)

    def test_each_consignment_checked_at_its_own_index(self):
        tree = document(additional='A')
        second = copy.deepcopy(consignment(tree))
        rows(tree, 'GoodsShipment')[0]['children'].append(second)
        put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', 'LTSYNTHETIC')
        issues, conditions, _ = self.rule(tree)
        self.assertEqual([i['path'] for i in issues], ['Declaration/GoodsShipment[1]/Consignment[2]/Carrier[1]'])
        self.assertEqual(len(conditions), 2)
        # This direct scope witness does not make a maxOccurs=1 violation valid.

    def test_missing_parent_uses_existing_structural_diagnostic(self):
        tree = document(additional='A')
        shipment = rows(tree, 'GoodsShipment')[0]
        shipment['children'] = [c for c in shipment['children'] if c['tag'] != 'Consignment']
        self.assertEqual(self.rule(tree)[:2], ([], []))
        result = inspect(SPEC['id'], tree)
        self.assertTrue(any(i['path'].endswith('/Consignment') for i in result['issues']))

    def test_other_profile_and_whole_report_restore(self):
        self.assertEqual(validate_conditions(dict(SPEC, id='other'), document())[:2], ([], []))
        tree = document(additional='A')
        put(tree, 'GoodsShipment/Consignment/Carrier/identificationNumber', 'LTSYNTHETIC')
        before = copy.deepcopy(tree)
        initial = inspect(SPEC['id'], tree)
        consignment(tree)['children'] = [c for c in consignment(tree)['children'] if c['tag'] != 'Carrier']
        changed = inspect(SPEC['id'], tree)
        self.assertEqual(sum(i['rules'] == ['R761LT'] for i in changed['issues']), 1)
        self.assertEqual([c for c in changed['field_conditions'] if c['rules'] == ['R1029LT']],
                         [c for c in initial['field_conditions'] if c['rules'] == ['R1029LT']])
        self.assertEqual(inspect(SPEC['id'], before), initial)
        self.assertEqual(inspect(SPEC['id'], copy.deepcopy(before)), initial)


if __name__ == '__main__':
    unittest.main()
