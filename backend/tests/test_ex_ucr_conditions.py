"""R759/R760: UCR levels and complete all-item equality, no automatic transfer."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC, SHIP, CON, document

SOURCE = CON + '/referenceNumberUCR[1]'
def rows(n, tag):
    return [c for c in n['children'] if c['tag'] == tag]
def leaf(n, value):
    # blank() already creates optional leaf inputs. Replace that one input;
    # appending would make this fixture a maxOccurs violation.
    n['children'] = [c for c in n['children'] if c['tag'] != 'referenceNumberUCR']
    if value is not None:
        n['children'].append({'tag': 'referenceNumberUCR', 'text': value, 'children': []})
def fixture(values, source=None):
    t = document(procedures=tuple('10' for _ in values))
    gs = rows(t, 'GoodsShipment')[0]
    leaf(rows(gs, 'Consignment')[0], source)
    for gi, value in zip(rows(gs, 'GoodsItem'), values):
        leaf(gi, value)
    return t
def path(i):
    return SHIP + f'/GoodsItem[{i}]/referenceNumberUCR[1]'


class TestUcrConditions(unittest.TestCase):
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
    def statuses(self, t, rule, **kwargs):
        return [c['status'] for c in self.rule(t, rule, **kwargs)[1]]

    def test_consignment_only_and_both_levels(self):
        t = fixture([None, None], 'SOURCE')
        self.assertEqual(self.statuses(t, 'R759LT'), ['prohibited'] * 2)
        self.assertEqual(self.rule(t, 'R759LT')[0], [])
        t = fixture(['ITEM1', 'ITEM2'], 'SOURCE')
        issues, conditions = self.rule(t, 'R759LT')
        self.assertEqual([i['path'] for i in issues], [path(1), path(2)])
        self.assertTrue(all(i['source_pages'] == [459] for i in issues))
        self.assertTrue(all(c['status'] == 'prohibited' for c in conditions))
        self.assertEqual(self.statuses(t, 'R760LT'), ['optional'] * 2)

    def test_absent_empty_and_blank_source_unused(self):
        for source in [None, '', '   ']:
            t = fixture(['ITEM1', 'ITEM2'], source)
            self.assertEqual(self.statuses(t, 'R759LT'), ['optional'] * 2)
            self.assertEqual(self.rule(t, 'R759LT')[0], [])

    def test_invalid_source_does_not_choose_level_branch(self):
        for source in [' SOURCE', 'SOURCE ', 'S\tOURCE', 'Ž', 'X' * 36]:
            t = fixture(['ITEM1', 'ITEM2'], source)
            self.assertEqual(self.statuses(t, 'R759LT'), ['pending'] * 2)
            self.assertEqual(self.rule(t, 'R759LT')[0], [])
            self.assertEqual(self.statuses(t, 'R760LT'), ['optional'] * 2)

    def test_declared_invalid_item_still_prohibited_at_both_levels(self):
        t = fixture(['X' * 36, ''], 'SOURCE')
        issues, _ = self.rule(t, 'R759LT')
        self.assertEqual([i['path'] for i in issues], [path(1)])
        result = inspect(SPEC['id'], t)
        self.assertTrue(any(i['path'] == path(1) and 'Daugiausia' in i['message'] for i in result['issues']))
        self.assertEqual(self.statuses(t, 'R760LT'), ['pending'] * 2)

    def test_complete_all_equal_issues_every_actual_item(self):
        for values in [['SHARED', 'SHARED'], ['SHARED'] * 3]:
            t = fixture(values)
            issues, conditions = self.rule(t, 'R760LT')
            self.assertEqual([i['path'] for i in issues], [path(i) for i in range(1, len(values) + 1)])
            self.assertTrue(all(c['status'] == 'constraint' and c['source_pages'] == [459] for c in conditions))

    def test_both_rules_can_diagnose_independent_violations(self):
        t = fixture(['SHARED', 'SHARED'], 'SOURCE')
        self.assertEqual(len(self.rule(t, 'R759LT')[0]), 2)
        self.assertEqual(len(self.rule(t, 'R760LT')[0]), 2)

    def test_distinct_raw_values_not_normalized(self):
        for values in [['abc', 'ABC'], ['A B', 'AB'], ['0', '00']]:
            t = fixture(values)
            self.assertEqual(self.statuses(t, 'R760LT'), ['optional'] * 2)
            self.assertEqual(self.rule(t, 'R760LT')[0], [])

    def test_partially_missing_or_invalid_not_all_equal(self):
        for values in [['SHARED', None], ['SHARED', ''], ['SHARED', 'SHARED', None],
                       ['SHARED', 'SHARED', ' SHARED'], ['SHARED', 'Ž']]:
            t = fixture(values)
            self.assertEqual(self.statuses(t, 'R760LT'), ['pending'] * len(values))
            self.assertEqual(self.rule(t, 'R760LT')[0], [])

    def test_independent_distinct_witness_even_with_unknown_other_item(self):
        for third in [None, '', 'Ž']:
            t = fixture(['ITEM1', 'ITEM2', third])
            self.assertEqual(self.statuses(t, 'R760LT'), ['optional'] * 3)
            self.assertEqual(self.rule(t, 'R760LT')[0], [])

    def test_all_absent_or_blank_never_equal_references(self):
        for values in [[None, None], ['', ''], [' ', None], [None]]:
            t = fixture(values)
            self.assertEqual(self.statuses(t, 'R760LT'), ['optional'] * len(values))
            self.assertEqual(self.rule(t, 'R760LT')[0], [])

    def test_single_present_item_cardinality_pending_not_invented(self):
        t = fixture(['ONLY'])
        self.assertEqual(self.statuses(t, 'R760LT'), ['pending'])
        self.assertEqual(self.rule(t, 'R760LT')[0], [])
        self.assertEqual(self.statuses(t, 'R759LT'), ['optional'])

    def test_exact_pinned_dependency_boundaries(self):
        for value in ['A', 'AB', 'A' * 35, 'A B']:
            t = fixture([value, value])
            self.assertEqual(self.statuses(t, 'R760LT'), ['constraint'] * 2)
        for value in ['A' * 36, ' A', 'A ', 'A\nB', 'A\tB', '🙂']:
            t = fixture(['A', value])
            self.assertEqual(self.statuses(t, 'R760LT'), ['pending'] * 2)

    def test_existing_invalid_dependency_paths_preserved(self):
        t = fixture(['ITEM1', 'ITEM1'], 'SOURCE')
        self.assertEqual(self.statuses(t, 'R759LT', existing_issues=[{'path': SOURCE}]), ['pending'] * 2)
        self.assertEqual(self.statuses(t, 'R760LT', existing_issues=[{'path': path(2)}]), ['pending'] * 2)

    def test_duplicate_source_direct_unknown_public_rejected(self):
        t = fixture(['ITEM1', 'ITEM2'], 'SOURCE')
        con = rows(rows(t, 'GoodsShipment')[0], 'Consignment')[0]
        con['children'].append({'tag': 'referenceNumberUCR', 'text': 'SECOND', 'children': []})
        self.assertEqual(self.statuses(t, 'R759LT'), ['pending'] * 2)
        with self.assertRaises(HTTPException) as raised:
            inspect(SPEC['id'], t)
        self.assertEqual(raised.exception.status_code, 422)

    def test_shipment_scope_and_missing_consignment(self):
        t = fixture(['SAME', 'SAME'])
        second = rows(fixture(['OTHER1', 'OTHER2']), 'GoodsShipment')[0]
        t['children'].append(copy.deepcopy(second))
        issues, conditions = self.rule(t, 'R760LT')
        self.assertEqual([i['path'] for i in issues], [path(1), path(2)])
        self.assertEqual([c['status'] for c in conditions], ['constraint', 'constraint', 'optional', 'optional'])
        t = fixture(['ITEM1', 'ITEM2'])
        gs = rows(t, 'GoodsShipment')[0]
        gs['children'] = [c for c in gs['children'] if c['tag'] != 'Consignment']
        self.assertEqual(self.statuses(t, 'R759LT'), ['pending'] * 2)
        self.assertEqual(self.statuses(t, 'R760LT'), ['optional'] * 2)

    def test_other_profile_and_repeated_whole_report_restore(self):
        self.assertEqual(validate_conditions(dict(SPEC, id='other'), fixture(['A', 'B']))[:2], ([], []))
        t = fixture(['ITEM1', 'ITEM2'])
        initial = inspect(SPEC['id'], t)
        original = copy.deepcopy(t)
        second = rows(rows(t, 'GoodsShipment')[0], 'GoodsItem')[1]
        rows(second, 'referenceNumberUCR')[0]['text'] = 'ITEM1'
        self.assertEqual(sum(i['rules'] == ['R760LT'] for i in inspect(SPEC['id'], t)['issues']), 2)
        self.assertEqual(inspect(SPEC['id'], original), initial)
        self.assertEqual(inspect(SPEC['id'], copy.deepcopy(original)), initial)
        self.assertFalse(initial['business_rules_checked'])
        self.assertFalse(initial['ready_for_submission'])


if __name__ == '__main__':
    unittest.main()
