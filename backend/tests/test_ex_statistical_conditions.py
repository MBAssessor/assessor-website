"""Synthetic R1185 value checks preserve source text and independent blockers."""
from copy import deepcopy
from decimal import localcontext
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, inspect, profile
from app.services.ex_goods_validation import rows
from app.services.ex_statistical_validation import validate_statistical_conditions

SPEC = profile('ex-ie515-3.10')
PATH = 'Declaration/GoodsShipment[1]/GoodsItem[1]/statisticalValue[1]'


def fixture(value='0', additional='A'):
    tree = blank(SPEC['tree'])
    rows(tree, 'additionalDeclarationType')[0]['text'] = additional
    item = rows(rows(tree, 'GoodsShipment')[0], 'GoodsItem')[0]
    item['children'] = [n for n in item['children'] if n['tag'] != 'statisticalValue']
    if value is not None:
        item['children'].append({'tag': 'statisticalValue', 'text': value, 'children': []})
    return tree


class StatisticalConditionsTests(unittest.TestCase):
    def check(self, tree, spec=SPEC, **kwargs):
        before = deepcopy(tree)
        issues, conditions, coverage = validate_statistical_conditions(spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(coverage['complete'])
        self.assertEqual(coverage['rules'], ['R1185LT'])
        return issues, conditions

    def test_zero_and_negative_zero_are_rejected_without_rounding(self):
        for value in ['0', '-0', '+0.00', '000.0000', '-0.0', '\t 0.00\r\n', '-1', '-0.01']:
            with self.subTest(value=value):
                issues, conditions = self.check(fixture(value))
                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0]['rules'], ['R1185LT'])
                self.assertEqual(issues[0]['path'], PATH)
                self.assertEqual(issues[0]['source_pages'], [141])
                self.assertEqual(conditions[0]['status'], 'constraint')
        with localcontext() as context:
            context.prec = 2
            for value in ['0.01', '99999999999999.99', '+0001.00', '1.2300', '.01', '1.']:
                with self.subTest(value=value):
                    issues, conditions = self.check(fixture(value))
                    self.assertEqual(issues, [])
                    self.assertEqual(conditions[0]['status'], 'constraint')

    def test_absence_and_blank_do_not_supply_a_zero_or_require_a_value(self):
        for value in [None, '', ' \t\r\n']:
            with self.subTest(value=value):
                issues, conditions = self.check(fixture(value))
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]['status'], 'optional')

    def test_bad_lexical_precision_and_prior_issue_remain_pending(self):
        for value in ['NaN', 'Infinity', '1e2', '1,00', '1 2', '\u0661', '\u00a01',
                      '0.001', '99999999999999999', '1.234', '--1']:
            with self.subTest(value=value):
                issues, conditions = self.check(fixture(value))
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]['status'], 'pending')
        self.assertEqual(self.check(fixture('1'), existing_issues=[{'path': PATH}])[1][0]['status'], 'pending')

    def test_binding_drift_and_ambiguous_input_do_not_select_first_value(self):
        for change in ['definition', 'facets', 'page', 'rules', 'duplicate_schema', 'scalar']:
            spec = deepcopy(SPEC)
            field_parent = rows(rows(spec['tree'], 'GoodsShipment')[0], 'GoodsItem')[0]
            field = rows(field_parent, 'statisticalValue')[0]
            if change == 'definition': spec['rules']['R1185LT'] += ' changed'
            if change == 'facets': field['facets']['minInclusive'] = '1'
            if change == 'page': field['source_page'] = 142
            if change == 'rules': field['rules'] = []
            if change == 'duplicate_schema': field_parent['children'].append(deepcopy(field))
            if change == 'scalar': field['children'] = [deepcopy(field)]
            with self.subTest(change=change):
                issues, conditions = self.check(fixture('0'), spec)
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]['status'], 'pending')
        tree = fixture('0')
        item = rows(rows(tree, 'GoodsShipment')[0], 'GoodsItem')[0]
        item['children'].append(deepcopy(rows(item, 'statisticalValue')[0]))
        self.assertEqual(self.check(tree)[1][0]['status'], 'pending')
        rows(item, 'statisticalValue')[0]['children'] = [{'tag': 'bad', 'text': '', 'children': []}]
        self.assertEqual(self.check(tree)[1][0]['status'], 'pending')

    def test_each_item_keeps_its_index_and_entire_tree_is_unchanged(self):
        tree = fixture('1')
        shipment = rows(tree, 'GoodsShipment')[0]
        item2 = deepcopy(rows(shipment, 'GoodsItem')[0])
        rows(item2, 'statisticalValue')[0]['text'] = '-0.00'
        shipment['children'].append(item2)
        issues, conditions = self.check(tree)
        self.assertEqual(len(conditions), 2)
        self.assertEqual([i['path'] for i in issues], [PATH.replace('GoodsItem[1]', 'GoodsItem[2]')])

    def test_public_inspection_retains_presence_errors_and_readiness_blockers(self):
        for value, additional, expected_status, expected_issue in [
            ('0', 'A', 'constraint', True), ('1', 'A', 'constraint', False),
            (None, 'A', 'optional', False), ('1', 'B', 'constraint', False),
            ('NaN', 'A', 'pending', False)]:
            with self.subTest(value=value, additional=additional):
                tree = fixture(value, additional)
                before = deepcopy(tree)
                result = inspect(SPEC['id'], tree)
                self.assertEqual(tree, before)
                conditions = [c for c in result['field_conditions'] if c['rules'] == ['R1185LT']]
                issues = [i for i in result['issues'] if i.get('rules') == ['R1185LT']]
                self.assertEqual(conditions[0]['status'], expected_status)
                self.assertEqual(bool(issues), expected_issue)
                self.assertFalse(result['ready_for_submission'])
                self.assertFalse(result['business_rules_checked'])
                self.assertFalse(result['conditional_checks']['complete'])
                if value is None or additional == 'B':
                    self.assertTrue(any(i.get('rules') == ['R905LT'] for i in result['issues']))


if __name__ == '__main__':
    unittest.main()
