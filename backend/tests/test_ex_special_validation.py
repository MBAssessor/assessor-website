from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from pathlib import Path
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_special_validation import PAGES, validate_special_conditions, numeric_reference
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import goods, put_at


def item_path(index=1):
    return f'GoodsShipment[1]/GoodsItem[{index}]/'


def vehicle_code(tree, index=1, hs='870323', cn='19'):
    put_at(tree, item_path(index) + 'CommodityCode/harmonisedSystemSubheadingCode', hs)
    put_at(tree, item_path(index) + 'CommodityCode/combinedNomenclatureCode', cn)
    return tree


def vehicle(tree, index=1, **values):
    data = {'brand': '004', 'model': 'Test', 'colour': 'Mėlyna', 'yearOfProduction': '2020',
            'vinNumber': 'TEST-VIN', 'typeOfFuel': '05'} | values
    for tag, text in data.items():
        put_at(tree, item_path(index) + 'Vehicle/' + tag, text)
    return tree


def reference(tree, code='Y797', number='REG-1', index=1, item=1):
    prefix = item_path(item) if item else 'GoodsShipment/'
    put_at(tree, prefix + f'AdditionalReference[{index}]/type', code)
    put_at(tree, prefix + f'AdditionalReference[{index}]/referenceNumber', number)


def licence(tree, item=1, index=1, quantity=None, code='E013'):
    prefix = item_path(item) if item else 'GoodsShipment/'
    put_at(tree, prefix + f'SupportingDocument[{index}]/type', code)
    put_at(tree, prefix + f'SupportingDocument[{index}]/referenceNumber', 'LICENCE-' + str(index))
    if quantity is not None:
        put_at(tree, prefix + f'SupportingDocument[{index}]/quantity', quantity)
    return tree


def ods_tree():
    tree = goods(document())
    licence(tree)
    reference(tree)
    put_at(tree, 'Exporter/identificationNumber', 'LTTEST12345')
    return tree


class TestExSpecialConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        report = validate_special_conditions(SPEC, tree, **kwargs)
        self.assertEqual(before, tree)
        self.assertFalse(report[2]['complete'])
        return report

    def issues(self, tree, rule, **kwargs):
        return [i for i in self.check(tree, **kwargs)[0] if rule in i['rules']]

    def condition(self, tree, rule, suffix, **kwargs):
        return next(c for c in self.check(tree, **kwargs)[1] if rule in c['rules'] and c['path'].endswith(suffix))

    def test_vehicle_prefix_does_not_inherit_from_another_item(self):
        tree = vehicle_code(document(procedures=('10', '10')), 2)
        self.assertEqual([i['path'] for i in self.issues(tree, 'R920LT')], ['Declaration/' + item_path(2) + 'Vehicle'])
        vehicle(tree, 1)
        self.assertEqual(len(self.issues(tree, 'R920LT')), 1)
        vehicle(tree, 2)
        self.assertFalse(self.issues(tree, 'R920LT'))

    def test_nonvehicle_code_is_optional_not_prohibited_and_bad_code_pending(self):
        tree = vehicle(vehicle_code(document(), hs='010121', cn='00'))
        self.assertEqual(self.condition(tree, 'R920LT', '/Vehicle')['status'], 'optional')
        for hs, cn in [('870323', ''), ('87032X', '19'), ('870323', '1'), ('999999', '99')]:
            vehicle_code(tree, hs=hs, cn=cn)
            self.assertEqual(self.condition(tree, 'R920LT', '/Vehicle')['status'], 'pending')
            self.assertFalse(self.issues(tree, 'R920LT'))

    def test_dated_vehicle_list_not_available_means_pending(self):
        with patch('app.services.ex_goods_validation.SNAPSHOT', Path('/not-installed.sqlite')):
            report = inspect(SPEC['id'], vehicle_code(document()))
        self.assertIn('200NOV', report['classifier_checks']['unavailable_lists'])
        self.assertTrue(all(c['status'] == 'pending' for c in report['field_conditions'] if c['rules'] == ['R920LT']))

    def test_vehicle_and_gun_exclusion_is_scoped_to_one_goods(self):
        tree = vehicle(document(procedures=('10', '10')))
        put_at(tree, item_path(2) + 'Gun/sequenceNumber', '1')
        self.assertFalse(self.issues(tree, 'R919LT'))
        vehicle(tree, 2)
        self.assertEqual([i['path'] for i in self.issues(tree, 'R919LT')], ['Declaration/' + item_path(2) + 'Gun'])

    def test_production_year_requires_exactly_four_ascii_digits(self):
        for year, bad in [('2020', False), ('999', True), ('20200', True), ('+2020', True),
                          ('2020.0', True), ('２０２０', True), ('', False)]:
            self.assertEqual(bool(self.issues(vehicle(document(), yearOfProduction=year), 'R921LT')), bad, year)

    def test_engine_capacity_depends_on_all_official_fuel_types(self):
        for fuel, required in [('01', True), ('02', True), ('03', True), ('04', True), ('06', True), ('05', False), ('07', False)]:
            tree = vehicle(document(), typeOfFuel=fuel)
            issues = self.issues(tree, 'R922LT')
            self.assertEqual(bool(issues), required, fuel)
            if required:
                self.assertEqual(len(issues), 1)  # Overlapping R963LT is not a second identical issue.
                self.assertEqual('R963LT' in issues[0]['rules'], fuel != '06')
            vehicle(tree, typeOfFuel=fuel, capacityOfEngine='1500')
            self.assertFalse(self.issues(tree, 'R922LT'))
        for fuel in ['', 'ZZ']:
            self.assertEqual(self.condition(vehicle(document(), typeOfFuel=fuel), 'R922LT', '/capacityOfEngine[1]')['status'], 'pending')

    def test_other_brand_requires_description_without_erasing_it_for_known_brand(self):
        tree = vehicle(document(), brand='000')
        self.assertEqual(len(self.issues(tree, 'R923LT')), 1)
        vehicle(tree, brand='000', description='Individualus modelis')
        self.assertFalse(self.issues(tree, 'R923LT'))
        vehicle(tree, brand='004')
        self.assertFalse(self.issues(tree, 'R923LT'))
        vehicle(tree, brand='ZZZ')
        self.assertEqual(self.condition(tree, 'R923LT', '/description[1]')['status'], 'pending')

    def test_no_e013_does_not_demand_registration(self):
        tree = goods(document())
        self.assertFalse(self.issues(tree, 'R1212LT'))
        licence(tree, code='N380')
        self.assertFalse(self.issues(tree, 'R1212LT'))
        self.assertEqual(self.check(tree)[2]['notes'], [])
        licence(tree, code='XXXX')
        self.assertEqual(self.condition(tree, 'R1212LT', '/AdditionalReference')['status'], 'pending')

    def test_one_registration_required_at_item_or_shipment_level(self):
        for item in [1, 0]:
            tree = goods(document())
            licence(tree)
            put_at(tree, 'Exporter/identificationNumber', 'LTTEST12345')
            self.assertTrue(any('Y797' in i['message'] for i in self.issues(tree, 'R1212LT')))
            reference(tree, item=item)
            self.assertFalse(self.issues(tree, 'R1212LT'))
            reference(tree, number='', item=item)
            self.assertTrue(any(i['path'].endswith('/referenceNumber[1]') for i in self.issues(tree, 'R1212LT')))

    def test_registration_duplicate_counts_header_and_current_item_together(self):
        tree = ods_tree()
        reference(tree, item=0)
        self.assertTrue(any('dabar rasta 2' in i['message'] for i in self.issues(tree, 'R1212LT')))
        tree = goods(document(procedures=('10', '10')))
        licence(tree, item=2)
        reference(tree, item=1)
        self.assertTrue(any(i['path'].endswith('GoodsItem[2]/AdditionalReference') and 'rasta 0' in i['message'] for i in self.issues(tree, 'R1212LT')))

    def test_shipment_licence_is_checked_for_every_item_without_invented_quantity_field(self):
        tree = goods(document(procedures=('10', '10')))
        goods(tree, 2, net='')
        licence(tree, item=0)
        reference(tree, item=0)
        put_at(tree, 'Exporter/identificationNumber', 'LTTEST12345')
        issues = self.issues(tree, 'R1212LT')
        self.assertEqual([i['path'] for i in issues], ['Declaration/' + item_path(2) + 'netMass[1]'])
        put_at(tree, item_path(2) + 'supplementaryUnits', '3')
        self.assertFalse(self.issues(tree, 'R1212LT'))
        self.assertFalse(any('/GoodsShipment[1]/SupportingDocument[1]/quantity' in c['path'] for c in self.check(tree)[1]))

    def test_quantity_alternatives_are_not_three_simultaneous_requirements(self):
        for target in ['netMass', 'supplementaryUnits', 'SupportingDocument[1]/quantity']:
            tree = ods_tree()
            put_at(tree, item_path() + 'netMass', '')
            self.assertTrue(any('Trūksta E013 kiekio' in i['message'] for i in self.issues(tree, 'R1212LT')))
            put_at(tree, item_path() + target, '2.125')
            self.assertFalse(self.issues(tree, 'R1212LT'), target)

    def test_another_document_quantity_cannot_satisfy_e013(self):
        tree = ods_tree()
        put_at(tree, item_path() + 'netMass', '')
        licence(tree, index=2, quantity='10', code='N380')
        self.assertTrue(any(i['path'].endswith('SupportingDocument[1]/quantity[1]') for i in self.issues(tree, 'R1212LT')))
        licence(tree, quantity='0')
        self.assertEqual(self.condition(tree, 'R1212LT', 'SupportingDocument[1]/quantity[1]')['status'], 'pending')

    def test_y798_y799_optional_single_numeric_references(self):
        tree = ods_tree()
        self.assertFalse(self.issues(tree, 'R1212LT'))
        reference(tree, 'Y798', '12.123456', index=2)
        reference(tree, 'Y799', '0', index=3)
        self.assertFalse(self.issues(tree, 'R1212LT'))
        reference(tree, 'Y798', '2', index=4)
        self.assertTrue(any(i['path'].endswith('AdditionalReference[4]/type[1]') for i in self.issues(tree, 'R1212LT')))
        reference(tree, 'Y799', 'bad', index=3)
        self.assertTrue(any(i['path'].endswith('AdditionalReference[3]/referenceNumber[1]') for i in self.issues(tree, 'R1212LT')))
        reference(tree, 'Y799', '', index=3)
        self.assertTrue(any(i['path'].endswith('AdditionalReference[3]/referenceNumber[1]') for i in self.issues(tree, 'R1212LT')))

    def test_numeric_reference_precision_and_size(self):
        for number in ['0', '12.123456', '1234567890123456', '000012.500000', '-1.5', '+1']:
            self.assertTrue(numeric_reference(number), number)
        for number in ['NaN', '1e3', '1,5', '12345678901234567', '1.1234567', '1' * 2000, '１２']:
            self.assertFalse(numeric_reference(number), number)

    def test_ods_procedure_scope_and_known_invalid_combination_remains_pending(self):
        for procedure in ['10', '11', '21', '22', '23', '31']:
            tree = ods_tree()
            put_at(tree, item_path() + 'Procedure/requestedProcedure', procedure)
            self.assertFalse(self.issues(tree, 'R1212LT'))
        tree = ods_tree()
        put_at(tree, item_path() + 'Procedure/requestedProcedure', '76')
        self.assertTrue(any(i['path'].endswith('requestedProcedure[1]') for i in self.issues(tree, 'R1212LT')))
        path = 'Declaration/' + item_path() + 'Procedure[1]/requestedProcedure[1]'
        self.assertEqual(self.condition(tree, 'R1212LT', '/requestedProcedure[1]', existing_issues=[{'path': path}])['status'], 'pending')

    def test_dummy_or_missing_exporter_eori_not_accepted_for_e013(self):
        for eori in ['', 'LT999999999999999', 'lt999999999999999']:
            tree = ods_tree()
            put_at(tree, 'Exporter/identificationNumber', eori)
            self.assertTrue(any(i['path'] == 'Declaration/Exporter[1]/identificationNumber[1]' for i in self.issues(tree, 'R1212LT')))

    def test_blank_reference_types_are_unresolved_not_guessed(self):
        tree = ods_tree()
        reference(tree, '', '', index=1)
        conditions = [c for c in self.check(tree)[1] if c['rules'] == ['R1212LT'] and 'Y797' in c['reason']]
        self.assertEqual(conditions[0]['status'], 'pending')
        self.assertFalse(any('rasta 0' in i['message'] for i in self.issues(tree, 'R1212LT')))

    def test_shared_reference_issue_is_not_duplicated_and_registration_is_not_fetched(self):
        tree = goods(document(procedures=('10', '10')))
        goods(tree, 2)
        licence(tree, item=0)
        reference(tree, item=0, number='')
        put_at(tree, 'Exporter/identificationNumber', 'LTTEST12345')
        refs = [i for i in self.issues(tree, 'R1212LT') if '/AdditionalReference[1]/referenceNumber[1]' in i['path']]
        self.assertEqual(len(refs), 1)
        self.assertIn('CERTEX', self.check(tree)[2]['notes'][0])

    def test_public_coverage_and_other_profiles_unchanged(self):
        report = inspect(SPEC['id'], ods_tree())
        assert_ex_rule_coverage(self, report)
        self.assertIn('CERTEX', report['conditional_checks']['notes'][0])
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertEqual(set(self.check(document())[2]['rules']), set(PAGES))
        for fid in ['im-ie415-3.10', 'tr-cc015c-4.00']:
            spec = profile(fid)
            result = validate_special_conditions(spec, blank(spec['tree']))
            self.assertEqual((result[0], result[1], result[2]['rules']), ([], [], []))


if __name__ == '__main__':
    unittest.main()
