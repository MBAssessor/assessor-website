from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from datetime import date
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_excise_validation import validate_excise_conditions, PAGES
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC, document
from test_ex_document_placement import previous
from test_ex_document_validation import document_row, SHIP
from test_ex_goods_validation import put_at
from test_ex_fgas_validation import remove_at


def national(tree, item, code, index=1, sequence=None):
    path = SHIP + f'/GoodsItem[{item}]/CommodityCode[1]/NationalAdditionalCode[{index}]'
    put_at(tree, path+'/sequenceNumber', str(index) if sequence is None else sequence)
    put_at(tree, path+'/nationalAdditionalCode', code)


class TestExExciseConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        result = validate_excise_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(result[2]['rules'], list(PAGES))
        self.assertFalse(result[2]['complete'])
        return result

    def issues(self, tree, rule=None, **kwargs):
        return [i for i in self.check(tree, **kwargs)[0] if rule is None or i['rules']==[rule]]

    def test_ordinary_goods_need_neither_excise_code_nor_excise_document(self):
        tree = document()
        national(tree, 1, 'Z501')
        previous(tree, 1, 1, 'N380')
        self.assertEqual(self.check(tree)[:2], ([],[]))

    def test_either_document_type_requires_code_on_same_item(self):
        for code in ['C651','C658']:
            tree = document()
            previous(tree, 1, 1, code)
            issues = self.issues(tree)
            self.assertEqual(len(issues), 1)
            self.assertEqual(issues[0]['rules'], ['R1127LT'])
            self.assertEqual(issues[0]['path'], 'Declaration/'+SHIP+'/GoodsItem[1]/CommodityCode[1]/NationalAdditionalCode')
            self.assertEqual(issues[0]['source_pages'], [504,505])

    def test_active_code_with_either_document_type_satisfies_relationship(self):
        for doc in ['C651','C658']:
            tree = document()
            national(tree, 1, 'X101')
            previous(tree, 1, 1, doc)
            self.assertFalse(self.issues(tree))

    def test_excise_code_requires_previous_document_group(self):
        tree = document()
        national(tree, 1, 'X101')
        issues = self.issues(tree)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]['rules'], ['R1128LT'])
        self.assertEqual(issues[0]['path'], 'Declaration/'+SHIP+'/GoodsItem[1]/PreviousDocument')
        self.assertEqual(issues[0]['source_pages'], [505])

    def test_other_document_type_cannot_satisfy_excise_code(self):
        tree = document()
        national(tree, 1, 'X101')
        previous(tree, 1, 1, 'N380')
        self.assertEqual(len(self.issues(tree,'R1128LT')), 1)

    def test_shipment_document_does_not_cover_item(self):
        tree = document()
        national(tree, 1, 'X101')
        previous(tree, None, 1, 'C651')
        self.assertEqual(len(self.issues(tree,'R1128LT')), 1)

    def test_document_and_code_on_neighbouring_items_do_not_match(self):
        tree = document(procedures=('10','10'))
        previous(tree, 1, 1, 'C651')
        national(tree, 2, 'X101')
        issues = self.issues(tree)
        self.assertEqual({i['rules'][0] for i in issues}, set(PAGES))
        self.assertTrue(any('/GoodsItem[1]/CommodityCode' in i['path'] for i in issues))
        self.assertTrue(any('/GoodsItem[2]/PreviousDocument' in i['path'] for i in issues))

    def test_each_item_may_have_its_own_matching_code_and_document(self):
        tree = document(procedures=('10','10'))
        for i in [1,2]:
            previous(tree, i, 1, 'C651')
            national(tree, i, 'X101')
        self.assertFalse(self.issues(tree))

    def test_only_one_qualifying_code_allowed_even_when_codes_differ(self):
        tree = document()
        previous(tree, 1, 1, 'C651')
        national(tree, 1, 'X101')
        national(tree, 1, 'X105', 2)
        issue, = self.issues(tree)
        self.assertTrue(issue['path'].endswith('NationalAdditionalCode[2]/nationalAdditionalCode[1]'))
        self.assertIn('1 eilutėje', issue['message'])

    def test_duplicate_code_rows_still_exceed_one_code_limit(self):
        tree = document()
        previous(tree, 1, 1, 'C658')
        for i in [1,2,3]: national(tree, 1, 'X101', i)
        self.assertEqual(len(self.issues(tree)), 2)

    def test_non_excise_codes_do_not_count_and_real_row_index_is_used(self):
        tree = document()
        previous(tree, 1, 1, 'C651')
        for i,code in enumerate(['Z501','X101','X105'],1):
            national(tree, 1, code, i, sequence=str(20-i))
        issue, = self.issues(tree)
        self.assertTrue(issue['path'].endswith('NationalAdditionalCode[3]/nationalAdditionalCode[1]'))
        self.assertIn('2 eilutėje', issue['message'])

    def test_excluded_code_does_not_itself_require_excise_document(self):
        tree = document()
        national(tree, 1, 'X999')
        self.assertFalse(self.issues(tree))

    def test_excluded_code_is_prohibited_even_when_eligible_code_exists(self):
        tree = document()
        previous(tree, 1, 1, 'C651')
        national(tree, 1, 'X101')
        national(tree, 1, 'X999', 2)
        issue, = self.issues(tree)
        self.assertTrue(issue['path'].endswith('NationalAdditionalCode[2]/nationalAdditionalCode[1]'))
        self.assertIn('X999', issue['message'])

    def test_excluded_code_alone_is_prohibited_and_does_not_satisfy_required_code(self):
        tree = document()
        previous(tree, 1, 1, 'C658')
        national(tree, 1, 'X999')
        issues = self.issues(tree)
        self.assertEqual(len(issues), 2)
        self.assertTrue(any(i['path'].endswith('/NationalAdditionalCode') for i in issues))

    def test_y_branch_and_y999_exception_using_explicit_synthetic_classifier(self):
        # The pinned 1CMP has no Y codes. Exercise the defined branch without
        # inserting invented choices into the actual classifier or UI.
        codes, missing = dated_lists({'1CMP','444COM'}, '2026-09-26')
        codes['1CMP'] |= {'Y101','Y999'}
        with patch('app.services.ex_excise_validation.dated_lists', return_value=(codes,missing)):
            tree = document()
            national(tree, 1, 'Y101')
            self.assertEqual(len(self.issues(tree,'R1128LT')), 1)
            previous(tree, 1, 1, 'C658')
            self.assertFalse(self.issues(tree))
            national(tree, 1, 'Y999')
            self.assertEqual(len(self.issues(tree,'R1127LT')), 2)
            remove_at(tree, SHIP+'/GoodsItem[1]/PreviousDocument')
            self.assertFalse(self.issues(tree))

    def test_unknown_code_does_not_trigger_document_requirement(self):
        for code in ['','X???','x101','X10000','Y101']:
            tree = document()
            national(tree, 1, code)
            issues, conditions, _ = self.check(tree)
            self.assertFalse(issues,code)
            self.assertTrue(any(c['status']=='pending' for c in conditions),code)

    def test_unknown_code_does_not_prove_required_code_missing_or_satisfied(self):
        tree = document()
        previous(tree, 1, 1, 'C651')
        national(tree, 1, 'X???')
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        group = next(c for c in conditions if c['path'].endswith('/NationalAdditionalCode'))
        self.assertEqual(group['status'],'pending')

    def test_unknown_extra_code_keeps_count_pending(self):
        tree = document()
        previous(tree, 1, 1, 'C651')
        national(tree, 1, 'X101')
        national(tree, 1, '',2)
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        self.assertEqual(next(c['status'] for c in conditions if c['path'].endswith('/NationalAdditionalCode')),'pending')

    def test_known_excess_and_exclusion_survive_an_unknown_row(self):
        tree = document()
        previous(tree, 1, 1, 'C651')
        for i,code in enumerate(['X101','','X105','X999'],1): national(tree,1,code,i)
        self.assertEqual(len(self.issues(tree)),2)

    def test_unknown_document_kind_does_not_prove_required_document_missing(self):
        tree = document()
        national(tree,1,'X101')
        previous(tree,1,1,'XXXX')
        issues, conditions, _ = self.check(tree)
        self.assertFalse(issues)
        self.assertEqual(next(c['status'] for c in conditions if c['path'].endswith('/PreviousDocument')),'pending')

    def test_known_excise_document_survives_another_unknown_document(self):
        tree = document()
        previous(tree,1,1,'C651')
        previous(tree,1,2,'XXXX')
        self.assertEqual(len(self.issues(tree,'R1127LT')),1)
        national(tree,1,'X101')
        self.assertFalse(self.issues(tree))

    def test_structurally_invalid_inputs_are_not_used_as_known_dependencies(self):
        tree = document()
        previous(tree,1,1,'C651')
        national(tree,1,'X101')
        paths = ['PreviousDocument[1]/type[1]', 'CommodityCode[1]/NationalAdditionalCode[1]/nationalAdditionalCode[1]']
        for path in paths:
            bad={'path':'Declaration/'+SHIP+'/GoodsItem[1]/'+path}
            result=self.check(tree,existing_issues=[bad])
            self.assertFalse(result[0])
            self.assertTrue(any(c['status']=='pending' for c in result[1]))

    def test_missing_classifier_or_snapshot_never_fabricates_missing_match(self):
        tree = document()
        previous(tree,1,1,'C651')
        national(tree,1,'X101')
        for missing in ['1CMP','444COM','snapshot']:
            result=self.check(tree,unavailable_lists=[missing])
            self.assertFalse(result[0])
            self.assertTrue(any(c['status']=='pending' for c in result[1]))
        with patch('app.services.ex_excise_validation.dated_lists',return_value=({},['1CMP','444COM'])):
            result=self.check(tree)
            self.assertFalse(result[0])
            self.assertEqual(result[2]['unavailable_lists'],['1CMP','444COM'])

    def test_expired_national_code_does_not_establish_excise_relationship(self):
        tree = document()
        national(tree,1,'X105')
        with patch('app.services.ex_excise_validation.date') as clock:
            clock.today.return_value=date(2026,12,31)
            self.assertEqual(len(self.issues(tree,'R1128LT')),1)
            clock.today.return_value=date(2027,1,1)
            self.assertFalse(self.issues(tree))

    def test_document_code_effective_date_controls_dependency(self):
        tree = document()
        previous(tree,1,1,'C651')
        with patch('app.services.ex_excise_validation.date') as clock:
            clock.today.return_value=date(2024,12,3)
            self.assertFalse(self.issues(tree))
            clock.today.return_value=date(2024,12,4)
            self.assertEqual(len(self.issues(tree,'R1127LT')),1)

    def test_document_reference_format_does_not_disable_known_type_dependency(self):
        tree=document()
        previous(tree,1,1,'C651',reference='unfinished')
        invalid={'path':'Declaration/'+SHIP+'/GoodsItem[1]/PreviousDocument[1]/referenceNumber[1]'}
        self.assertEqual(len(self.issues(tree,'R1127LT',existing_issues=[invalid])),1)

    def test_missing_commodity_group_does_not_crash_and_points_to_parent(self):
        tree=document()
        previous(tree,1,1,'C651')
        remove_at(tree,SHIP+'/GoodsItem[1]/CommodityCode')
        issue,=self.issues(tree)
        self.assertTrue(issue['path'].endswith('/CommodityCode'))

    def test_procedure_or_additional_type_does_not_invent_exemption(self):
        for procedure, additional in [('10','A'),('31','B'),('21','X'),('','')]:
            tree=document(procedures=(procedure,),additional=additional)
            previous(tree,1,1,'C651')
            self.assertEqual(len(self.issues(tree,'R1127LT')),1)

    def test_other_profiles_do_not_inherit_ie515_excise_rules(self):
        for identifier in ['im-ie415-3.10','tr-cc015c-4.00','ex-ie615-3.10']:
            spec=profile(identifier)
            result=validate_excise_conditions(spec,blank(spec['tree']))
            self.assertEqual((result[0],result[1],result[2]['rules']),([],[],[]))

    def test_public_report_uses_lithuanian_labels_and_partial_contract(self):
        tree=document()
        previous(tree,1,1,'C651')
        national(tree,1,'X999')
        report=inspect(SPEC['id'],tree)
        new=[i for i in report['issues'] if i.get('kind')=='conditional' and set(i['rules']) & set(PAGES)]
        self.assertEqual(len(new),2)
        self.assertTrue(all(i['label']=='Nacionalinis papildomas kodas' for i in new))
        assert_ex_rule_coverage(self, report)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['conditional_checks']['complete'])
        for rule in ['R1040LT','R1041LT','R912LT','R913LT']:
            self.assertNotIn(rule, report['conditional_checks']['rules'])


if __name__=='__main__': unittest.main()
