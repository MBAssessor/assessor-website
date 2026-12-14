from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from datetime import date
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_information_validation import validate_information_conditions, PAGES
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import put_at
from test_ex_fgas_validation import remove_at

SHIP = 'GoodsShipment[1]'
ITEM = SHIP + '/GoodsItem[1]'


def information(tree, parent, index, code='L9D33', text='12', sequence=None):
    path = parent + f'/AdditionalInformation[{index}]'
    for tag, value in {'sequenceNumber': str(index) if sequence is None else sequence, 'code': code, 'text': text}.items():
        put_at(tree, path + '/' + tag, value)


class TestExInformationConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_information_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(result[2]['rules'], list(PAGES))
        self.assertFalse(result[2]['complete'])
        return result

    def issues(self, tree, rule, **kwargs):
        return [i for i in self.check(tree, **kwargs)[0] if i['rules'] == [rule]]

    def test_national_then_eu_is_reported_at_exact_later_code_on_both_levels(self):
        for parent in [SHIP, ITEM, SHIP + '/GoodsItem[2]']:
            tree = document(procedures=('10', '10'))
            information(tree, parent, 1, 'L9D31', 'Remontas')
            information(tree, parent, 2, '00100', '')
            issue = self.issues(tree, 'R751LT')[0]
            self.assertEqual(issue['path'], 'Declaration/' + parent + '/AdditionalInformation[2]/code[1]')
            self.assertIn('L9D31 (1 eilutė)', issue['message'])
            self.assertEqual(issue['source_pages'], [456])

    def test_eu_then_national_is_valid_and_empty_optional_text_stays_optional(self):
        tree = document()
        for n, code in enumerate(['00100', '00700', 'L9D31', 'L9D33'], 1):
            information(tree, ITEM, n, code, '12' if code == 'L9D33' else '')
        self.assertFalse(self.check(tree)[0])

    def test_order_uses_collection_order_not_sequence_number(self):
        tree = document()
        information(tree, ITEM, 1, 'L9D31', 'Remontas', sequence='99')
        information(tree, ITEM, 2, '00100', '', sequence='1')
        self.assertEqual(len(self.issues(tree, 'R751LT')), 1)

    def test_every_later_eu_row_points_to_first_national(self):
        tree = document()
        for n, code in enumerate(['L9D31', '00100', 'L9D33', '00700'], 1):
            information(tree, ITEM, n, code, '12')
        issues = self.issues(tree, 'R751LT')
        self.assertEqual(len(issues), 2)
        self.assertTrue(all('L9D31 (1 eilutė)' in i['message'] for i in issues))

    def test_parent_item_and_other_item_are_separate_lists(self):
        tree = document(procedures=('10', '10'))
        information(tree, SHIP, 1, 'L9D31', 'Remontas')
        information(tree, ITEM, 1, 'L9D33', '12')
        information(tree, SHIP + '/GoodsItem[2]', 1, '00100', '')
        self.assertFalse(self.issues(tree, 'R751LT'))

    def test_unknown_or_blank_code_does_not_invent_national_or_number_requirement(self):
        for code in ['', 'ZZZZZ', '99999', 'L9D3', '?0000']:
            tree = document()
            information(tree, ITEM, 1, code, 'Paaiškinimas')
            information(tree, ITEM, 2, '00100', '')
            issues, conditions, _ = self.check(tree)
            self.assertFalse(issues, code)
            self.assertTrue(any(c['status'] == 'pending' and c['rules'] == ['R1234LT'] for c in conditions))
            self.assertTrue(any(c['status'] == 'pending' and c['path'].endswith('AdditionalInformation[2]/code[1]') for c in conditions))

    def test_known_order_violation_survives_unknown_middle_row(self):
        tree = document()
        for n, code in enumerate(['L9D31', 'ZZZZZ', '00100'], 1):
            information(tree, ITEM, n, code, 'Remontas')
        self.assertEqual(len(self.issues(tree, 'R751LT')), 1)

    def test_unavailable_snapshot_and_list_leave_code_conditions_pending(self):
        for unavailable in ['6CMP', 'snapshot']:
            tree = document()
            information(tree, ITEM, 1, 'L9D33', '12 mėn.')
            information(tree, ITEM, 2, '00100', '')
            issues, conditions, _ = self.check(tree, unavailable_lists=[unavailable])
            self.assertFalse(issues)
            self.assertTrue(all(c['status'] == 'pending' for c in conditions if c['rules'][0] in {'R751LT','R1234LT'}))
        with patch('app.services.ex_information_validation.dated_lists', return_value=({}, ['6CMP'])):
            result = self.check(tree)
        self.assertEqual(result[2]['unavailable_lists'], ['6CMP'])
        self.assertFalse(result[0])

    def test_code_marked_invalid_by_structural_validation_is_not_used(self):
        tree = document()
        information(tree, ITEM, 1, text='12 mėn.')
        result = self.check(tree, existing_issues=[{'path':'Declaration/' + ITEM + '/AdditionalInformation[1]/code[1]'}])
        self.assertFalse(result[0])
        self.assertTrue(any(c['status']=='pending' and c['rules']==['R1234LT'] for c in result[1]))

    def test_classifier_validity_date_is_applied(self):
        tree = document()
        information(tree, ITEM, 1, 'L9D31', 'Remontas')
        information(tree, ITEM, 2, '00100', '')
        with patch('app.services.ex_information_validation.date') as current:
            current.today.return_value = date(2026, 7, 14)
            self.assertFalse(self.issues(tree, 'R751LT'))
            current.today.return_value = date(2026, 7, 15)
            self.assertEqual(len(self.issues(tree, 'R751LT')), 1)

    def test_l9d33_requires_text_and_points_to_same_row_on_both_levels(self):
        for parent in [SHIP, ITEM]:
            for text in ['', ' ', '12 mėn.', 'metai 1', '1,5', '1e2', 'NaN', 'Infinity', '１２', '12\n3']:
                tree = document()
                information(tree, parent, 1, 'L9D31', 'Remontas')
                information(tree, parent, 2, text=text)
                issues = self.issues(tree, 'R1234LT')
                self.assertEqual(len(issues), 1, text)
                self.assertEqual(issues[0]['path'], 'Declaration/' + parent + '/AdditionalInformation[2]/text[1]')
                self.assertEqual(issues[0]['source_pages'], [517])

    def test_l9d33_only_checks_documented_number_format_not_an_invented_range(self):
        for text in ['12', '01', '0', '+12', '-1', '1.5', '00012.00', '9'*100]:
            tree = document()
            information(tree, ITEM, 1, text=text)
            self.assertFalse(self.issues(tree, 'R1234LT'), text)

    def test_l9d33_missing_text_node_is_reported(self):
        tree = document()
        information(tree, ITEM, 1)
        remove_at(tree, ITEM + '/AdditionalInformation[1]/text')
        self.assertEqual(len(self.issues(tree, 'R1234LT')), 1)

    def test_non_l9d33_does_not_require_numeric_explanation(self):
        for text in ['12 mėnesių', 'Remontas', '']:
            tree = document()
            information(tree, ITEM, 1, 'L9D31', text)
            self.assertFalse(self.check(tree)[0])

    def test_text_edges_and_whitespace_only_preserved_and_reported(self):
        for text in [' Remontas', 'Remontas ', ' ', '\t', '\n', '\u00a0Remontas', '12\r']:
            tree = document()
            information(tree, ITEM, 1, 'L9D31', text)
            self.assertEqual(len(self.issues(tree, 'R580LT')), 1, repr(text))
        tree = document()
        information(tree, ITEM, 1, 'L9D31', 'Remontas  Lietuvoje')
        self.assertFalse(self.issues(tree, 'R580LT'))

    def test_allowed_lithuanian_punctuation_and_ascii_characters(self):
        tree = document()
        text = ''.join(chr(i) for i in range(33,127)) + ' ĄąČčĘęĖėĮįŠšŲųŪūŽž „”€—'
        information(tree, ITEM, 1, 'L9D31', text)
        self.assertFalse(self.issues(tree, 'R596LT'))

    def test_other_unicode_and_control_characters_identified_without_mutation(self):
        for char, label in [('é','„é“'), ('А','„А“'), ('“','„““'), ('–','„–“'), ('🙂','„🙂“'),
                            ('\t','tabuliacija'), ('\n','eilutės lūžis'), ('\r','eilutės grįžimo simbolis'),
                            ('\u00a0','nepertraukiamas tarpas'), ('\x00','U+0000')]:
            tree = document()
            information(tree, ITEM, 1, 'L9D31', 'A' + char + 'B')
            issues = self.issues(tree, 'R596LT')
            self.assertEqual(len(issues), 1, repr(char))
            self.assertIn(label, issues[0]['message'])

    def test_eight_same_non_digits_rejected_seven_allowed_digits_exempt(self):
        for char in ['A', 'ą', '-', ' ', '€']:
            for count in [7, 8]:
                tree = document()
                information(tree, ITEM, 1, 'L9D31', 'X' + char*count + 'Y')
                self.assertEqual(len(self.issues(tree, 'R596LT')), int(count==8))
        tree = document()
        information(tree, ITEM, 1, 'L9D31', '1111111111111111')
        self.assertFalse(self.issues(tree, 'R596LT'))

    def test_empty_optional_text_or_absent_information_does_not_add_issues(self):
        tree = document()
        issues, conditions, _ = self.check(tree)
        self.assertEqual(issues, [])
        self.assertTrue(any(c['path'] == 'Declaration/Declarant[1]/name[1]'
                            and c['rules'] == ['R596LT'] and c['status'] == 'pending'
                            for c in conditions))
        information(tree, ITEM, 1, '00100', '')
        self.assertFalse(self.check(tree)[0])
        remove_at(tree, ITEM + '/AdditionalInformation[1]/text')
        self.assertFalse(self.check(tree)[0])

    def test_description_and_declarant_name_bindings_remain_profile_scoped(self):
        tree = document()
        put_at(tree, ITEM + '/descriptionOfGoods', 'é'*8)
        issues = self.issues(tree, 'R596LT')
        self.assertEqual(len(issues), 2)
        self.assertTrue(all(i['path'] == 'Declaration/' + ITEM + '/descriptionOfGoods[1]' for i in issues))
        tree = document()
        put_at(tree, 'Declarant/name', 'é'*8)
        self.assertEqual([(i['path'], i['rules']) for i in self.check(tree)[0]],
                         [('Declaration/Declarant[1]/name[1]', ['R596LT'])])
        other = profile('im-ie415-3.10')
        result = validate_information_conditions(other, blank(other['tree']))
        self.assertEqual(result[0:2], ([], []))
        self.assertEqual(result[2]['rules'], [])

    def test_report_combines_duplicate_and_information_checks_and_stays_partial(self):
        tree = document()
        information(tree, ITEM, 1, text='12 mėn.')
        information(tree, ITEM, 2, text='12 mėn.')
        report = inspect(SPEC['id'], tree)
        assert_ex_rule_coverage(self, report)
        self.assertTrue(any('R1233LT' in i['rules'] for i in report['issues']))
        self.assertEqual(len([i for i in report['issues'] if i['rules']==['R1234LT']]), 2)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertIn('R931LT', report['conditional_checks']['rules'])
        self.assertFalse(any(c['rules']==['R931LT'] for c in report['field_conditions']))
        self.assertIn('R607LT', report['conditional_checks']['rules'])
        for rule in ['R1200LT']:
            self.assertNotIn(rule, report['conditional_checks']['rules'])


if __name__ == '__main__': unittest.main()
