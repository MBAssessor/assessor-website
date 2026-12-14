from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from datetime import date
from pathlib import Path
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_certificate_validation import PAGES, certificate_format, validate_certificate_conditions
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import put_at
from test_ex_special_validation import reference, item_path
from test_ex_fgas_validation import remove_at

SHIP = 'Declaration/GoodsShipment[1]'
ODS = 'EXP-ABCD1234-A1B2-2026-12345678'


def supporting(tree, code='E013', number=ODS, item=1, index=1, line=''):
    path = (item_path(item) if item else 'GoodsShipment[1]/') + f'SupportingDocument[{index}]/'
    for tag, text in [('type', code), ('referenceNumber', number), ('documentLineItemNumber', line)]:
        put_at(tree, path + tag, text)


def consignee(tree, item=1, name='Gavėjas UAB', eori='LTTEST12345'):
    put_at(tree, item_path(item) + 'Consignee/name', name)
    put_at(tree, item_path(item) + 'Consignee/identificationNumber', eori)


class TestExCertificateConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_certificate_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(result[2]['complete'])
        self.assertEqual(set(result[2]['rules']), set(PAGES))
        return result

    def issues(self, tree, rule=None, **kwargs):
        issues = self.check(tree, **kwargs)[0]
        return [i for i in issues if not rule or rule in i['rules']]

    def two_items(self, header=False):
        tree = document(procedures=('10', '10'))
        supporting(tree, item=0 if header else 1)
        if not header:
            supporting(tree, item=2)
        consignee(tree, 1)
        consignee(tree, 2)
        return tree

    def test_coi_suffix_and_country_case_ascii(self):
        for suffix in ['', '/1', '/12']:
            self.assertTrue(certificate_format('SupportingDocument', 'C644', 'COI.LT.2026.1234567' + suffix))
        for number in ['COI.lt.2026.1234567', 'COI.LT.2026.1234567/', 'COI.LT.2026.1234567/123',
                       'COI.LT.2026.123456', 'COI.LT.2026.１２３４５６７', 'COI.LT.2026.1234567\n']:
            self.assertFalse(certificate_format('SupportingDocument', 'C644', number), number)

    def test_ods_licence_lengths_prefix_and_exact_digits(self):
        for code, prefix in [('L100', 'IMP'), ('E013', 'EXP')]:
            for body in ['abcd', 'AB12Cd34']:
                self.assertTrue(certificate_format('SupportingDocument', code, prefix + '-' + body + '-a1B2-2000-12345678'))
            for body in ['ABC', '123456789', 'AB.C']:
                self.assertFalse(certificate_format('SupportingDocument', code, prefix + '-' + body + '-ABCD-2026-12345678'))
            for number in [prefix + '-ABCD-ABC-2026-12345678', prefix + '-ABCD-ABCD-026-12345678',
                           prefix + '-ABCD-ABCD-2026-1234567', prefix.lower() + '-ABCD-ABCD-2026-12345678']:
                self.assertFalse(certificate_format('SupportingDocument', code, number), number)
        self.assertFalse(certificate_format('SupportingDocument', 'E013', ODS.replace('EXP', 'IMP')))

    def test_each_ched_noa_prefix_and_optional_suffix(self):
        for code, prefix in [('C085', 'CHEDPP'), ('C678', 'CHEDD'), ('C640', 'CHEDA'), ('N853', 'CHEDP'), ('C646', 'NOA')]:
            for suffix in ['', 'R', 'V']:
                self.assertTrue(certificate_format('SupportingDocument', code, prefix + '.LT.2026.1234567' + suffix))
            for suffix in ['X', 'RV', 'r', '/1']:
                self.assertFalse(certificate_format('SupportingDocument', code, prefix + '.LT.2026.1234567' + suffix))
            self.assertFalse(certificate_format('SupportingDocument', code, 'OTHER.LT.2026.1234567'))

    def test_cultural_goods_both_prefixes_all_three_document_types(self):
        for code in ['L049', 'L050', 'L065']:
            for prefix in ['ICGL', 'ICGS']:
                for suffix in ['', 'R', 'V']:
                    self.assertTrue(certificate_format('SupportingDocument', code, prefix + '.LT.2026.1234567' + suffix))
            self.assertFalse(certificate_format('SupportingDocument', code, 'ICGD.LT.2026.1234567'))

    def test_cultural_reference_na_exact_and_cbam_shape(self):
        for code in ['Y138', 'Y139']:
            for number in ['NA', 'ICGD.LT.2026.1234567']:
                self.assertTrue(certificate_format('AdditionalReference', code, number))
            for number in ['na', '', 'ICGD.LT.2026.1234567R', 'ICGL.LT.2026.1234567']:
                self.assertFalse(certificate_format('AdditionalReference', code, number))
        for suffix in ['ABC12345678901', 'aBc12345678901']:
            self.assertTrue(certificate_format('AdditionalReference', 'Y128', 'CBAM-LT-2026-' + suffix))
        for number in ['CBAM-lt-2026-ABC12345678901', 'CBAM-LT-2026-AB12345678901', 'CBAM-LT-2026-ABC1234567890']:
            self.assertFalse(certificate_format('AdditionalReference', 'Y128', number))
        self.assertIsNone(certificate_format('AdditionalReference', 'Y123', 'REGISTRATION'))

    def test_format_issues_target_exact_row_at_both_levels(self):
        for item in [0, 1, 2]:
            tree = document(procedures=('10', '10'))
            supporting(tree, 'C644', 'BAD', item=item, index=2, line='1')
            base = SHIP if not item else SHIP + f'/GoodsItem[{item}]'
            issue = self.issues(tree, 'R1232LT')
            self.assertEqual([i['path'] for i in issue], [base + '/SupportingDocument[2]/referenceNumber[1]'])
            self.assertEqual(issue[0]['source_pages'], [514, 515, 516])
            self.assertIn('COI.', issue[0]['message'])
            supporting(tree, 'C644', 'COI.LT.2026.1234567/12', item=item, index=2, line='1')
            self.assertFalse(self.issues(tree, 'R1232LT'))

    def test_additional_reference_formats_are_not_unconditional(self):
        for item in [0, 1]:
            tree = document()
            reference(tree, 'Y138', '', item=item)
            self.assertEqual(len(self.issues(tree, 'R1232LT')), 1)
            reference(tree, 'Y138', 'NA', item=item)
            self.assertFalse(self.issues(tree, 'R1232LT'))
            reference(tree, 'Y123', 'REG', item=item)
            self.assertFalse(self.issues(tree, 'R1232LT'))

    def test_required_line_number_each_code_and_level_without_borrowing(self):
        codes = {'C640', 'C678', 'N853', 'C085', 'C644', 'L049', 'L050', 'L065', 'C646'}
        # Exercise every documented branch independently of snapshot completeness.
        with patch('app.services.ex_certificate_validation.dated_lists', return_value=({'3CMP': codes, '5CMP': {'Y123'}}, [])):
            for code in codes:
                for item in [0, 1, 2]:
                    tree = document(procedures=('10', '10'))
                    supporting(tree, code, 'X', item=item, index=1, line='99')
                    supporting(tree, code, 'X', item=item, index=2)
                    paths = [i['path'] for i in self.issues(tree, 'R1224LT')]
                    base = SHIP if not item else SHIP + f'/GoodsItem[{item}]'
                    self.assertEqual(paths, [base + '/SupportingDocument[2]/documentLineItemNumber[1]'], (code, item))
                    supporting(tree, code, 'X', item=item, index=2, line='1')
                    self.assertFalse(self.issues(tree, 'R1224LT'))
        tree = document()
        supporting(tree, item=1)
        self.assertFalse(self.issues(tree, 'R1224LT'))

    def test_equal_recipients_for_header_and_item_certificates(self):
        for header in [True, False]:
            tree = self.two_items(header)
            self.assertFalse(self.issues(tree, 'R1226LT'))
            conditions = [c for c in self.check(tree)[1] if 'R1226LT' in c['rules']]
            self.assertEqual(len(conditions), 2)

    def test_each_recipient_field_and_omission_are_compared(self):
        for tag, text in [('name', 'Kitas gavėjas'), ('identificationNumber', 'LTOTHER'), ('identificationNumber', '')]:
            tree = self.two_items()
            put_at(tree, item_path(2) + 'Consignee/' + tag, text)
            issues = self.issues(tree, 'R1226LT')
            self.assertEqual([i['path'] for i in issues], [SHIP + '/GoodsItem[2]/Consignee[1]/' + tag + '[1]'])
            self.assertIn('prekės 1', issues[0]['message'])
        tree = self.two_items()
        for i in [1, 2]:
            for field, val in [('streetAndNumber', 'Gatvė 1'), ('city', 'Vilnius'), ('country', 'LT'), ('postcode', '01001')]:
                put_at(tree, item_path(i) + 'Consignee/Address/' + field, val)
        self.assertFalse(self.issues(tree, 'R1226LT'))
        put_at(tree, item_path(2) + 'Consignee/Address/postcode', '01002')
        self.assertEqual(len(self.issues(tree, 'R1226LT')), 1)

    def test_xml_order_and_empty_placeholders_do_not_create_mismatches(self):
        tree = self.two_items()
        item = [n for n in tree['children'] if n['tag'] == 'GoodsShipment'][0]['children']
        second = [n for n in item if n['tag'] == 'GoodsItem'][1]
        party = [n for n in second['children'] if n['tag'] == 'Consignee'][0]
        party['children'].reverse()
        put_at(tree, item_path(2) + 'Consignee/Address/postcode', '')
        self.assertFalse(self.issues(tree, 'R1226LT'))

    def test_name_case_is_not_silently_rewritten(self):
        tree = self.two_items()
        put_at(tree, item_path(2) + 'Consignee/name', 'GAVĖJAS UAB')
        self.assertEqual(len(self.issues(tree, 'R1226LT')), 1)

    def test_different_numbers_do_not_share_recipients(self):
        tree = self.two_items()
        supporting(tree, item=2, number=ODS[:-1] + '9')
        consignee(tree, 2, 'Kitas gavėjas')
        self.assertFalse(self.issues(tree, 'R1226LT'))

    def test_duplicate_header_and_item_reference_is_compared_once(self):
        tree = self.two_items(header=True)
        supporting(tree, item=2)
        supporting(tree, item=2, index=2)
        consignee(tree, 2, 'Kitas gavėjas')
        self.assertEqual(len(self.issues(tree, 'R1226LT')), 1)

    def test_all_fgas_types_compare_exact_type_and_number(self):
        for code in ['Y123', 'Y154', 'Y161', 'Y168']:
            for header in [False, True]:
                tree = document(procedures=('10', '10'))
                reference(tree, code, 'REG', item=0 if header else 1)
                if not header:
                    reference(tree, code, 'REG', item=2)
                consignee(tree, 1)
                consignee(tree, 2, 'Kitas gavėjas')
                self.assertEqual(len(self.issues(tree, 'R1226LT')), 1, (code, header))
        # Do not infer an external certificate identity across different types.
        tree = document(procedures=('10', '10'))
        reference(tree, 'Y123', 'REG', item=1)
        reference(tree, 'Y154', 'REG', item=2)
        consignee(tree, 1)
        consignee(tree, 2, 'Kitas gavėjas')
        self.assertFalse(self.issues(tree, 'R1226LT'))
        reference(tree, 'Y154', 'REG', item=0)
        reference(tree, 'Y168', 'REG', item=2)
        # Header Y154 still explicitly applies to both items.
        self.assertEqual(len(self.issues(tree, 'R1226LT')), 1)

    def test_optional_empty_or_invalid_numbers_never_merge_certificates(self):
        for code in ['Y123', 'Y154', 'Y161', 'Y168']:
            tree = document(procedures=('10', '10'))
            for i in [1, 2]:
                reference(tree, code, '', item=i)
                consignee(tree, i, 'Gavėjas ' + str(i))
            self.assertFalse(self.issues(tree, 'R1226LT'))
            self.assertTrue(any(c['status'] == 'pending' for c in self.check(tree)[1]))
        tree = self.two_items()
        for i in [1, 2]:
            supporting(tree, number='BAD', item=i)
        self.assertFalse(self.issues(tree, 'R1226LT'))
        self.assertEqual(len(self.issues(tree, 'R1232LT')), 2)

    def test_only_declared_item_recipients_are_compared(self):
        tree = self.two_items(header=True)
        remove_at(tree, item_path(2) + 'Consignee')
        put_at(tree, 'GoodsShipment/Consignment/Consignee/name', 'Bendras siuntos gavėjas')
        self.assertFalse(self.issues(tree, 'R1226LT'))
        conditions = [c for c in self.check(tree)[1] if 'R1226LT' in c['rules']]
        self.assertEqual([c['path'] for c in conditions], [SHIP + '/GoodsItem[1]/Consignee[1]'])

    def test_empty_or_invalid_recipient_is_pending_not_equal_or_different(self):
        tree = self.two_items()
        consignee(tree, 2, '', '')
        result = self.check(tree)
        self.assertFalse(result[0])
        self.assertTrue(any(c['path'].endswith('GoodsItem[2]/Consignee[1]') and c['status'] == 'pending' for c in result[1]))
        consignee(tree, 2, 'Kitas gavėjas')
        kwargs = {'existing_issues': [{'path': SHIP + '/GoodsItem[2]/Consignee[1]/name[1]'}]}
        self.assertFalse(self.issues(tree, 'R1226LT', **kwargs))

    def test_item_certificate_does_not_apply_to_unrelated_item(self):
        tree = self.two_items()
        remove_at(tree, item_path(2) + 'SupportingDocument')
        consignee(tree, 2, 'Kitas gavėjas')
        self.assertFalse(self.issues(tree, 'R1226LT'))

    def test_missing_snapshot_inactive_or_unknown_codes_leave_conditions_pending(self):
        tree = document()
        supporting(tree, 'C640', 'BAD')
        with patch('app.services.ex_goods_validation.SNAPSHOT', Path('/missing.sqlite')):
            result = self.check(tree)
        self.assertFalse(result[0])
        self.assertEqual(result[2]['unavailable_lists'], ['3CMP', '5CMP'])
        with patch('app.services.ex_certificate_validation.date') as clock:
            clock.today.return_value = date(2026, 5, 28)
            result = self.check(tree)
        self.assertFalse(result[0])
        self.assertTrue(result[1])
        supporting(tree, 'XXXX', 'BAD')
        self.assertFalse(self.issues(tree))
        supporting(tree, 'L049', 'BAD')
        # This code is documented but absent in the installed snapshot.
        self.assertFalse(self.issues(tree))
        self.assertTrue(any(c['status'] == 'pending' for c in self.check(tree)[1]))

    def test_existing_type_or_reference_error_does_not_certify_matching(self):
        tree = self.two_items()
        consignee(tree, 2, 'Kitas gavėjas')
        base = SHIP + '/GoodsItem[2]/SupportingDocument[1]'
        for field in ['type', 'referenceNumber']:
            self.assertFalse(self.issues(tree, 'R1226LT', existing_issues=[{'path': base + '/' + field + '[1]'}]))
        self.assertFalse(self.issues(tree, unavailable_lists=['3CMP']))

    def test_public_report_keeps_draft_and_partial_validation_contract(self):
        tree = self.two_items()
        supporting(tree, 'C644', 'BAD', item=2, index=2)
        consignee(tree, 2, 'Kitas gavėjas')
        before = copy.deepcopy(tree)
        report = inspect(SPEC['id'], tree)
        self.assertEqual(tree, before)
        assert_ex_rule_coverage(self, report)
        rules = {r for i in report['issues'] if i.get('kind') == 'conditional' for r in i['rules']}
        self.assertTrue(set(PAGES) <= rules)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['conditional_checks']['complete'])
        self.assertEqual(report['conditional_checks']['pending_fields'], len({c['path'] for c in report['field_conditions'] if c['status'] == 'pending'}))

    def test_other_profiles_remain_outside_scope(self):
        for identifier in ['im-ie415-3.10', 'tr-cc015c-4.00', 'ex-ie615-3.10']:
            spec = profile(identifier)
            result = validate_certificate_conditions(spec, blank(spec['tree']))
            self.assertEqual((result[0], result[1], result[2]['rules']), ([], [], []))


if __name__ == '__main__':
    unittest.main()
