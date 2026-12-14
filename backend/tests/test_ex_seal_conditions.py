"""R766/R767 equipment-local count/presence checks; no count equality inference."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import blank, inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC, CON, document

def rows(n, tag):
    return [c for c in n['children'] if c['tag'] == tag]
SCHEMA = next(c for c in next(c for c in next(c for c in SPEC['tree']['children']
    if c['tag'] == 'GoodsShipment')['children'] if c['tag'] == 'Consignment')['children']
    if c['tag'] == 'TransportEquipment')
def eqpath(i):return CON + f'/TransportEquipment[{i}]'
def leaf(n, tag, text):
    n['children'] = [c for c in n['children'] if c['tag'] != tag]
    if text is not None:
        n['children'].append({'tag': tag, 'text': text, 'children': []})
def fixture(equipment):
    tree = document()
    con = rows(rows(tree, 'GoodsShipment')[0], 'Consignment')[0]
    for i, (container, count, seals) in enumerate(equipment, 1):
        eq = blank(SCHEMA)
        leaf(eq, 'sequenceNumber', str(i))
        leaf(eq, 'containerIdentificationNumber', container)
        leaf(eq, 'numberOfSeals', count)
        for j, text in enumerate(seals, 1):
            children = [] if text is None else [
                {'tag': 'sequenceNumber', 'text': str(j), 'children': []},
                {'tag': 'identifier', 'text': text, 'children': []}]
            eq['children'].append({'tag': 'Seal', 'text': '', 'children': children})
        con['children'].append(eq)
    return tree


class TestSealConditions(unittest.TestCase):
    def check(self, t, **kwargs):
        before = copy.deepcopy(t)
        issues, conditions, coverage = validate_conditions(SPEC, t, **kwargs)
        self.assertEqual(t, before)
        self.assertFalse(coverage['complete'])
        return issues, conditions, coverage
    def rule(self, t, rule, **kwargs):
        issues, conditions, _ = self.check(t, **kwargs)
        return ([i for i in issues if i['rules'] == [rule]],
                [c for c in conditions if c['rules'] == [rule]])

    def test_zero_without_container_forbidden(self):
        for container in [None, '', '   ']:
            t = fixture([(container, '0', [])])
            issues, conditions = self.rule(t, 'R766LT')
            self.assertEqual([i['path'] for i in issues], [eqpath(1) + '/numberOfSeals[1]'])
            self.assertEqual(conditions[0]['status'], 'constraint')
            self.assertEqual(conditions[0]['source_pages'], [461])
            self.assertEqual(self.rule(t, 'R767LT')[1][0]['status'], 'prohibited')

    def test_declared_container_not_reinterpreted_as_absent(self):
        for container in ['CONTAINER', 'X' * 18]:
            t = fixture([(container, '0', [])])
            self.assertEqual(self.rule(t, 'R766LT')[0], [])
            self.assertEqual(self.rule(t, 'R766LT')[1][0]['status'], 'optional')
        result = inspect(SPEC['id'], t)
        self.assertTrue(any(i['path'] == eqpath(1) + '/containerIdentificationNumber[1]' for i in result['issues']))
        self.assertFalse(any(i['rules'] == ['R766LT'] for i in result['issues']))

    def test_positive_count_requires_group_precisely(self):
        t = fixture([(None, '1', [])])
        issues, conditions = self.rule(t, 'R767LT')
        self.assertEqual([i['path'] for i in issues], [eqpath(1) + '/Seal[1]'])
        self.assertEqual(conditions[0]['status'], 'required')
        self.assertEqual(issues[0]['source_pages'], [461])
        self.assertEqual(self.rule(t, 'R766LT')[0], [])

    def test_empty_group_present_content_separate(self):
        t = fixture([(None, '1', [None])])
        self.assertEqual(self.rule(t, 'R767LT')[0], [])
        self.assertEqual(self.rule(t, 'R767LT')[1][0]['status'], 'required')
        result = inspect(SPEC['id'], t)
        self.assertTrue(any(i['path'].startswith(eqpath(1) + '/Seal[1]/identifier') for i in result['issues']))
        self.assertFalse(any(i['rules'] == ['R767LT'] for i in result['issues']))
        self.assertFalse(result['business_rules_checked'])
        self.assertFalse(result['ready_for_submission'])

    def test_zero_forbids_each_present_group_even_empty(self):
        t = fixture([('CONTAINER', '0', [None, 'SECOND'])])
        issues, _ = self.rule(t, 'R767LT')
        self.assertEqual([i['path'] for i in issues], [eqpath(1) + '/Seal[1]', eqpath(1) + '/Seal[2]'])

    def test_unknown_count_never_zero_else_branch(self):
        for count in [None, '', 'bad', '-1', '0.0', '1.5', '10000', '١', '\u00a00']:
            t = fixture([(None, count, ['FIRST'])])
            self.assertEqual(self.rule(t, 'R766LT')[1][0]['status'], 'pending', count)
            self.assertEqual(self.rule(t, 'R767LT')[1][0]['status'], 'pending', count)
            self.assertEqual(self.rule(t, 'R766LT')[0], [])
            self.assertEqual(self.rule(t, 'R767LT')[0], [])

    def test_integer_zero_value_space(self):
        for count in ['+0', '-0', '00000', ' \t+0000\r\n']:
            t = fixture([(None, count, [])])
            self.assertEqual(len(self.rule(t, 'R766LT')[0]), 1)
            self.assertEqual(self.rule(t, 'R767LT')[1][0]['status'], 'prohibited')

    def test_positive_value_space_and_no_group_count_equality(self):
        for count in ['1', '+0001', '9999', '0000002']:
            t = fixture([(None, count, ['ONLY'])])
            self.assertEqual(self.rule(t, 'R767LT')[0], [])
            self.assertEqual(self.rule(t, 'R767LT')[1][0]['status'], 'required')
        _, _, coverage = self.check(t)
        self.assertIn('R768LT', coverage['rules'])

    def test_declared_container_independent_of_unknown_count(self):
        t = fixture([('CONTAINER', None, ['FIRST'])])
        self.assertEqual(self.rule(t, 'R766LT')[1][0]['status'], 'optional')
        self.assertEqual(self.rule(t, 'R766LT')[0], [])
        self.assertEqual(self.rule(t, 'R767LT')[1][0]['status'], 'pending')

    def test_each_equipment_has_independent_paths(self):
        t = fixture([(None, '0', []), ('CONTAINER', '1', [])])
        a, _ = self.rule(t, 'R766LT')
        b, _ = self.rule(t, 'R767LT')
        self.assertEqual([i['path'] for i in a], [eqpath(1) + '/numberOfSeals[1]'])
        self.assertEqual([i['path'] for i in b], [eqpath(2) + '/Seal[1]'])
        t = fixture([(None, '2', ['FIRST']), (None, '1', [])])
        self.assertEqual([i['path'] for i in self.rule(t, 'R767LT')[0]], [eqpath(2) + '/Seal[1]'])

    def test_existing_invalid_quantity_dependency(self):
        t = fixture([(None, '0', ['FIRST'])])
        kwargs = {'existing_issues': [{'path': eqpath(1) + '/numberOfSeals[1]'}]}
        self.assertEqual(self.rule(t, 'R766LT', **kwargs)[1][0]['status'], 'pending')
        self.assertEqual(self.rule(t, 'R767LT', **kwargs)[1][0]['status'], 'pending')

    def test_duplicate_quantity_direct_unknown_public_rejected(self):
        t = fixture([(None, '0', [])])
        eq = rows(rows(rows(t, 'GoodsShipment')[0], 'Consignment')[0], 'TransportEquipment')[0]
        eq['children'].append({'tag': 'numberOfSeals', 'text': '1', 'children': []})
        self.assertEqual(self.rule(t, 'R767LT')[1][0]['status'], 'pending')
        with self.assertRaises(HTTPException) as raised:
            inspect(SPEC['id'], t)
        self.assertEqual(raised.exception.status_code, 422)

    def test_duplicate_container_not_guessed_but_positive_count_independent(self):
        t = fixture([('CONTAINER', '0', [])])
        eq = rows(rows(rows(t, 'GoodsShipment')[0], 'Consignment')[0], 'TransportEquipment')[0]
        eq['children'].append({'tag': 'containerIdentificationNumber', 'text': 'SECOND', 'children': []})
        self.assertEqual(self.rule(t, 'R766LT')[1][0]['status'], 'pending')
        rows(eq, 'numberOfSeals')[0]['text'] = '1'
        self.assertEqual(self.rule(t, 'R766LT')[1][0]['status'], 'optional')

    def test_absent_equipment_other_profile_and_exact_report_restore(self):
        t = fixture([])
        self.assertEqual(self.rule(t, 'R766LT'), ([], []))
        self.assertEqual(self.rule(t, 'R767LT'), ([], []))
        self.assertEqual(validate_conditions(dict(SPEC, id='other'), t)[:2], ([], []))
        t = fixture([(None, '1', ['FIRST'])])
        original = copy.deepcopy(t);report = inspect(SPEC['id'], t)
        eq = rows(rows(rows(t, 'GoodsShipment')[0], 'Consignment')[0], 'TransportEquipment')[0]
        rows(eq, 'numberOfSeals')[0]['text'] = '0'
        self.assertEqual(sum(i['rules'] == ['R767LT'] for i in inspect(SPEC['id'], t)['issues']), 1)
        self.assertEqual(inspect(SPEC['id'], original), report)
        self.assertEqual(inspect(SPEC['id'], copy.deepcopy(original)), report)


if __name__ == '__main__':
    unittest.main()
