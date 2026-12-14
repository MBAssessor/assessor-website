"""R970 same-item requirement and dated 7LT membership, no guessed geography."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
import unittest
from unittest.mock import patch

from app.services.customs_forms import inspect
from app.services.ex_origin_validation import region_required, validate_region_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_origin_validation import fixture, goods, DAY
from test_ex_goods_validation import put_at
from test_ex_conditional_validation import SPEC

TARGET = 'Declaration/GoodsShipment[1]/GoodsItem[2]/regionOfDispatch[1]'
COUNTRY = TARGET.replace('regionOfDispatch', 'countryOfOrigin')
CODES = {'419COM': {'LT', 'PL'}, '7LT': {'A', 'J', 'K', 'L', 'M', 'P', 'S', 'T', 'U', 'V'}}


def tree(country='LT', region='A'):
    t = fixture(procedure='10', country=country)
    if region is not None:
        put_at(t, 'GoodsShipment/GoodsItem[2]/regionOfDispatch', region)
    return t


class TestRegionConditions(unittest.TestCase):
    def check(self, t, codes=CODES, missing=(), **kw):
        before = copy.deepcopy(t)
        with patch('app.services.ex_origin_validation.dated_lists', return_value=(codes, list(missing))):
            out = validate_region_conditions(SPEC, t, **({'on': DAY} | kw))
        self.assertEqual(t, before)
        self.assertFalse(out[2]['complete'])
        self.assertTrue(all(c['rules'] == ['R970LT'] and c['source_pages'] == [482] for c in out[1]))
        return out

    def target(self, out):
        return next(c for c in out[1] if c['path'] == TARGET)

    def issues(self, out):
        return [i for i in out[0] if i['path'] == TARGET]

    def test_pure_predicate_unknown_and_non_LT(self):
        self.assertIs(region_required('LT'), True)
        self.assertIs(region_required('PL'), False)
        self.assertIsNone(region_required(None))

    def test_LT_empty_omitted_whitespace_region_required_without_7LT(self):
        for region in ['', ' ', None]:
            for codes, missing in [(CODES, []), ({'419COM': {'LT', 'PL'}}, ['7LT'])]:
                out = self.check(tree(region=region), codes, missing)
                self.assertEqual(self.target(out)['status'], 'required')
                self.assertEqual(len(self.issues(out)), 1)

    def test_all_original_ten_codes_and_valid_format_nonmember(self):
        for region in CODES['7LT']:
            out = self.check(tree(region=region))
            self.assertEqual(self.target(out)['status'], 'required')
            self.assertFalse(self.issues(out))
        for region in ['a', '!', 'SYNTH-001', 'AA']:
            out = self.check(tree(region=region))
            self.assertEqual(len(self.issues(out)), 1)
            self.assertEqual(self.target(out)['status'], 'required')

    def test_non_LT_does_not_invent_required_prohibited_or_foreign_mapping(self):
        for region in ['A', 'UNMAPPED', None, '']:
            out = self.check(tree('PL', region))
            self.assertEqual(self.target(out)['status'], 'optional')
            self.assertFalse(self.issues(out))

    def test_missing_invalid_country_or_unavailable_country_list_unknown(self):
        for country in [None, '', ' ', 'ZZ', ' LT', 'LT ', 'L', 'LTU']:
            out = self.check(tree(country))
            self.assertEqual(self.target(out)['status'], 'pending')
            self.assertFalse(self.issues(out))
        for lists in [['419COM'], ['snapshot']]:
            out = self.check(tree(), unavailable_lists=lists)
            self.assertEqual(self.target(out)['status'], 'pending')
        self.assertEqual(self.target(self.check(tree(), existing_issues=[{'path': COUNTRY}]))['status'], 'pending')

    def test_LT_bad_region_format_or_unavailable_7LT_membership_pending(self):
        for region in ['ą', 'A B', '1234567890', ' A', 'A\t']:
            out = self.check(tree(region=region))
            self.assertEqual(self.target(out)['status'], 'pending')
            self.assertFalse(self.issues(out))
        out = self.check(tree(), {'419COM': {'LT', 'PL'}}, ['7LT'])
        self.assertEqual(self.target(out)['status'], 'pending')
        out = self.check(tree(), unavailable_lists=['7LT'])
        self.assertEqual(self.target(out)['status'], 'pending')

    def test_other_item_country_and_region_cannot_supply_GI2(self):
        t = tree('PL', None)
        put_at(t, 'GoodsShipment/GoodsItem[1]/countryOfOrigin', 'LT')
        put_at(t, 'GoodsShipment/GoodsItem[1]/regionOfDispatch', 'A')
        self.assertEqual(self.target(self.check(t))['status'], 'optional')
        put_at(t, 'GoodsShipment/GoodsItem[2]/countryOfOrigin', 'LT')
        self.assertEqual([i['path'] for i in self.check(t)[0]], [TARGET])

    def test_missing_invalid_day_snapshot_failure_or_empty_dated_list(self):
        for on in [None, '', '2026-02-30', '10-10-2026']:
            out = validate_region_conditions(SPEC, tree(), on=on)
            self.assertEqual(self.target(out)['status'], 'pending')
        with patch('app.services.ex_origin_validation.dated_lists', side_effect=OSError):
            self.assertEqual(self.target(validate_region_conditions(SPEC, tree(), on=DAY))['status'], 'pending')
        out = self.check(tree(), {'419COM': {'LT', 'PL'}, '7LT': set()}, ['7LT'])
        self.assertEqual(self.target(out)['status'], 'pending')

    def test_actual_dated_snapshot_boundaries_and_read_only_input(self):
        # Actual 419COM LT starts2025-11-01 in this snapshot. It cannot
        # establish the country at the older 7LT boundary. Isolate ONLY
        # the region-list boundary under an explicit known-country TEST
        # input; keep the actual7LT date filtering and original codes.
        for on, status in [('2004-04-30', 'pending'), ('2004-05-01', 'required'),
                           ('4712-12-31', 'required'), ('4713-01-01', 'pending')]:
            t = tree();before = copy.deepcopy(t)
            actual_codes, missing = dated_lists({'7LT'}, on)
            with patch('app.services.ex_origin_validation.dated_lists',
                       return_value=({'419COM': {'LT', 'PL'}} | actual_codes, missing)):
                out = validate_region_conditions(SPEC, t, on=on)
            self.assertEqual(t, before)
            self.assertEqual(self.target(out)['status'], status)
            self.assertFalse(self.issues(out))
        self.assertEqual(self.target(validate_region_conditions(SPEC, tree(), on='2004-05-01'))['status'], 'pending')
        self.assertEqual(self.target(validate_region_conditions(SPEC, tree(), on='2025-11-01'))['status'], 'required')

    def test_inverse_restore_whole_report_and_other_fields(self):
        before = tree();changed = copy.deepcopy(before)
        g = goods(changed);leaf = next(c for c in g['children'] if c['tag'] == 'regionOfDispatch')
        at = g['children'].index(leaf);g['children'].remove(leaf)
        restored = copy.deepcopy(changed);goods(restored)['children'].insert(at, copy.deepcopy(leaf))
        self.assertEqual(before, restored);self.assertEqual(goods(before, 1), goods(changed, 1))
        reports = [inspect(SPEC['id'], t) for t in [before, changed, restored, copy.deepcopy(restored)]]
        self.assertEqual(reports[0], reports[2]);self.assertEqual(reports[0], reports[3])
        self.assertTrue(any(i['path'] == TARGET and i.get('kind') == 'conditional' and i['rules'] == ['R970LT'] for i in reports[1]['issues']))
        for report in reports:
            self.assertEqual(report['conditional_checks']['rules'].count('R970LT'), 1)
            assert_ex_rule_coverage(self, report)
            self.assertFalse(report['business_rules_checked']);self.assertFalse(report['ready_for_submission'])
            self.assertFalse(report['conditional_checks']['complete'])
            self.assertTrue(all(c['status'] == 'pending' for c in report['field_conditions'] if c['rules'] == ['R906LT']))

    def test_other_profiles_do_not_inherit_rule(self):
        self.assertEqual(validate_region_conditions({'id': 'other'}, {}),
                         ([], [], {'rules': [], 'complete': False, 'unavailable_lists': [], 'notes': []}))
