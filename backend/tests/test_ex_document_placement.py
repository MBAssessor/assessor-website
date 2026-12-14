from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
import re
from datetime import date
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_document_validation import validate_document_conditions
from test_ex_conditional_validation import SPEC, document
from test_ex_document_validation import document_row, SHIP, ITEM, ARC
from test_ex_goods_validation import put_at
from test_ex_fgas_validation import remove_at

PLACEMENT_RULES = {'R1037LT', 'R1042LT', 'R1126LT'}
COMMON = SHIP + '/Consignment[1]/TransportDocument'


def remove_row(tree, path):
    node = tree
    parts = path.split('/')
    for part in parts[:-1]:
        tag, index = re.fullmatch(r'(\w+)(?:\[(\d+)\])?', part).groups()
        node = [child for child in node['children'] if child['tag'] == tag][int(index or 1)-1]
    tag, index = re.fullmatch(r'(\w+)\[(\d+)\]', parts[-1]).groups()
    position = [i for i, child in enumerate(node['children']) if child['tag'] == tag][int(index)-1]
    del node['children'][position]


def previous(tree, item, index, code, reference=None):
    parent = SHIP if item is None else SHIP + f'/GoodsItem[{item}]'
    document_row(tree, parent + '/PreviousDocument', index, code,
                 reference if reference is not None else (ARC if code == 'C651' else 'ABC123456'),
                 item=None if item is None else '1')


def transport(tree, item, index=1, code='N235', reference='TRANSPORT-1', sequence=None):
    collection = COMMON if item is None else SHIP + f'/GoodsItem[{item}]/TransportDocument'
    document_row(tree, collection, index, code, reference, sequence=sequence)


