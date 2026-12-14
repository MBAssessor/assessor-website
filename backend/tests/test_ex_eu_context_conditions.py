"""Separate unresolved R1026 EU clause from existing dated code membership."""
from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, inspect, profile
from app.services.ex_goods_validation import rows
from app.services import ex_eu_context_validation as eu
from ex_rule_coverage_assertions import assert_ex_rule_coverage

SPEC = profile('ex-ie515-3.10')


def fixture(exporter='LT', declarant='US'):
    tree = blank(SPEC['tree'])
    for party, code in [('Exporter', exporter), ('Declarant', declarant)]:
        actor = rows(tree, party)[0]
        if code is not None:
            actor['children'].append({'tag': 'Address', 'text': '', 'children': [
                {'tag': 'country', 'text': code, 'children': []}]})
    return tree


class EuContextConditionsTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        before, source = deepcopy(tree), deepcopy(spec)
        with patch('sqlite3.connect', side_effect=AssertionError('pure context must not query DB')):
            issues, conditions, coverage = eu.validate_eu_context_conditions(spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(spec, source)
        self.assertEqual(issues, [])
        self.assertEqual(coverage['rules'], ['R1026LT'])
        self.assertFalse(coverage['complete'])
        self.assertTrue(all(c['status'] == 'pending' for c in conditions))
        return conditions

    def test_literal_binding_and_both_parties_never_assign_eu_membership(self):
        self.assertEqual(sha256(SPEC['rules'][eu.RULE].encode()).hexdigest(), eu.RULE_SHA256)
        for a, b in [('LT', 'DE'), ('US', 'CN'), ('GB', 'ZZ')]:
            result = self.direct(fixture(a, b))
            self.assertEqual([c['path'] for c in result], [
                'Declaration/Exporter[1]/Address[1]/country[1]',
                'Declaration/Declarant[1]/Address[1]/country[1]'])
            self.assertEqual([c['source_pages'] for c in result], [[126], [127]])
            self.assertTrue(all('505COM' in c['reason'] for c in result))

    def test_absent_and_empty_fields_do_not_create_values_or_requirements(self):
        self.assertEqual(self.direct(fixture(None, None)), [])
        self.assertEqual(self.direct(fixture('', '')), [])

    def test_raw_invalid_and_duplicate_occurrences_stay_pending(self):
        tree = fixture(' ', 123)
        address = rows(rows(tree, 'Exporter')[0], 'Address')[0]
        address['children'].append({'tag': 'country', 'text': 'bad', 'children': []})
        result = self.direct(tree, existing_issues=[{'path': 'Declaration', 'message': 'prior'}],
                             unavailable_lists=['505COM'])
        self.assertEqual(len(result), 3)
        self.assertEqual(result[1]['source_pages'], [])

    def test_source_drift_cannot_claim_bound_pages(self):
        for change in ['rule', 'list', 'ancestor', 'duplicate', 'record_type']:
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                actor = rows(spec['tree'], 'Exporter')[0]
                address = rows(actor, 'Address')[0]
                country = rows(address, 'country')[0]
                if change == 'rule': spec['rules'][eu.RULE] += ' changed'
                elif change == 'list': country['codelist'] = 'other'
                elif change == 'ancestor': address['max'] = 2
                elif change == 'record_type': spec['record_type'] = 'other'
                else: address['children'].append(deepcopy(country))
                result = self.direct(fixture(), spec)
                self.assertEqual(result[0]['source_pages'], [])

    def test_existing_code_issue_and_readiness_blockers_are_preserved(self):
        tree = fixture('ZZ', None)
        prior = {'path': 'Declaration/Exporter[1]/Address[1]/country[1]',
                 'label': 'Šalis', 'message': 'Synthetic existing membership failure',
                 'rules': ['R1026LT']}
        with patch('app.services.customs_code_validation.validate_codes', return_value=(
                [prior], {'checked_values': 1, 'unavailable_lists': [], 'on': '2026-10-20'})):
            report = inspect(SPEC['id'], tree)
        self.assertIn(prior, report['issues'])
        self.assertTrue(any(c['rules'] == ['R1026LT'] and c['status'] == 'pending'
                            for c in report['field_conditions']))
        assert_ex_rule_coverage(self, report)

    def test_other_profile_has_no_ie515_obligation(self):
        self.assertEqual(eu.validate_eu_context_conditions({'id': 'other'}, {}),
                         ([], [], {'rules': [], 'complete': False, 'notes': []}))
