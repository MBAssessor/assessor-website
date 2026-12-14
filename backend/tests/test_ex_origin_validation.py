"""R906 algorithm tests explicitly assume applicability, never production activation."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints.record_templates import router
from app.core.deps import get_current_user
from app.services.customs_forms import inspect, profile
from app.services.ex_origin_validation import origin_required, validate_origin_conditions
from test_ex_conditional_validation import document, SPEC, SHIP, put
from test_ex_goods_validation import put_at

ITEM = SHIP + '/GoodsItem[2]'
COUNTRY = ITEM + '/countryOfOrigin[1]'
DAY = '2026-10-10'  # Synthetic classifier lookup day, NOT activation or TPendDate.
CODES = {'426COM': {'EX', 'CO', 'EU'}, '446COM': {'10', '21', '22', '76', '77'},
         '8CMP': {'E51', 'E52', 'B53'}, '419COM': {'LT', 'PL'}}


def goods(tree, index=2):
    shipment = next(n for n in tree['children'] if n['tag'] == 'GoodsShipment')
    return [n for n in shipment['children'] if n['tag'] == 'GoodsItem'][index - 1]


def fixture(dt='EX', procedure='21', country='LT'):
    tree = document(dt=dt, procedures=('10', procedure))
    for i in (1, 2):
        g = goods(tree, i)
        g['children'] = [n for n in g['children'] if n['tag'] not in ['countryOfOrigin', 'regionOfDispatch', 'AdditionalProcedure']]
        for tag, text in [('sequenceNumber', '1'), ('typeOfPackages', 'BX'), ('numberOfPackages', '1'), ('shippingMarks', f'KEEP-{i}')]:
            put_at(tree, f'GoodsShipment/GoodsItem[{i}]/Packaging/{tag}', text)
    if country is not None:
        put_at(tree, 'GoodsShipment/GoodsItem[2]/countryOfOrigin', country)
    return tree


def extra(tree, values, index=2):
    g = goods(tree, index);g['children'] = [n for n in g['children'] if n['tag'] != 'AdditionalProcedure']
    for i, value in enumerate(values, 1):
        g['children'].append({'tag': 'AdditionalProcedure', 'text': '', 'children': [
            {'tag': 'sequenceNumber', 'text': str(i), 'children': []},
            {'tag': 'additionalProcedure', 'text': value, 'children': []}]})


class TestOriginConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        # This direct service assumption is test-only; no public API activation field.
        with patch('app.services.ex_origin_validation.dated_lists', return_value=(CODES, [])):
            out = validate_origin_conditions(SPEC, tree, **({'on': DAY, 'rule_applies': True} | kwargs))
        self.assertEqual(tree, before)
        self.assertFalse(out[2]['complete'])
        self.assertTrue(all(c['rules'] == ['R906LT'] and c['source_pages'] == [468] for c in out[1]))
        return out

    def status(self, out, path=COUNTRY):
        return next(c['status'] for c in out[1] if c['path'] == path)

    def test_exact_OR_pairs_and_grouping(self):
        for dt in ['EX', 'CO', 'EU']:
            for procedure in ['10', '21', '22', '76', '77']:
                with self.subTest(dt=dt, procedure=procedure):
                    expected = (dt == 'EX' and procedure in ['21', '22']) or (dt == 'CO' and procedure in ['76', '77'])
                    self.assertIs(origin_required(dt, procedure, [], False), expected)
                    out = self.check(fixture(dt, procedure, country=None))
                    self.assertEqual(self.status(out), 'required' if expected else 'optional')
                    self.assertEqual([i['path'] for i in out[0]], [COUNTRY] if expected else [])
        # Mixed-code contexts exercise source grouping only, not valid30LT documents.

    def test_EX21_empty_omitted_and_whitespace_country_are_required(self):
        for country in [None, '', ' ']:
            out = self.check(fixture(country=country))
            self.assertEqual(self.status(out), 'required')
            self.assertEqual([i['path'] for i in out[0]], [COUNTRY])

    def test_valid_country_and_inverse_restoration_preserve_other_item_order_and_fields(self):
        before = fixture();changed = copy.deepcopy(before)
        goods(changed)['children'] = [n for n in goods(changed)['children'] if n['tag'] != 'countryOfOrigin']
        restored = copy.deepcopy(changed)
        country_node = copy.deepcopy(next(n for n in goods(before)['children'] if n['tag'] == 'countryOfOrigin'))
        index = next(i for i, n in enumerate(goods(before)['children']) if n['tag'] == 'countryOfOrigin')
        goods(restored)['children'].insert(index, country_node)
        self.assertEqual(before, restored);self.assertEqual(goods(before, 1), goods(changed, 1))
        reports = [self.check(t) for t in [before, changed, restored, copy.deepcopy(restored)]]
        self.assertEqual(reports[0], reports[2]);self.assertEqual(reports[0], reports[3])
        self.assertEqual(reports[0][0], []);self.assertEqual([x['path'] for x in reports[1][0]], [COUNTRY])
        self.assertEqual(self.check(fixture(country='PL'))[0], [])

    def test_invalid_country_is_pending_without_duplicated_format_or_classifier_issue(self):
        for country in ['L', 'LTU', 'ZZ', ' LT', 'LT ']:
            out = self.check(fixture(country=country))
            self.assertEqual(self.status(out), 'pending');self.assertEqual(out[0], [])
        out = self.check(fixture(), existing_issues=[{'path': COUNTRY}])
        self.assertEqual(self.status(out), 'pending')
        self.assertEqual(self.status(self.check(fixture(), unavailable_lists=['419COM'])), 'pending')

    def test_known_independent_true_wins_over_unknown_required_triggers(self):
        self.assertIs(origin_required(None, None, ['E51'], None), True)
        self.assertIs(origin_required(None, None, [None], True), True)
        tree = fixture(dt='', procedure='', country=None)
        put_at(tree, 'GoodsShipment/GoodsItem[2]/regionOfDispatch', 'SYNTH-01')
        self.assertEqual(self.status(self.check(tree)), 'required')
        self.assertEqual([i['path'] for i in self.check(tree)[0]], [COUNTRY])
        extra(tree, ['E51']);goods(tree)['children'] = [n for n in goods(tree)['children'] if n['tag'] != 'regionOfDispatch']
        self.assertEqual(self.status(self.check(tree)), 'required')

    def test_unknown_or_missing_required_triggers_never_become_optional_PASS(self):
        for dt, procedure in [(None, '10'), ('EX', None), (None, None)]:
            self.assertIsNone(origin_required(dt, procedure, [], False))
        for dt, procedure in [('', '10'), ('INVALID', '10'), ('EX', ''), ('EX', 'XX')]:
            out = self.check(fixture(dt, procedure, None))
            self.assertEqual(self.status(out), 'pending');self.assertEqual(out[0], [])
        tree = fixture(procedure='10', country=None)
        for path in ['Declaration/declarationType[1]', ITEM + '/Procedure[1]/requestedProcedure[1]']:
            self.assertEqual(self.status(self.check(tree, existing_issues=[{'path': path}])), 'pending')
        goods(tree)['children'] = [n for n in goods(tree)['children'] if n['tag'] != 'Procedure']
        self.assertEqual(self.status(self.check(tree)), 'pending')

    def test_E_in_second_row_and_unknown_sibling_follow_exists_OR(self):
        for codes in [['B53', 'E51'], ['E?', 'E51'], ['', 'E52'], ['E51', 'E51']]:
            tree = fixture(procedure='10', country=None);extra(tree, codes)
            out = self.check(tree);self.assertEqual(self.status(out), 'required')
            self.assertEqual([i['path'] for i in out[0]], [COUNTRY])
        # This tests the R906 algorithm only; no assertion of20LT compatibility.

    def test_invalid_E_shape_code_or_missing_list_stays_unknown(self):
        for code in ['', 'E?', 'E510', 'E99', ' E51']:
            tree = fixture(procedure='10', country=None);extra(tree, [code])
            self.assertEqual(self.status(self.check(tree)), 'pending')
        tree = fixture(procedure='10', country=None);extra(tree, ['E51'])
        self.assertEqual(self.status(self.check(tree, unavailable_lists=['8CMP'])), 'pending')
        path = ITEM + '/AdditionalProcedure[1]/additionalProcedure[1]'
        self.assertEqual(self.status(self.check(tree, existing_issues=[{'path': path}])), 'pending')

    def test_region_min_max_pattern_and_unknown_not_false(self):
        for region, status in [('!', 'required'), ('SYNTH-001', 'required'), ('', 'pending'),
                               ('1234567890', 'pending'), ('ą', 'pending'), ('A B', 'pending')]:
            tree = fixture(procedure='10', country=None)
            put_at(tree, 'GoodsShipment/GoodsItem[2]/regionOfDispatch', region)
            self.assertEqual(self.status(self.check(tree)), status)
        self.assertEqual(self.status(self.check(fixture(procedure='10', country=None))), 'optional')

    def test_other_item_and_shipment_do_not_supply_trigger_or_country(self):
        for trigger in ['procedure', 'additional', 'region']:
            tree = fixture(procedure='10', country=None)
            put_at(tree, 'GoodsShipment/GoodsItem[1]/countryOfOrigin', 'LT')
            if trigger == 'procedure':put_at(tree, 'GoodsShipment/GoodsItem[1]/Procedure/requestedProcedure', '21')
            elif trigger == 'additional':extra(tree, ['E51'], 1)
            else:put_at(tree, 'GoodsShipment/GoodsItem[1]/regionOfDispatch', 'SYNTH-01')
            out = self.check(tree);self.assertEqual(self.status(out), 'optional');self.assertEqual(out[0], [])
        tree = fixture(country=None);put_at(tree, 'GoodsShipment/GoodsItem[1]/countryOfOrigin', 'LT')
        self.assertEqual([i['path'] for i in self.check(tree)[0]], [COUNTRY])
        shipment = next(n for n in tree['children'] if n['tag'] == 'GoodsShipment')
        second = copy.deepcopy(shipment);tree['children'].append(second)
        out = self.check(tree)
        self.assertEqual([i['path'] for i in out[0]], [COUNTRY, 'Declaration/GoodsShipment[2]/GoodsItem[2]/countryOfOrigin[1]'])

    def test_missing_date_or_snapshot_does_not_infer_activation_or_false(self):
        for day in [None, '', '2026-02-30', '01-10-2026']:
            tree = fixture(country=None)
            out = validate_origin_conditions(SPEC, tree, on=day, rule_applies=True)
            self.assertEqual(self.status(out), 'pending');self.assertEqual(out[0], [])
        tree = fixture(procedure='10', country=None)
        put_at(tree, 'GoodsShipment/GoodsItem[2]/regionOfDispatch', 'A')
        # The region itself can prove TRUE with missing lookup date; country
        # omission then fails under the TEST applicability assumption only.
        self.assertEqual([i['path'] for i in validate_origin_conditions(SPEC, tree, rule_applies=True)[0]], [COUNTRY])
        with patch('app.services.ex_origin_validation.dated_lists', side_effect=OSError):
            self.assertEqual(self.status(validate_origin_conditions(SPEC, fixture(country=None), on=DAY, rule_applies=True)), 'pending')

    def test_default_applicability_is_pending_even_when_predicate_known_and_country_missing(self):
        for procedure in ['10', '21']:
            out = self.check(fixture(procedure=procedure, country=None), rule_applies=None)
            self.assertEqual(out[0], []);self.assertTrue(all(c['status'] == 'pending' for c in out[1]))
            self.assertIn('nepatvirtintas', out[1][1]['reason'])

    def test_public_route_uses_pending_and_preserves_format_and_global_flags(self):
        app = FastAPI();app.include_router(router, prefix='/api')
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, client_id=1, role=SimpleNamespace(name='admin'))
        baseline = fixture();omit = copy.deepcopy(baseline)
        goods(omit)['children'] = [n for n in goods(omit)['children'] if n['tag'] != 'countryOfOrigin']
        with TestClient(app) as client:
            reports = []
            for tree in [baseline, omit, baseline, copy.deepcopy(baseline)]:
                before = copy.deepcopy(tree)
                response = client.post('/api/record-templates/forms/check', json={
                    'profile_id': SPEC['id'], 'request_id': '068d587f-26f4-4110-a432-d0d95e76c5a1', 'declaration': tree})
                self.assertEqual(response.status_code, 200);self.assertEqual(tree, before)
                report = response.json();reports.append(report)
                self.assertEqual(report['conditional_checks']['rules'].count('R906LT'), 1)
                assert_ex_rule_coverage(self, report)
                conditions = [c for c in report['field_conditions'] if c['rules'] == ['R906LT']]
                self.assertEqual(len(conditions), 2);self.assertTrue(all(c['status'] == 'pending' for c in conditions))
                self.assertFalse(any(i.get('kind') == 'conditional' and i['rules'] == ['R906LT'] for i in report['issues']))
                self.assertFalse(report['business_rules_checked']);self.assertFalse(report['ready_for_submission']);self.assertFalse(report['conditional_checks']['complete'])
            self.assertEqual(reports[0], reports[2]);self.assertEqual(reports[0], reports[3])
        for country in ['L', 'LTU', 'ZZ']:
            report = inspect(SPEC['id'], fixture(country=country))
            self.assertTrue(any(i['path'] == COUNTRY and i.get('kind') != 'conditional' for i in report['issues']))
            self.assertFalse(any(i['path'] == COUNTRY and i.get('kind') == 'conditional' for i in report['issues']))

    def test_other_profiles_do_not_inherit_origin_rules(self):
        self.assertEqual(validate_origin_conditions({'id': 'other'}, {}, on=DAY),
                         ([], [], {'rules': [], 'complete': False, 'unavailable_lists': [], 'notes': []}))
