from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from datetime import date
from pathlib import Path
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_fgas_validation import validate_fgas_conditions
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import put_at
from test_ex_special_validation import reference, licence, item_path

SHIP = 'Declaration/GoodsShipment[1]'


def fgas_tree(code='Y123', header=False, procedures=('10',)):
    tree = document(procedures=procedures)
    put_at(tree, 'Exporter/identificationNumber', 'LTTEST12345')
    put_at(tree, 'GoodsShipment/Consignment/Consignee/name', 'Bandomasis gavėjas')
    reference(tree, code, 'REG-FGAS', item=0 if header else 1)
    return tree


def remove_at(tree, path):
    import re
    node = tree
    parts = path.split('/')
    for part in parts[:-1]:
        tag, index = re.fullmatch(r'(\w+)(?:\[(\d+)\])?', part).groups()
        node = [c for c in node['children'] if c['tag'] == tag][int(index or 1)-1]
    node['children'] = [c for c in node['children'] if c['tag'] != parts[-1]]


class TestExFgasConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_fgas_conditions(SPEC, tree, **kwargs)
        self.assertEqual(before, tree)
        self.assertFalse(result[2]['complete'])
        self.assertEqual(result[2]['rules'], ['R1221LT'])
        return result

    def issues(self, tree, **kwargs):
        return self.check(tree, **kwargs)[0]

    def co2_missing(self, tree, **kwargs):
        return [i for i in self.issues(tree, **kwargs) if 'trūksta Y121' in i['message']]

    def test_each_trigger_and_y154_exception_at_both_levels(self):
        for code in ['Y123', 'Y154', 'Y161', 'Y168']:
            for header in [False, True]:
                tree = fgas_tree(code, header)
                self.assertEqual(bool(self.co2_missing(tree)), code != 'Y154', (code, header))
                reference(tree, 'Y121', '10.125', index=1 if header else 2)
                self.assertFalse(self.issues(tree), (code, header))

    def test_y154_does_not_override_another_strict_trigger(self):
        for code in ['Y123', 'Y161', 'Y168']:
            tree = fgas_tree('Y154', header=True)
            reference(tree, code, 'REG')
            self.assertEqual(len(self.co2_missing(tree)), 1)
            reference(tree, 'Y121', '2', index=2)
            self.assertFalse(self.issues(tree))

    def test_y121_y163_optional_values_still_need_numbers(self):
        for code in ['Y121', 'Y163']:
            tree = fgas_tree('Y154')
            self.assertFalse(self.issues(tree))
            for raw in ['', 'bad', '1,5', '1.1234567', '12345678901234567']:
                reference(tree, code, raw, index=2)
                self.assertTrue(any(i['path'].endswith('AdditionalReference[2]/referenceNumber[1]') for i in self.issues(tree)), raw)
            for raw in ['0', '12.123456', '1234567890123456', '-1.5']:
                reference(tree, code, raw, index=2)
                self.assertFalse(self.issues(tree), raw)

    def test_duplicate_quantities_target_the_later_exact_row(self):
        for code in ['Y121', 'Y163']:
            tree = fgas_tree('Y154')
            reference(tree, code, '1', index=2)
            reference(tree, code, '2', index=3)
            self.assertEqual([i['path'] for i in self.issues(tree)], [SHIP + '/GoodsItem[1]/AdditionalReference[3]/type[1]'])

    def test_shipment_quantity_cannot_satisfy_item_requirement(self):
        tree = fgas_tree(header=True)
        reference(tree, 'Y121', '100', item=0, index=2)
        reference(tree, 'Y163', '10', item=0, index=3)
        self.assertEqual(len(self.co2_missing(tree)), 1)
        reference(tree, 'Y121', '1', item=1)
        self.assertFalse(self.issues(tree))

    def test_item_trigger_and_quantity_cannot_leak_to_another_item(self):
        tree = fgas_tree('Y154', procedures=('10', '10'))
        reference(tree, 'Y123', 'REG2', item=2)
        reference(tree, 'Y121', '1', index=2, item=1)
        self.assertEqual([i['path'] for i in self.co2_missing(tree)], [SHIP + '/GoodsItem[2]/AdditionalReference'])
        reference(tree, 'Y121', '2', index=2, item=2)
        self.assertFalse(self.issues(tree))

    def test_header_trigger_requires_each_item_quantity(self):
        tree = fgas_tree(header=True, procedures=('10', '10'))
        self.assertEqual(len(self.co2_missing(tree)), 2)
        reference(tree, 'Y121', '1', item=1)
        self.assertEqual([i['path'] for i in self.co2_missing(tree)], [SHIP + '/GoodsItem[2]/AdditionalReference'])
        reference(tree, 'Y121', '2', item=2)
        self.assertFalse(self.issues(tree))

    def test_shipment_scope_never_inherits_another_shipment(self):
        tree = fgas_tree(header=True)
        reference(tree, 'Y121', '1')
        put_at(tree, 'GoodsShipment[2]/GoodsItem/Procedure/requestedProcedure', '31')
        self.assertFalse(self.issues(tree))
        put_at(tree, 'GoodsShipment[2]/AdditionalReference/type', 'Y161')
        paths = [i['path'] for i in self.issues(tree)]
        self.assertTrue(paths)
        self.assertTrue(all('/GoodsShipment[2]/' in p for p in paths), paths)

    def test_y123_reference_required_once_per_header_even_with_multiple_items(self):
        tree = fgas_tree(header=True, procedures=('10', '10'))
        reference(tree, 'Y123', '', item=0)
        reference(tree, 'Y121', '1', item=1)
        reference(tree, 'Y121', '1', item=2)
        self.assertEqual([i['path'] for i in self.issues(tree)], [SHIP + '/AdditionalReference[1]/referenceNumber[1]'])

    def test_other_trigger_numbers_are_not_made_required(self):
        for code in ['Y154', 'Y161', 'Y168']:
            tree = fgas_tree(code)
            reference(tree, code, '')
            reference(tree, 'Y121', '1', index=2)
            self.assertFalse(self.issues(tree), code)

    def test_recipient_can_be_in_current_item_or_its_consignment(self):
        tree = fgas_tree('Y154', procedures=('10', '10'))
        self.assertFalse(self.issues(tree))
        remove_at(tree, 'GoodsShipment/Consignment/Consignee')
        self.assertEqual([i['path'] for i in self.issues(tree)], [SHIP + '/GoodsItem[1]/Consignee'])
        put_at(tree, item_path(2) + 'Consignee/name', 'Kitos prekės gavėjas')
        self.assertTrue(self.issues(tree))
        put_at(tree, item_path(1) + 'Consignee/name', 'Šios prekės gavėjas')
        self.assertFalse(self.issues(tree))

    def test_empty_recipient_group_is_pending_without_inventing_identity_requirements(self):
        tree = fgas_tree('Y154')
        put_at(tree, 'GoodsShipment/Consignment/Consignee/name', '')
        report = self.check(tree)
        self.assertTrue(all(c['status'] == 'pending' for c in report[1] if c['path'].endswith('/Consignee')))
        put_at(tree, 'GoodsShipment/Consignment/Consignee/identificationNumber', 'TEST-RECIPIENT')
        self.assertTrue(all(c['status'] == 'alternative' for c in self.check(tree)[1] if c['path'].endswith('/Consignee')))

    def test_missing_consignment_does_not_create_unreachable_nested_target(self):
        tree = fgas_tree('Y154')
        remove_at(tree, 'GoodsShipment/Consignment')
        self.assertEqual([i['path'] for i in self.issues(tree)], [SHIP + '/GoodsItem[1]/Consignee'])
        self.assertFalse(any('/Consignment[' in c['path'] for c in self.check(tree)[1]))

    def test_only_allowed_procedures_and_existing_invalid_is_pending(self):
        for procedure in ['10', '21', '22', '23']:
            self.assertFalse(self.issues(fgas_tree('Y154', procedures=(procedure,))))
        for procedure in ['11', '31', '76']:
            tree = fgas_tree('Y154', procedures=(procedure,))
            self.assertEqual(len(self.issues(tree)), 1)
            path = SHIP + '/GoodsItem[1]/Procedure[1]/requestedProcedure[1]'
            report = self.check(tree, existing_issues=[{'path': path}])
            self.assertFalse(report[0])
            self.assertEqual(next(c for c in report[1] if c['path'] == path)['status'], 'pending')
        tree = fgas_tree('Y154', procedures=('',))
        self.assertTrue(any(c['status'] == 'pending' and 'requestedProcedure' in c['path'] for c in self.check(tree)[1]))

    def test_exporter_eori_missing_or_dummy_and_group_navigation(self):
        for eori in ['', 'LT999999999999999', 'lt999999999999999']:
            tree = fgas_tree('Y154')
            put_at(tree, 'Exporter/identificationNumber', eori)
            self.assertEqual([i['path'] for i in self.issues(tree)], ['Declaration/Exporter[1]/identificationNumber[1]'])
        remove_at(tree, 'Exporter')
        self.assertEqual([i['path'] for i in self.issues(tree)], ['Declaration/Exporter'])

    def test_unknown_codes_leave_application_and_missing_quantity_pending(self):
        for code in ['', 'XXXX']:
            tree = fgas_tree(code)
            self.assertFalse(self.issues(tree))
            self.assertEqual(self.check(tree)[2]['notes'], [])
            self.assertTrue(any(c['status'] == 'pending' for c in self.check(tree)[1]))
        tree = fgas_tree('Y154')
        reference(tree, '', '', index=2)
        self.assertFalse(self.co2_missing(tree))
        self.assertTrue(any(c['status'] == 'pending' and 'Y121' in c['reason'] for c in self.check(tree)[1]))
        reference(tree, 'Y121', '1', index=3)
        reference(tree, 'Y121', '2', index=4)
        self.assertTrue(any('dubliuojasi' in i['message'] for i in self.issues(tree)))

    def test_missing_or_inactive_dated_list_does_not_assume_trigger(self):
        with patch('app.services.ex_goods_validation.SNAPSHOT', Path('/missing.sqlite')):
            report = inspect(SPEC['id'], fgas_tree())
        self.assertIn('5CMP', report['classifier_checks']['unavailable_lists'])
        self.assertFalse(any(i.get('kind') == 'conditional' and 'R1221LT' in i['rules'] for i in report['issues']))
        with patch('app.services.ex_fgas_validation.date') as clock:
            clock.today.return_value = date(2026, 5, 28)
            result = self.check(fgas_tree())
        self.assertFalse(result[0])
        self.assertTrue(result[1])
        self.assertEqual(result[2]['notes'], [])

    def test_y121_without_fgas_trigger_does_not_activate_fgas_requirements(self):
        tree = document()
        reference(tree, 'Y121', '1')
        self.assertEqual(self.check(tree)[:2], ([], []))
        self.assertEqual(self.check(tree)[2]['notes'], [])

    def test_public_report_preserves_ods_rules_and_adds_one_fgas_rule(self):
        tree = fgas_tree()
        licence(tree)
        report = inspect(SPEC['id'], tree)
        assert_ex_rule_coverage(self, report)
        self.assertEqual(report['conditional_checks']['rules'].count('R1221LT'), 1)
        notes = report['conditional_checks']['notes']
        self.assertEqual(len(notes), len(set(notes)))
        self.assertTrue(all(isinstance(note, str) and note.strip() for note in notes))
        self.assertTrue(any('R942LT' in note for note in report['conditional_checks']['notes']))
        rules = {r for i in report['issues'] if i.get('kind') == 'conditional' for r in i['rules']}
        self.assertTrue({'R1212LT', 'R1221LT'} <= rules)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])

    def test_other_profiles_remain_outside_rule_scope(self):
        for fid in ['im-ie415-3.10', 'tr-cc015c-4.00', 'ex-ie615-3.10']:
            spec = profile(fid)
            result = validate_fgas_conditions(spec, blank(spec['tree']))
            self.assertEqual((result[0], result[1], result[2]['rules']), ([], [], []))


if __name__ == '__main__':
    unittest.main()
