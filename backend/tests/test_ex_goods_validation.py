from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, inspect, profile
from app.services.ex_goods_validation import PAGES, packaging_lists, validate_goods_conditions
from test_ex_conditional_validation import SPEC, SHIP, document


def put_at(tree, path, text):
    """Set an indexed canonical field, constructing optional schema groups as needed."""
    node, schema = tree, SPEC['tree']
    import re
    for segment in path.split('/'):
        tag, number = re.fullmatch(r'(\w+)(?:\[(\d+)\])?', segment).groups()
        number = int(number or 1)
        schema = next(c for c in schema['children'] if c['tag'] == tag)
        matches = [c for c in node['children'] if c['tag'] == tag]
        while len(matches) < number:
            added = blank(schema)
            node['children'].append(added)
            matches.append(added)
        node = matches[number - 1]
    node['text'] = text


def goods(tree, index=1, gross='10', net='8', packages=(('BX', '1', 'BOX-1'),)):
    prefix = f'GoodsShipment/GoodsItem[{index}]/'
    for tag, text in [('grossMass', gross), ('netMass', net), ('statisticalValue', '100')]:
        put_at(tree, prefix + tag, text)
    for pn, (kind, count, marks) in enumerate(packages, 1):
        for tag, text in [('typeOfPackages', kind), ('numberOfPackages', count), ('shippingMarks', marks)]:
            put_at(tree, prefix + f'Packaging[{pn}]/' + tag, text)
    return tree


