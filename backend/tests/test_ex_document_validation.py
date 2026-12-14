from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from datetime import date
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_document_validation import validate_document_conditions, PAGES
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import put_at
from test_ex_fgas_validation import remove_at

SHIP = 'GoodsShipment[1]'
ITEM = SHIP + '/GoodsItem[1]'
ARC = '26LT' + 'A123456789012345' + '7'
ORDERED = [(SHIP + '/' + tag, national, eu) for tag, national, eu in
           [('SupportingDocument', '9AP0', 'N380'), ('AdditionalReference', '9IMI', 'Y001')]] + [
           (ITEM + '/' + tag, national, eu) for tag, national, eu in
           [('SupportingDocument', '9AP0', 'N380'), ('AdditionalReference', '9IMI', 'Y001')]]


def document_row(tree, collection, index, kind, reference='REF-123', item=None, sequence=None):
    values = {'sequenceNumber': str(index) if sequence is None else sequence,
              'type': kind, 'referenceNumber': reference}
    if item is not None:
        values['goodsItemIdentifier'] = item
    for tag, value in values.items():
        put_at(tree, collection + f'[{index}]/' + tag, value)


class TestExDocumentConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_document_conditions(SPEC, tree, **kwargs)
        self.assertEqual(before, tree)
        self.assertEqual(result[2]['rules'], list(PAGES))
        self.assertFalse(result[2]['complete'])
        return result

    def issues(self, tree, rule, **kwargs):
        return [i for i in self.check(tree, **kwargs)[0] if i['rules'] == [rule]]

    def test_document_types_use_opposite_national_prefix_to_additional_information(self):
        for collection, national, eu in ORDERED:
            tree = document()
            document_row(tree, collection, 1, national)
            document_row(tree, collection, 2, eu)
            issues = self.issues(tree, 'R750LT')
            self.assertEqual(len(issues), 1, collection)
            self.assertEqual(issues[0]['path'], 'Declaration/' + collection + '[2]/type[1]')
            self.assertIn(national + ' (1 eilutė)', issues[0]['message'])
            self.assertEqual(issues[0]['source_pages'], [456])

    def test_common_before_national_valid_at_both_levels(self):
        for collection, national, eu in ORDERED:
            tree = document()
            document_row(tree, collection, 1, eu)
            document_row(tree, collection, 2, national)
            self.assertFalse(self.issues(tree, 'R750LT'))

    def test_actual_order_not_sequence_numbers_and_no_auto_renumbering(self):
        tree = document()
        collection = ITEM + '/AdditionalReference'
        document_row(tree, collection, 1, '9IMI', sequence='99')
        document_row(tree, collection, 2, 'Y001', sequence='1')
        document_row(tree, collection, 3, 'Y001', sequence='2')
        self.assertEqual(len(self.issues(tree, 'R750LT')), 2)

    def test_collections_and_items_never_share_order_state(self):
        tree = document(procedures=('10', '10'))
        document_row(tree, SHIP + '/SupportingDocument', 1, '9AP0')
        document_row(tree, ITEM + '/SupportingDocument', 1, 'N380')
        document_row(tree, ITEM + '/AdditionalReference', 1, '9IMI')
        document_row(tree, SHIP + '/GoodsItem[2]/AdditionalReference', 1, 'Y001')
        self.assertFalse(self.issues(tree, 'R750LT'))

    def test_transport_at_consignment_and_item_uses_4cmp(self):
        # No national transport codes in the pinned 4CMP snapshot. A synthetic
        # dated list exercises the national branch without adding fictitious codes.
        from app.services.ex_goods_validation import dated_lists
        codes, missing = dated_lists({'3CMP','4CMP','5CMP','17CMP','444COM'}, '2026-09-26')
        for collection in [SHIP + '/Consignment[1]/TransportDocument', ITEM + '/TransportDocument']:
            tree = document()
            document_row(tree, collection, 1, 'N235')
            document_row(tree, collection, 2, 'N271')
            self.assertFalse(self.issues(tree, 'R750LT'))
            codes['4CMP'] = {'9TST', 'N235'}
            document_row(tree, collection, 1, '9TST')
            document_row(tree, collection, 2, 'N235')
            with patch('app.services.ex_document_validation.dated_lists', return_value=(codes, missing)):
                issues = self.issues(tree, 'R750LT')
            self.assertEqual([i['path'] for i in issues], ['Declaration/' + collection + '[2]/type[1]'])

    def test_unknown_code_before_common_leaves_order_pending(self):
        tree = document()
        collection = ITEM + '/AdditionalReference'
        for unknown in ['', 'XXXX', '9999', '?123']:
            document_row(tree, collection, 1, unknown)
            document_row(tree, collection, 2, 'Y001')
            issues, conditions, _ = self.check(tree)
            self.assertFalse(issues)
            later = [c for c in conditions if c['path'].endswith('AdditionalReference[2]/type[1]')]
            self.assertEqual(later[0]['status'], 'pending')

    def test_known_order_error_not_hidden_by_unknown_middle_row(self):
        tree = document()
        for i, code in enumerate(['9IMI','XXXX','Y001'], 1):
            document_row(tree, ITEM + '/AdditionalReference', i, code)
        self.assertEqual(len(self.issues(tree, 'R750LT')), 1)

    def test_order_requires_valid_dated_list_and_structural_code(self):
        tree = document()
        document_row(tree, ITEM + '/AdditionalReference', 1, '9IMI')
        document_row(tree, ITEM + '/AdditionalReference', 2, 'Y001')
        for unavailable in ['5CMP', 'snapshot']:
            self.assertFalse(self.issues(tree, 'R750LT', unavailable_lists=[unavailable]))
        invalid = 'Declaration/' + ITEM + '/AdditionalReference[1]/type[1]'
        self.assertFalse(self.issues(tree, 'R750LT', existing_issues=[{'path':invalid}]))
        with patch('app.services.ex_document_validation.date') as clock:
            clock.today.return_value = date(2026, 5, 28)
            self.assertFalse(self.issues(tree, 'R750LT'))
            clock.today.return_value = date(2026, 5, 29)
            self.assertEqual(len(self.issues(tree, 'R750LT')), 1)

    def test_xy_require_shipment_nmrn_even_with_item_nmrn(self):
        for additional in ['X','Y']:
            tree = document(additional=additional)
            document_row(tree, ITEM + '/PreviousDocument', 1, 'NMRN')
            issues = self.issues(tree, 'R932LT')
            self.assertEqual(len(issues), 1)
            self.assertEqual(issues[0]['path'], 'Declaration/' + SHIP + '/PreviousDocument')
            self.assertEqual(issues[0]['source_pages'], [475])

    def test_one_nmrn_with_other_known_shipment_documents_is_valid_for_xy(self):
        for additional in ['X','Y']:
            tree = document(additional=additional)
            document_row(tree, SHIP + '/PreviousDocument', 1, 'N380')
            document_row(tree, SHIP + '/PreviousDocument', 2, 'NMRN')
            self.assertFalse(self.issues(tree, 'R932LT'))

    def test_only_other_known_documents_do_not_satisfy_xy(self):
        tree = document(additional='X')
        document_row(tree, SHIP + '/PreviousDocument', 1, 'N380')
        self.assertEqual(len(self.issues(tree, 'R932LT')), 1)

    def test_each_extra_nmrn_points_to_its_own_type_even_with_different_reference(self):
        tree = document(additional='X')
        for n in range(1,4):
            document_row(tree, SHIP + '/PreviousDocument', n, 'NMRN', reference='MRN-' + str(n))
        issues = self.issues(tree, 'R932LT')
        self.assertEqual([i['path'] for i in issues], [f'Declaration/{SHIP}/PreviousDocument[{n}]/type[1]' for n in [2,3]])
        self.assertTrue(all('1 eilutėje' in i['message'] for i in issues))

    def test_unknown_types_do_not_prove_missing_or_exactly_one_nmrn(self):
        for first in [None, 'NMRN']:
            tree = document(additional='Y')
            document_row(tree, SHIP + '/PreviousDocument', 1, 'XXXX')
            if first:
                document_row(tree, SHIP + '/PreviousDocument', 2, first)
            issues, conditions, _ = self.check(tree)
            self.assertFalse(issues)
            condition = next(c for c in conditions if c['rules']==['R932LT'])
            self.assertEqual(condition['status'], 'pending')

    def test_unknown_middle_document_cannot_hide_two_known_nmrns(self):
        tree = document(additional='X')
        for i, code in enumerate(['NMRN','XXXX','NMRN'], 1):
            document_row(tree, SHIP + '/PreviousDocument', i, code)
        issues = self.issues(tree, 'R932LT')
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0]['path'].endswith('PreviousDocument[3]/type[1]'))

    def test_xy_conditions_pending_when_dependency_cannot_be_established(self):
        tree = document(additional='X')
        for unavailable in ['17CMP', '444COM', 'snapshot']:
            result = self.check(tree, unavailable_lists=[unavailable])
            self.assertFalse(result[0])
            self.assertTrue(any(c['rules']==['R932LT'] and c['status']=='pending' for c in result[1]))
        invalid = 'Declaration/additionalDeclarationType[1]'
        self.assertFalse(self.issues(tree, 'R932LT', existing_issues=[{'path':invalid}]))
        for code in ['', 'Z', 'XY']:
            put_at(tree, 'additionalDeclarationType', code)
            self.assertFalse(self.issues(tree, 'R932LT'))

    def test_other_additional_types_do_not_guess_transitional_prohibition(self):
        for additional in ['A', 'B', 'D']:
            tree = document(additional=additional)
            document_row(tree, SHIP + '/PreviousDocument', 1, 'NMRN')
            result = self.check(tree)
            self.assertFalse(result[0])
            c = next(c for c in result[1] if c['rules']==['R932LT'])
            self.assertEqual(c['status'], 'pending')
            self.assertIn('pereinamojo laikotarpio', c['reason'])

    def test_emcs_item_number_required_in_same_document_and_item(self):
        for code, number in [('C651',ARC), ('C658','ABC123456')]:
            tree = document(procedures=('10','10'))
            document_row(tree, ITEM + '/PreviousDocument', 1, code, number, item='7')
            parent = SHIP + '/GoodsItem[2]/PreviousDocument'
            document_row(tree, parent, 1, 'N380', item='9')
            document_row(tree, parent, 2, code, number, item='')
            issues = self.issues(tree, 'R933LT')
            self.assertEqual(len(issues), 1)
            self.assertEqual(issues[0]['path'], 'Declaration/' + parent + '[2]/goodsItemIdentifier[1]')
            self.assertEqual(issues[0]['label'], 'Prekės numeris ankstesniame dokumente')
            self.assertIn('nėra dabartinės', issues[0]['message'])
            remove_at(tree, parent + '[2]/goodsItemIdentifier')
            self.assertEqual(len(self.issues(tree, 'R933LT')), 1)

    def test_empty_ubr_not_zero_and_valid_ubr_not_forced_to_current_item_number(self):
        tree = document()
        collection = ITEM + '/PreviousDocument'
        for number in ['', ' ', '\t']:
            document_row(tree, collection, 1, 'C651', ARC, item=number)
            self.assertEqual(len(self.issues(tree, 'R933LT')), 1)
            self.assertFalse(self.issues(tree, 'R1043LT'))
        document_row(tree, collection, 1, 'C651', ARC, item='999')
        self.assertFalse(self.check(tree)[0])

    def test_non_emcs_item_documents_do_not_get_emcs_constraints(self):
        tree = document()
        document_row(tree, ITEM + '/PreviousDocument', 1, 'N380', 'Any-document', item='')
        self.assertFalse(self.check(tree)[0])

    def test_shipment_does_not_invent_goods_item_identifier(self):
        tree = document(additional='X')
        document_row(tree, SHIP + '/PreviousDocument', 1, 'NMRN')
        document_row(tree, SHIP + '/PreviousDocument', 2, 'C651', ARC)
        self.assertEqual([i['rules'] for i in self.check(tree)[0]], [['R1126LT']])
        self.assertFalse(any('goodsItemIdentifier' in c['path'] for c in self.check(tree)[1]))

    def test_unknown_emcs_type_or_missing_list_does_not_assert_requirement(self):
        tree = document()
        collection = ITEM + '/PreviousDocument'
        for code in ['', 'C65', 'XXXX']:
            document_row(tree, collection, 1, code, 'invalid', item='')
            self.assertFalse(self.check(tree)[0])
        document_row(tree, collection, 1, 'C651', 'invalid', item='')
        for unavailable in ['444COM','snapshot']:
            result = self.check(tree, unavailable_lists=[unavailable])
            self.assertFalse(result[0])
            self.assertTrue(any(c['rules']==['R933LT','R1043LT'] and c['status']=='pending' for c in result[1]))
        invalid = 'Declaration/' + collection + '[1]/type[1]'
        self.assertFalse(self.check(tree, existing_issues=[{'path':invalid}])[0])

    def test_emcs_classifier_effective_date_respected(self):
        tree = document()
        document_row(tree, ITEM + '/PreviousDocument', 1, 'C651', ARC, item='')
        with patch('app.services.ex_document_validation.date') as clock:
            clock.today.return_value = date(2024,12,3)
            self.assertFalse(self.issues(tree, 'R933LT'))
            clock.today.return_value = date(2024,12,4)
            self.assertEqual(len(self.issues(tree, 'R933LT')), 1)

    def test_ubr_requires_one_to_three_digits_starting_nonzero(self):
        for code, ref in [('C651',ARC), ('C658','ABC123456')]:
            for number in ['0', '-1', '+1', '01', '1.0', '1000', '1e2', '１２', ' 1', '1 ']:
                tree = document()
                document_row(tree, ITEM + '/PreviousDocument', 1, code, ref, item=number)
                issues = self.issues(tree, 'R1043LT')
                self.assertEqual(len(issues), 1, (code,number))
                self.assertTrue(issues[0]['path'].endswith('/goodsItemIdentifier[1]'))
            for number in ['1', '9', '10', '99', '100', '999']:
                document_row(tree, ITEM + '/PreviousDocument', 1, code, ref, item=number)
                self.assertFalse(self.issues(tree, 'R1043LT'), number)

    def test_c651_arc_pattern_and_each_segment_boundary(self):
        valid = ['26LT' + '0'*16 + '1', ARC, '26DE' + 'Z'*16 + '9']
        invalid = [ARC[:-1], ARC+'1', ARC.lower(), 'A6'+ARC[2:], '260T'+ARC[4:],
                   ARC[:-1]+'A', '26LT'+'A'*15+'-'+'1', ' '+ARC, ARC+' ']
        for ref in valid + invalid:
            tree = document()
            document_row(tree, ITEM + '/PreviousDocument', 1, 'C651', ref, item='1')
            issues = self.issues(tree, 'R1043LT')
            self.assertEqual(len(issues), int(ref in invalid), ref)
            if issues:
                self.assertTrue(issues[0]['path'].endswith('/referenceNumber[1]'))
                self.assertEqual(issues[0]['source_pages'], [503,504])

    def test_c658_reference_uppercase_alphanumeric_nine_or_ten_characters(self):
        for ref, valid in [('ABC123456',True), ('0123456789',True), ('ABCDEFGHIJ',True),
                           ('ABC12345',False), ('ABC12345678',False), ('abc123456',False),
                           ('ABC-12345',False), ('ABC 12345',False), ('ABCŽ12345',False)]:
            tree = document()
            document_row(tree, ITEM + '/PreviousDocument', 1, 'C658', ref, item='5')
            self.assertEqual(len(self.issues(tree, 'R1043LT')), int(not valid), ref)

    def test_absent_reference_is_structural_issue_not_fabricated_format_claim(self):
        tree = document()
        document_row(tree, ITEM + '/PreviousDocument', 1, 'C651', '', item='1')
        self.assertFalse(self.issues(tree, 'R1043LT'))
        report = inspect(SPEC['id'], tree)
        self.assertTrue(any(i['path'].endswith('/PreviousDocument[1]/referenceNumber[1]') for i in report['issues']))

    def test_missing_snapshot_leaves_dependencies_pending(self):
        tree = document(additional='X')
        document_row(tree, ITEM + '/PreviousDocument', 1, 'C651', '', item='')
        with patch('app.services.ex_document_validation.dated_lists', return_value=({}, ['3CMP','4CMP','5CMP','17CMP','444COM'])):
            result = self.check(tree)
        self.assertFalse(result[0])
        self.assertEqual(len(result[2]['unavailable_lists']), 5)
        self.assertTrue(all(c['status']=='pending' for c in result[1]))

    def test_report_uses_same_draft_contract_and_explicitly_partial_coverage(self):
        tree = document(additional='X')
        document_row(tree, ITEM + '/PreviousDocument', 1, 'C651', 'bad-ARC', item='')
        report = inspect(SPEC['id'], tree)
        assert_ex_rule_coverage(self, report)
        self.assertTrue(set(PAGES) <= set(report['conditional_checks']['rules']))
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['conditional_checks']['complete'])
        self.assertEqual(report['conditional_checks']['pending_fields'], len({c['path'] for c in report['field_conditions'] if c['status']=='pending'}))
        for rule in ['R1040LT','R1041LT','R931LT']:
            self.assertIn(rule, report['conditional_checks']['rules'])
        for rule in ['R1040LT','R1041LT']:
            self.assertTrue(any(rule in c['rules'] and c['status']=='pending'
                                and '/PreviousDocument[1]/' in c['path']
                                for c in report['field_conditions']))
        self.assertTrue(any(i['rules']==['R1043LT'] for i in report['issues']))
        self.assertTrue(any(i['rules']==['R933LT'] for i in report['issues']))

    def test_other_profiles_do_not_inherit_ie515_document_rules(self):
        for identifier in ['im-ie415-3.10','tr-cc015c-4.00','ex-ie615-3.10']:
            spec = profile(identifier)
            result = validate_document_conditions(spec, blank(spec['tree']))
            self.assertEqual((result[0],result[1],result[2]['rules']), ([],[],[]))


if __name__ == '__main__': unittest.main()
