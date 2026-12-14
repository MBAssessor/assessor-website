from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from datetime import date
from pathlib import Path
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_duplicate_validation import validate_duplicate_conditions
from test_ex_conditional_validation import SPEC, document
from test_ex_goods_validation import put_at
from test_ex_fgas_validation import remove_at

SHIP = 'GoodsShipment[1]'
ITEM = SHIP + '/GoodsItem[1]'
COLLECTIONS = ['Authorisation'] + [SHIP + '/' + tag for tag in
    ['PreviousDocument', 'AdditionalInformation', 'SupportingDocument', 'AdditionalReference']] + \
    [SHIP + '/Consignment[1]/TransportDocument'] + [ITEM + '/' + tag for tag in
    ['PreviousDocument', 'AdditionalInformation', 'SupportingDocument', 'AdditionalReference', 'TransportDocument', 'Authorisation']]


def entry(tree, collection, index, **overrides):
    tag = collection.split('/')[-1]
    values = {'sequenceNumber': str(index), 'referenceNumber': 'DOC-123'}
    if tag == 'Authorisation':
        values['type'] = 'C626' if '/GoodsItem[' in collection else 'C019'
    elif tag == 'PreviousDocument':
        values['type'] = 'C605'
        if '/GoodsItem[' in collection:
            values.update(goodsItemIdentifier='1', typeOfPackages='1A', measurementUnitAndQualifier='CEN')
    elif tag == 'AdditionalInformation':
        values = {'sequenceNumber': str(index), 'code': '00100', 'text': 'Paaiškinimas'}
    elif tag == 'SupportingDocument':
        values.update(type='9AP0', documentLineItemNumber='1')
    elif tag == 'AdditionalReference':
        values['type'] = 'Y001'
    elif tag == 'TransportDocument':
        values['type'] = 'N271'
    else:
        raise ValueError(tag)
    values.update(overrides)
    for field, text in values.items():
        put_at(tree, collection + f'[{index}]/' + field, text)


class TestExDuplicateConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_duplicate_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(result[2]['rules'], ['R1233LT'])
        self.assertFalse(result[2]['complete'])
        return result

    def pair(self, collection, **second):
        tree = document()
        entry(tree, collection, 1)
        entry(tree, collection, 2, **second)
        return tree

    def test_all_six_group_types_at_every_available_level(self):
        for collection in COLLECTIONS:
            tree = self.pair(collection)
            issues = self.check(tree)[0]
            field = 'code' if collection.endswith('AdditionalInformation') else 'referenceNumber'
            self.assertEqual([i['path'] for i in issues], ['Declaration/' + collection + '[2]/' + field + '[1]'], collection)
            self.assertIn('1 eilute', issues[0]['message'])
            self.assertEqual(issues[0]['source_pages'], [517])
            self.assertEqual(issues[0]['kind'], 'conditional')
            if collection == SHIP + '/PreviousDocument':
                self.assertIn('sutampa dokumento rūšis ir numeris.', issues[0]['message'])

    def test_every_common_type_or_reference_key_difference_is_distinct(self):
        alternatives = {'Authorisation': 'C501', 'PreviousDocument': 'C552', 'SupportingDocument': '9CBC',
                        'AdditionalReference': '9IMI', 'TransportDocument': 'N235'}
        for collection in COLLECTIONS:
            if collection.endswith('AdditionalInformation'):
                continue
            tag = collection.split('/')[-1]
            alternate = 'C627' if tag == 'Authorisation' and '/GoodsItem[' in collection else alternatives[tag]
            for change in [{'type': alternate}, {'referenceNumber': 'OTHER'}]:
                self.assertFalse(self.check(self.pair(collection, **change))[0], (collection, change))

    def test_previous_document_uses_all_five_key_parts(self):
        collection = ITEM + '/PreviousDocument'
        for change in [{'goodsItemIdentifier': '2'}, {'typeOfPackages': '1B'}, {'measurementUnitAndQualifier': 'ASV'}]:
            self.assertFalse(self.check(self.pair(collection, **change))[0], change)
        # Quantity/package count are not part of R1233LT's identity.
        self.assertEqual(len(self.check(self.pair(collection, quantity='5', numberOfPackages='3'))[0]), 1)

    def test_supporting_document_line_matters_but_amount_and_issuer_do_not(self):
        for collection in [SHIP + '/SupportingDocument', ITEM + '/SupportingDocument']:
            self.assertFalse(self.check(self.pair(collection, documentLineItemNumber='2'))[0])
            self.assertEqual(len(self.check(self.pair(collection, issuingAuthorityName='Kita institucija'))[0]), 1)
        self.assertEqual(len(self.check(self.pair(ITEM + '/SupportingDocument', quantity='8', amount='100'))[0]), 1)

    def test_additional_information_compares_code_and_exact_text(self):
        collection = ITEM + '/AdditionalInformation'
        for change in [{'code': '00700'}, {'text': 'Kitas paaiškinimas'}, {'text': 'PAAIŠKINIMAS'}, {'text': 'Paaiškinimas  A'}]:
            self.assertFalse(self.check(self.pair(collection, **change))[0])
        tree = self.pair(collection)
        put_at(tree, collection + '[1]/text', 'A B')
        put_at(tree, collection + '[2]/text', 'A  B')
        self.assertFalse(self.check(tree)[0])

    def test_sequence_number_and_authorisation_holder_do_not_hide_duplicate(self):
        tree = self.pair('Authorisation', sequenceNumber='987', holderOfAuthorisation='LTOTHER')
        self.assertEqual(len(self.check(tree)[0]), 1)

    def test_integer_value_equality_without_rewriting_source(self):
        for collection, field in [(ITEM + '/PreviousDocument', 'goodsItemIdentifier'),
                                  (ITEM + '/SupportingDocument', 'documentLineItemNumber')]:
            for text in ['01', '+1', '00001']:
                self.assertEqual(len(self.check(self.pair(collection, **{field: text}))[0]), 1)

    def test_invalid_numeric_key_is_pending_not_a_false_duplicate(self):
        collection = ITEM + '/PreviousDocument'
        for number in ['bad', '1.0', '1.5', '0', '-1', '123456']:
            tree = self.pair(collection, goodsItemIdentifier=number)
            put_at(tree, collection + '[1]/goodsItemIdentifier', number)
            issues, conditions, _ = self.check(tree)
            self.assertFalse(issues, number)
            self.assertEqual(len([c for c in conditions if c['status'] == 'pending']), 2)

    def test_blank_required_fields_do_not_become_duplicate_empty_rows(self):
        for collection in ['Authorisation', ITEM + '/SupportingDocument', ITEM + '/TransportDocument']:
            tree = self.pair(collection, referenceNumber='')
            put_at(tree, collection + '[1]/referenceNumber', '')
            result = self.check(tree)
            self.assertFalse(result[0])
            self.assertEqual(result[2]['pending_fields'], 2)

    def test_empty_optional_key_parts_are_compared_as_absent(self):
        for tag, field in [('AdditionalReference', 'referenceNumber'), ('AdditionalInformation', 'text'),
                           ('SupportingDocument', 'documentLineItemNumber')]:
            collection = ITEM + '/' + tag
            tree = self.pair(collection, **{field: ''})
            put_at(tree, collection + '[1]/' + field, '')
            self.assertEqual(len(self.check(tree)[0]), 1, tag)
            remove_at(tree, collection + '[2]/' + field)
            self.assertEqual(len(self.check(tree)[0]), 1, tag)

    def test_missing_optional_key_is_distinct_from_zero(self):
        collection = ITEM + '/SupportingDocument'
        tree = self.pair(collection, documentLineItemNumber='0')
        put_at(tree, collection + '[1]/documentLineItemNumber', '')
        self.assertFalse(self.check(tree)[0])

    def test_same_document_in_different_goods_items_is_not_duplicate(self):
        tree = document(procedures=('10', '10'))
        for index in [1, 2]:
            entry(tree, SHIP + f'/GoodsItem[{index}]/SupportingDocument', 1)
            entry(tree, SHIP + f'/GoodsItem[{index}]/AdditionalReference', 1)
        self.assertFalse(self.check(tree)[0])
        entry(tree, SHIP + '/GoodsItem[2]/SupportingDocument', 2)
        self.assertEqual([i['path'] for i in self.check(tree)[0]],
                         ['Declaration/' + SHIP + '/GoodsItem[2]/SupportingDocument[2]/referenceNumber[1]'])

    def test_header_and_item_collections_are_independent(self):
        tree = document()
        for collection in [SHIP + '/SupportingDocument', ITEM + '/SupportingDocument',
                           SHIP + '/AdditionalInformation', ITEM + '/AdditionalInformation',
                           SHIP + '/Consignment[1]/TransportDocument', ITEM + '/TransportDocument']:
            entry(tree, collection, 1)
        self.assertFalse(self.check(tree)[0])

    def test_same_reference_across_different_group_types_is_not_duplicate(self):
        tree = document()
        for collection in COLLECTIONS:
            entry(tree, collection, 1)
        self.assertFalse(self.check(tree)[0])

    def test_each_later_duplicate_points_to_first_original_row(self):
        collection = ITEM + '/AdditionalReference'
        tree = self.pair(collection)
        entry(tree, collection, 3)
        result = self.check(tree)[0]
        self.assertEqual(len(result), 2)
        self.assertTrue(all('1 eilute' in issue['message'] for issue in result))
        self.assertTrue(result[1]['path'].endswith('AdditionalReference[3]/referenceNumber[1]'))

    def test_distinct_reference_case_is_not_silently_merged(self):
        self.assertFalse(self.check(self.pair(ITEM + '/TransportDocument', referenceNumber='doc-123'))[0])
        self.assertEqual(len(self.check(self.pair(ITEM + '/TransportDocument', referenceNumber='  DOC-123  '))[0]), 1)

    def test_invalid_key_error_or_unavailable_list_keeps_comparison_pending(self):
        collection = ITEM + '/SupportingDocument'
        tree = self.pair(collection)
        path = 'Declaration/' + collection + '[2]/referenceNumber[1]'
        result = self.check(tree, existing_issues=[{'path': path}])
        self.assertFalse(result[0])
        self.assertTrue(any(c['path'] == path and c['status'] == 'pending' for c in result[1]))
        self.assertFalse(self.check(tree, unavailable_lists=['3CMP'])[0])
        self.assertFalse(self.check(tree, unavailable_lists=['snapshot'])[0])
        nonkey = 'Declaration/' + collection + '[2]/quantity[1]'
        self.assertEqual(len(self.check(tree, existing_issues=[{'path': nonkey}])[0]), 1)

    def test_unknown_or_inactive_codes_are_not_compared_as_known_identity(self):
        tree = self.pair(ITEM + '/AdditionalReference', type='XXXX')
        put_at(tree, ITEM + '/AdditionalReference[1]/type', 'XXXX')
        self.assertFalse(self.check(tree)[0])
        for index in [1, 2]:
            entry(tree, ITEM + '/AdditionalReference', index, type='Y123')
        with patch('app.services.ex_duplicate_validation.date') as clock:
            clock.today.return_value = date(2026, 5, 28)
            result = self.check(tree)
        self.assertFalse(result[0])
        self.assertEqual(result[2]['pending_fields'], 2)

    def test_missing_snapshot_reports_unavailable_lists_without_duplicate_claim(self):
        tree = self.pair(ITEM + '/SupportingDocument')
        with patch('app.services.ex_goods_validation.SNAPSHOT', Path('/missing.sqlite')):
            result = self.check(tree)
        self.assertFalse(result[0])
        self.assertIn('3CMP', result[2]['unavailable_lists'])

    def test_one_pending_row_does_not_hide_other_confirmed_duplicates(self):
        tree = self.pair(ITEM + '/TransportDocument')
        entry(tree, ITEM + '/TransportDocument', 3, type='XXXX')
        result = self.check(tree)
        self.assertEqual(len(result[0]), 1)
        self.assertEqual(result[2]['pending_fields'], 1)

    def test_public_report_reports_duplicate_without_altering_draft_contract(self):
        tree = self.pair(ITEM + '/SupportingDocument')
        report = inspect(SPEC['id'], tree)
        assert_ex_rule_coverage(self, report)
        self.assertEqual(report['conditional_checks']['rules'].count('R1233LT'), 1)
        duplicates = [i for i in report['issues'] if i.get('kind') == 'conditional' and 'R1233LT' in i['rules']]
        self.assertEqual(len(duplicates), 1)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['conditional_checks']['complete'])
        self.assertEqual(report['conditional_checks']['pending_fields'], len({c['path'] for c in report['field_conditions'] if c['status'] == 'pending'}))

    def test_other_profiles_are_not_given_ex_duplicate_rules(self):
        for identifier in ['im-ie415-3.10', 'tr-cc015c-4.00', 'ex-ie615-3.10']:
            spec = profile(identifier)
            result = validate_duplicate_conditions(spec, blank(spec['tree']))
            self.assertEqual((result[0], result[1], result[2]['rules']), ([], [], []))


if __name__ == '__main__':
    unittest.main()