class TestExDocumentPlacement(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        issues, conditions, coverage = validate_document_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(coverage['complete'])
        return ([i for i in issues if set(i['rules']) & PLACEMENT_RULES],
                [c for c in conditions if set(c['rules']) & PLACEMENT_RULES], coverage)

    def issues(self, tree, rule, **kwargs):
        return [i for i in self.check(tree, **kwargs)[0] if rule in i['rules']]

    def test_no_excise_document_is_not_a_missing_document_error(self):
        tree = document()
        previous(tree, 1, 1, 'N380', 'INVOICE')
        self.assertFalse(self.check(tree)[0])

    def test_one_of_either_emcs_type_is_allowed_per_item(self):
        for code in ['C651','C658']:
            tree = document(procedures=('10','10'))
            previous(tree, 1, 1, code)
            previous(tree, 2, 1, code, reference='OTHER')
            self.assertFalse(self.check(tree)[0])

    def test_all_emcs_type_pairs_share_one_limit_even_with_distinct_references(self):
        for first in ['C651','C658']:
            for second in ['C651','C658']:
                tree = document()
                previous(tree, 1, 1, first)
                previous(tree, 1, 2, second, reference='DIFFERENT')
                issues = self.issues(tree, 'R1042LT')
                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0]['path'], f'Declaration/{ITEM}/PreviousDocument[2]/type[1]')
                self.assertIn('1 eilutėje', issues[0]['message'])
                self.assertEqual(issues[0]['source_pages'], [503])

    def test_limit_uses_original_row_indexes_not_sequence_or_reference_format(self):
        tree = document()
        previous(tree, 1, 1, 'N380')
        previous(tree, 1, 2, 'C658', reference='')
        previous(tree, 1, 3, 'C651', reference='unfinished')
        previous(tree, 1, 4, 'C658', reference='different')
        put_at(tree, ITEM + '/PreviousDocument[2]/sequenceNumber', '99')
        issues = self.issues(tree, 'R1042LT')
        self.assertEqual(len(issues), 2)
        self.assertTrue(all('2 eilutėje' in i['message'] for i in issues))

    def test_unknown_middle_type_does_not_hide_two_confirmed_emcs_documents(self):
        tree = document()
        for index, code in enumerate(['C651','XXXX','C658'],1):
            previous(tree, 1, index, code)
        result = self.check(tree)
        self.assertEqual(len(result[0]), 1)
        self.assertTrue(result[0][0]['path'].endswith('PreviousDocument[3]/type[1]'))
        self.assertTrue(any(c['status']=='pending' and c['rules']==['R1042LT'] for c in result[1]))

    def test_unknown_or_structurally_invalid_types_do_not_count_as_emcs(self):
        tree = document()
        previous(tree, 1, 1, 'C651')
        for code in ['', 'XXXX', 'C65']:
            previous(tree, 1, 2, code)
            self.assertFalse(self.issues(tree, 'R1042LT'))
        previous(tree, 1, 2, 'C658')
        invalid = {'path':f'Declaration/{ITEM}/PreviousDocument[2]/type[1]'}
        self.assertFalse(self.issues(tree, 'R1042LT', existing_issues=[invalid]))

    def test_shipment_and_item_counts_are_not_combined(self):
        tree = document()
        previous(tree, None, 1, 'C651')
        previous(tree, 1, 1, 'C658')
        self.assertFalse(self.issues(tree, 'R1042LT'))
        self.assertEqual(len(self.issues(tree, 'R1126LT')), 1)

    def test_shipment_prohibition_points_to_each_emcs_type_and_preserves_data(self):
        tree = document()
        for index, code in enumerate(['NMRN','C651','C658'],1):
            previous(tree, None, index, code)
        issues = self.issues(tree, 'R1126LT')
        self.assertEqual([i['path'] for i in issues], [f'Declaration/{SHIP}/PreviousDocument[{i}]/type[1]' for i in [2,3]])
        self.assertTrue(all(i['source_pages']==[504] for i in issues))
        self.assertTrue(all('atitinkamos prekės' in i['message'] for i in issues))

    def test_other_or_unknown_shipment_document_not_falsely_prohibited(self):
        tree = document()
        for code in ['NMRN','N380','XXXX','']:
            previous(tree, None, 1, code)
            self.assertFalse(self.issues(tree, 'R1126LT'))
        self.assertTrue(any(c['status']=='pending' for c in self.check(tree)[1]))

    def test_emcs_limits_use_dated_classifier_and_do_not_depend_on_procedure(self):
        for procedure in ['10','21','31','']:
            tree = document(procedures=(procedure,))
            previous(tree, 1, 1, 'C651')
            previous(tree, 1, 2, 'C658')
            previous(tree, None, 1, 'C651')
            self.assertEqual(len(self.check(tree)[0]), 2)
        with patch('app.services.ex_document_validation.date') as clock:
            clock.today.return_value = date(2024,12,3)
            self.assertFalse(self.check(tree)[0])
            clock.today.return_value = date(2024,12,4)
            self.assertEqual(len(self.check(tree)[0]), 2)

    def test_missing_previous_document_list_leaves_rules_pending(self):
        tree = document()
        previous(tree, None, 1, 'C651')
        previous(tree, 1, 1, 'C651')
        previous(tree, 1, 2, 'C658')
        for missing in ['444COM','snapshot']:
            issues, conditions, _ = self.check(tree, unavailable_lists=[missing])
            self.assertFalse(issues)
            self.assertTrue(all(c['status']=='pending' for c in conditions))

    def test_shared_header_document_is_not_repeated_at_item_level(self):
        tree = document(procedures=('10','10'))
        transport(tree, None, index=1, code='N271', reference='OTHER')
        transport(tree, None, index=2)
        transport(tree, 2, index=1)
        issues = self.issues(tree, 'R1037LT')
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]['path'], f'Declaration/{SHIP}/GoodsItem[2]/TransportDocument[1]/referenceNumber[1]')
        self.assertIn('2 eilutėje', issues[0]['message'])
        self.assertEqual(issues[0]['source_pages'], [502])

    def test_all_goods_share_document_so_it_belongs_at_consignment(self):
        tree = document(procedures=('10','10'))
        transport(tree, 1, sequence='9')
        transport(tree, 2, sequence='1')
        issues = self.issues(tree, 'R1037LT')
        self.assertEqual(len(issues), 2)
        self.assertTrue(all('visų 2' in i['message'] for i in issues))

    def test_single_goods_item_is_also_all_goods_items(self):
        tree = document()
        transport(tree, 1)
        issues = self.issues(tree, 'R1037LT')
        self.assertEqual(len(issues), 1)
        self.assertIn('visų 1', issues[0]['message'])

    def test_document_present_on_some_but_not_all_items_is_allowed(self):
        tree = document(procedures=('10','10','10'))
        transport(tree, 1)
        transport(tree, 2)
        self.assertFalse(self.issues(tree, 'R1037LT'))
        transport(tree, 3, reference='OTHER')
        self.assertFalse(self.issues(tree, 'R1037LT'))

    def test_duplicate_rows_in_one_item_do_not_simulate_all_item_coverage(self):
        tree = document(procedures=('10','10'))
        transport(tree, 1, index=1)
        transport(tree, 1, index=2)
        self.assertFalse(self.issues(tree, 'R1037LT'))
        report = inspect(SPEC['id'], tree)
        self.assertEqual(len([i for i in report['issues'] if i['rules']==['R1233LT'] and i.get('kind')=='conditional']), 1)

    def test_existing_header_and_all_items_report_one_placement_error_per_item_row(self):
        tree = document(procedures=('10','10'))
        transport(tree, None)
        transport(tree, 1)
        transport(tree, 2)
        issues = self.issues(tree, 'R1037LT')
        self.assertEqual(len(issues), 2)
        self.assertTrue(all('jau yra' in i['message'] for i in issues))

    def test_only_consignment_document_satisfies_shared_document_placement(self):
        tree = document(procedures=('10','10'))
        transport(tree, None)
        self.assertFalse(self.check(tree)[0])

    def test_type_and_reference_together_identify_document_and_case_is_preserved(self):
        for code, reference in [('N271','TRANSPORT-1'), ('N235','TRANSPORT-2'), ('N235','transport-1')]:
            tree = document(procedures=('10','10'))
            transport(tree, None)
            transport(tree, 1, code=code, reference=reference)
            self.assertFalse(self.issues(tree, 'R1037LT'))

    def test_invalid_key_is_pending_not_a_confirmed_shared_document(self):
        tree = document(procedures=('10','10'))
        transport(tree, None)
        for code, ref in [('', 'TRANSPORT-1'), ('XXXX','TRANSPORT-1'), ('N235','')]:
            transport(tree, 1, code=code, reference=ref)
            issues, conditions, _ = self.check(tree)
            self.assertFalse(issues)
            self.assertTrue(any(c['status']=='pending' and c['rules']==['R1037LT'] for c in conditions))
        transport(tree, 1)
        invalid = {'path':f'Declaration/{ITEM}/TransportDocument[1]/referenceNumber[1]'}
        self.assertFalse(self.issues(tree, 'R1037LT', existing_issues=[invalid]))

    def test_unknown_item_cannot_prove_document_is_shared_by_all(self):
        tree = document(procedures=('10','10'))
        transport(tree, 1)
        transport(tree, 2, code='XXXX')
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        first = next(c for c in conditions if '/GoodsItem[1]/' in c['path'])
        self.assertEqual(first['status'], 'pending')

    def test_unknown_header_keeps_unmatched_item_comparison_pending(self):
        tree = document(procedures=('10','10'))
        transport(tree, None, code='XXXX')
        transport(tree, 1)
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        self.assertTrue(all(c['status']=='pending' for c in conditions))

    def test_known_overlap_is_reported_despite_other_unknown_documents(self):
        tree = document(procedures=('10','10'))
        transport(tree, None)
        transport(tree, None, index=2, code='XXXX')
        transport(tree, 1)
        transport(tree, 2, code='XXXX')
        self.assertEqual(len(self.issues(tree, 'R1037LT')), 1)

    def test_known_shared_document_is_reported_despite_unknown_header(self):
        tree = document(procedures=('10','10'))
        transport(tree, None, code='XXXX')
        transport(tree, 1)
        transport(tree, 2)
        self.assertEqual(len(self.issues(tree, 'R1037LT')), 2)

    def test_missing_and_inactive_transport_list_does_not_infer_matches(self):
        tree = document(procedures=('10','10'))
        transport(tree, None)
        transport(tree, 1)
        for missing in ['4CMP','snapshot']:
            self.assertFalse(self.issues(tree, 'R1037LT', unavailable_lists=[missing]))
        with patch('app.services.ex_document_validation.date') as clock:
            clock.today.return_value = date(2024,10,3)
            self.assertFalse(self.issues(tree, 'R1037LT'))
            clock.today.return_value = date(2024,10,4)
            self.assertEqual(len(self.issues(tree, 'R1037LT')), 1)

    def test_other_document_collections_do_not_match_transport_identity(self):
        tree = document(procedures=('10','10'))
        document_row(tree, SHIP + '/PreviousDocument', 1, 'N235', 'TRANSPORT-1')
        transport(tree, 1)
        self.assertFalse(self.issues(tree, 'R1037LT'))

    def test_no_items_does_not_make_empty_intersection_a_document_error(self):
        tree = document()
        transport(tree, None)
        remove_at(tree, SHIP + '/GoodsItem')
        self.assertNotIn('GoodsItem', str(tree))
        self.assertFalse(self.issues(tree, 'R1037LT'))

    def test_public_report_preserves_partial_contract_and_combines_all_stages(self):
        tree = document(procedures=('10','10'))
        previous(tree, None, 1, 'C651')
        previous(tree, 2, 1, 'C651')
        previous(tree, 2, 2, 'C658')
        transport(tree, None)
        transport(tree, 2)
        report = inspect(SPEC['id'], tree)
        actual = {r for i in report['issues'] if i.get('kind')=='conditional' for r in i['rules']}
        self.assertTrue(PLACEMENT_RULES <= actual)
        assert_ex_rule_coverage(self, report)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['conditional_checks']['complete'])
        self.assertNotIn('R1040LT', report['conditional_checks']['rules'])
        self.assertNotIn('R1041LT', report['conditional_checks']['rules'])

    def test_other_profiles_do_not_inherit_export_placement_conditions(self):
        for identifier in ['im-ie415-3.10','tr-cc015c-4.00','ex-ie615-3.10']:
            spec = profile(identifier)
            result = validate_document_conditions(spec, blank(spec['tree']))
            self.assertEqual((result[0],result[1],result[2]['rules']), ([],[],[]))


if __name__ == '__main__': unittest.main()