class TestExGoodsConditions(unittest.TestCase):
    def check(self, tree, **kw):
        before = copy.deepcopy(tree)
        result = validate_goods_conditions(SPEC, tree, **kw)
        self.assertEqual(tree, before)
        self.assertFalse(result[2]['complete'])
        return result

    def rule_issues(self, tree, rule, **kw):
        return [i for i in self.check(tree, **kw)[0] if i['rules'] == [rule]]

    def condition(self, tree, rule, suffix, **kw):
        return next(c for c in self.check(tree, **kw)[1] if c['rules'] == [rule] and c['path'].endswith(suffix))

    def test_individual_net_mass_and_shared_package_zero_exception(self):
        tree = goods(document(), gross='1', net='2')
        self.assertEqual(len(self.rule_issues(tree, 'R907LT')), 1)
        goods(tree, gross='0', net='2', packages=(('BX', '0', 'BOX-1'),))
        self.assertFalse(self.rule_issues(tree, 'R907LT'))
        for bad in ['', 'NaN', '-1', '1e3', '1.0000001', '12345678901234567']:
            goods(tree, gross=bad, net='2')
            self.assertFalse(self.rule_issues(tree, 'R907LT'))
            self.assertEqual(self.condition(tree, 'R907LT', '/netMass[1]')['status'], 'pending')

    def test_gross_mass_follows_complete_package_total(self):
        for count, gross, bad in [('0', '1', True), ('0', '0', False), ('1', '0', True),
                                  ('2', '3', False), ('0', '', True), ('2', '', True)]:
            tree = goods(document(), gross=gross, packages=(('BX', count, 'BOX-1'),))
            self.assertEqual(bool(self.rule_issues(tree, 'R908LT')), bad, (count, gross))
        for count in ['', 'bad', '-1', '1.5', '123456789']:
            tree = goods(document(), gross='0', packages=(('BX', count, 'BOX-1'),))
            self.assertEqual(self.condition(tree, 'R908LT', '/grossMass[1]')['status'], 'pending')
            self.assertFalse(self.rule_issues(tree, 'R908LT'))
        tree = goods(document(), gross='1', packages=(('VG', '', ''),))
        self.assertEqual(self.condition(tree, 'R908LT', '/grossMass[1]')['status'], 'pending')
        self.assertFalse(self.rule_issues(tree, 'R927LT'))  # Do not demand a forbidden bulk count.

    def test_one_other_positive_gross_is_required_only_when_zero_declared(self):
        tree = goods(document(), gross='0', packages=(('BX', '0', 'BOX-1'),))
        self.assertEqual(len(self.rule_issues(tree, 'R909LT')), 1)
        goods(tree, 2, gross='', net='2')
        self.assertFalse(self.rule_issues(tree, 'R909LT'))
        self.assertEqual(self.condition(tree, 'R909LT', 'GoodsItem[1]/grossMass[1]')['status'], 'pending')
        goods(tree, 2, gross='0', net='2')
        self.assertEqual(len(self.rule_issues(tree, 'R909LT')), 2)
        goods(tree, 3, gross='5', net='2')
        self.assertFalse(self.rule_issues(tree, 'R909LT'))

    def test_decimal_totals_include_all_items_without_float_rounding(self):
        tree = goods(document(), gross='0.1', net='0.1')
        goods(tree, 2, gross='0.2', net='0.2')
        self.assertFalse(self.rule_issues(tree, 'R910LT'))
        goods(tree, 2, gross='0', net='0.2', packages=(('BX', '0', 'BOX-1'),))
        issues = self.rule_issues(tree, 'R910LT')
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]['path'], SHIP + '/GoodsItem[1]/grossMass[1]')
        self.assertIn('0.3', issues[0]['message'])
        goods(tree, gross='0.3', net='0.1')
        self.assertFalse(self.rule_issues(tree, 'R910LT'))
        goods(tree, 2, gross='', net='0.2')
        self.assertFalse(self.rule_issues(tree, 'R910LT'))
        self.assertEqual(self.condition(tree, 'R910LT', '/grossMass[1]')['status'], 'pending')

    def test_package_categories_use_official_lists(self):
        for kind, count_status, marks_status in [('VG', 'prohibited', 'optional'), ('NE', 'required', 'optional'), ('BX', 'required', 'required')]:
            tree = goods(document(), packages=((kind, '', ''),))
            self.assertEqual(self.condition(tree, 'R927LT', '/numberOfPackages[1]')['status'], count_status)
            self.assertEqual(self.condition(tree, 'R927LT', '/shippingMarks[1]')['status'], marks_status)
        tree = goods(document(), packages=(('VG', '1', ''),))
        self.assertEqual(len(self.rule_issues(tree, 'R927LT')), 1)
        for kind in ['', '??']:
            tree = goods(document(), packages=((kind, '', ''),))
            self.assertEqual(self.condition(tree, 'R927LT', '/numberOfPackages[1]')['status'], 'pending')
            self.assertFalse(self.rule_issues(tree, 'R927LT'))

    def test_shared_packages_must_match_another_item_and_not_bulk_or_unpacked(self):
        tree = goods(document(), gross='0', packages=(('BX', '0', 'SHARED'), ('BX', '1', 'SHARED')))
        self.assertEqual(len(self.rule_issues(tree, 'R926LT')), 1)  # Same item is not sufficient.
        goods(tree, 2, packages=(('BX', '1', 'OTHER'),))
        self.assertEqual(len(self.rule_issues(tree, 'R926LT')), 1)
        for kind, marks, bad in [('NE', 'SHARED', True), ('VG', 'SHARED', True), ('BX', 'shared', True), ('CT', 'SHARED', False)]:
            goods(tree, 2, packages=((kind, '1', marks),))
            self.assertEqual(bool(self.rule_issues(tree, 'R926LT')), bad, (kind, marks))
        goods(tree, 2, packages=(('BX', '', 'SHARED'),))
        self.assertFalse(self.rule_issues(tree, 'R926LT'))
        self.assertEqual(self.condition(tree, 'R926LT', 'Packaging[1]/numberOfPackages[1]')['status'], 'pending')

    def test_zero_and_positive_counts_cannot_mix_within_one_item(self):
        tree = goods(document(), packages=(('BX', '0', 'BOX-1'), ('CT', '2', 'BOX-1')))
        self.assertEqual([i['path'] for i in self.rule_issues(tree, 'R1038LT')], [SHIP + '/GoodsItem[1]/Packaging[2]/numberOfPackages[1]'])
        goods(tree, packages=(('BX', '0', 'BOX-1'), ('CT', '', 'BOX-1')))
        self.assertEqual(len(self.rule_issues(tree, 'R1038LT')), 1)
        goods(tree, packages=(('BX', '0', 'BOX-1'), ('CT', '0', 'BOX-1')))
        goods(tree, 2, packages=(('BX', '2', 'BOX-1'),))
        self.assertFalse(self.rule_issues(tree, 'R1038LT'))

    def test_unpacked_zero_is_rejected_at_original_index(self):
        tree = goods(document())
        goods(tree, 2, packages=(('BX', '1', 'BOX-1'), ('NE', '0', 'BOX-1')))
        self.assertEqual([i['path'] for i in self.rule_issues(tree, 'R1039LT')], [SHIP + '/GoodsItem[2]/Packaging[2]/typeOfPackages[1]'])

    def test_document_quantity_and_unit_pairs_include_zero_as_used(self):
        for tag, rule in [('PreviousDocument', 'R928LT'), ('SupportingDocument', 'R936LT')]:
            tree = goods(document())
            goods(tree, 2)
            prefix = 'GoodsShipment/GoodsItem[2]/' + tag + '[2]/'
            for quantity, unit, bad in [('', '', False), ('0', '', True), ('2.5', 'KGM', False), ('', 'KGM', True)]:
                put_at(tree, prefix + 'quantity', quantity)
                put_at(tree, prefix + 'measurementUnitAndQualifier', unit)
                issues = self.rule_issues(tree, rule)
                self.assertEqual(bool(issues), bad, (tag, quantity, unit))
                if bad:
                    self.assertEqual(issues[0]['path'], SHIP + '/GoodsItem[2]/' + tag + '[2]/measurementUnitAndQualifier[1]')

    def test_document_amount_currency_pair_and_group_scope(self):
        tree = goods(document())
        prefix = 'GoodsShipment/GoodsItem/SupportingDocument/'
        for amount, currency, bad in [('', '', False), ('0', '', True), ('12.5', 'EUR', False), ('', 'EUR', True)]:
            put_at(tree, prefix + 'amount', amount)
            put_at(tree, prefix + 'currency', currency)
            self.assertEqual(bool(self.rule_issues(tree, 'R1223LT')), bad)
        self.assertTrue(all('/GoodsItem[' in c['path'] for c in self.check(tree)[1]))

    def test_statistical_value_depends_on_additional_type(self):
        for additional in ['B', 'C', 'E', 'F']:
            tree = goods(document(additional=additional))
            self.assertEqual(len(self.rule_issues(tree, 'R905LT')), 1)
        tree = goods(document())
        put_at(tree, 'GoodsShipment/GoodsItem/statisticalValue', '')
        self.assertEqual(len(self.rule_issues(tree, 'R905LT')), 1)
        for kwargs in [{'existing_issues': [{'path': 'Declaration/additionalDeclarationType[1]'}]}, {'unavailable_lists': ['17CMP']}]:
            self.assertFalse(self.rule_issues(tree, 'R905LT', **kwargs))

    def test_date_filtered_lists_and_missing_snapshot_do_not_guess(self):
        with tempfile.NamedTemporaryFile(suffix='.sqlite', delete=False) as fixture:
            path = Path(fixture.name)
        try:
            with closing(sqlite3.connect(path)) as db:
                db.executescript('CREATE TABLE lists (id TEXT); CREATE TABLE entries (list_id TEXT, code TEXT, valid_from TEXT, valid_to TEXT);')
                for name, code in [('437COM', 'BX'), ('495COM', 'VG'), ('496COM', 'NE')]:
                    db.execute('INSERT INTO lists VALUES (?)', (name,))
                    db.execute('INSERT INTO entries VALUES (?,?,?,?)', (name, code, '2026-01-01', '2026-12-31'))
                db.commit()
            with patch('app.services.ex_goods_validation.SNAPSHOT', path):
                codes, missing = packaging_lists('2026-06-01')
                self.assertEqual(missing, [])
                self.assertEqual(codes['495COM'], {'VG'})
                self.assertEqual(len(packaging_lists('2027-01-01')[1]), 3)
            with patch('app.services.ex_goods_validation.SNAPSHOT', path.with_name('missing.sqlite')):
                tree = goods(document(), packages=(('BX', '', ''),))
                report = inspect(SPEC['id'], tree)
                self.assertTrue({'437COM', '495COM', '496COM'} <= set(report['classifier_checks']['unavailable_lists']))
                self.assertFalse(any(i.get('kind') == 'conditional' and i['rules'] == ['R927LT'] for i in report['issues']))
        finally:
            path.unlink()

    def test_public_inspection_preserves_unknowns_and_reports_honest_coverage(self):
        tree = goods(document(additional='?'), packages=(('??', '', ''),))
        report = inspect(SPEC['id'], tree)
        assert_ex_rule_coverage(self, report)
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['conditional_checks']['complete'])
        self.assertTrue(all(c['status'] == 'pending' for c in report['field_conditions'] if c['rules'][0] in ['R905LT', 'R927LT']))
        self.assertEqual(report['conditional_checks']['pending_fields'], len({c['path'] for c in report['field_conditions'] if c['status'] == 'pending'}))
        _, _, coverage = self.check(document())
        self.assertEqual(set(coverage['rules']), set(PAGES))
        for fid in ['im-ie415-3.10', 'tr-cc015c-4.00']:
            spec = profile(fid)
            issues, conditions, coverage = validate_goods_conditions(spec, blank(spec['tree']))
            self.assertEqual((issues, conditions, coverage['rules']), ([], [], []))


if __name__ == '__main__':
    unittest.main()
