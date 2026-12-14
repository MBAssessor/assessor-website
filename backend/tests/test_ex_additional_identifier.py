"""R655 unambiguous cases only; OR/negation and empty dependency branches pending."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,CON,document
from test_ex_location_conditions import cons
from test_ex_location_identification import node,supplied,location,fixture

PATH=CON+'/LocationOfGoods[1]';TARGET=PATH+'/additionalIdentifier[1]'
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R655LT']],[c for c in r['field_conditions'] if c['rules']==['R655LT']]
def target(t,raw='SYNADD'):
    n=next(n for n in cons(t)['children'] if n['tag']=='LocationOfGoods');n['children'].append(node('additionalIdentifier',text=raw));return n

class TestAdditionalIdentifier(unittest.TestCase):
    def public(self,t):
        b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
    def direct(self,t,**kw):
        b=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kw);self.assertEqual(t,b);self.assertFalse(cov['complete']);return [i for i in ii if i['rules']==['R655LT']],[c for c in cc if c['rules']==['R655LT']]
    def test_both_actual_sources_absent_forbidden_at_exact_bound_path(self):
        t=fixture();target(t);ii,cc=only(self.public(t));self.assertEqual([i['path'] for i in ii],[TARGET]);self.assertEqual([c['path'] for c in cc],[TARGET]);self.assertEqual(cc[0]['status'],'prohibited');self.assertEqual(cc[0]['source_pages'],[435])
    def test_forbidden_target_missing_blank_whitespace_and_filled_invalid_separate(self):
        self.assertEqual(only(self.public(fixture()))[0],[])
        for raw in ['', ' \t\r\n','X'*80,' SYNADD ']:
            t=fixture();target(t,raw);r=self.public(t);ii,cc=only(r);self.assertEqual(len(ii),int(bool(raw.strip())));self.assertEqual(cc[0]['status'],'prohibited')
            if len(raw)>8:self.assertTrue(any(i['path']==TARGET and i.get('kind')!='conditional' for i in r['issues']))
    def test_each_one_source_branch_pending_no_or_policy_selected(self):
        for tag in ['EconomicOperator','authorisationNumber']:
            t=fixture('Q',[supplied(tag)]);target(t);ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending');self.assertIn('OR/neigimo',cc[0]['reason'])
    def test_both_filled_only_r655_optional_r654_conflict_and_registry_not_passed(self):
        t=fixture('X',[supplied('authorisationNumber'),supplied('EconomicOperator')]);target(t);r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'optional');self.assertTrue(any(i['rules']==['R654LT'] and i['path']==PATH+'/authorisationNumber[1]' for i in r['issues']))
    def test_empty_or_missing_blank_operator_id_never_assumed_absent_or_registered(self):
        for entries in [[],[node('identificationNumber',text='')],[node('identificationNumber',text=' \t')]]:
            for auth in [[],[supplied('authorisationNumber')]]:
                t=fixture('Q',auth+[node('EconomicOperator',entries)]);target(t);r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending');self.assertTrue(any('/EconomicOperator[1]/identificationNumber' in i['path'] for i in r['issues']))
    def test_existing_blank_authorisation_unknown_even_when_other_source_absent_or_filled(self):
        for raw in ['', ' \t\r\n']:
            for operator in [[],[supplied('EconomicOperator')]]:
                t=fixture('Q',[node('authorisationNumber',text=raw)]+operator);target(t);ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_nonblank_invalid_dependency_content_still_provided_not_format_or_eori_pass(self):
        op=supplied('EconomicOperator');op['children'][0]['text']='X'*80
        t=fixture('Q',[node('authorisationNumber',text='X'*80),op]);target(t);r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'optional');self.assertTrue(any('/EconomicOperator[1]/identificationNumber' in i['path'] for i in r['issues']));self.assertTrue(any(i['path']==PATH+'/authorisationNumber[1]' for i in r['issues']))
    def test_duplicate_dependency_or_location_pending_direct_public_structural422(self):
        for tag in ['EconomicOperator','authorisationNumber','identificationNumber','LocationOfGoods']:
            t=fixture('Q',[supplied('authorisationNumber'),supplied('EconomicOperator')]);loc=target(t)
            if tag=='LocationOfGoods':cons(t)['children'].append(copy.deepcopy(loc))
            elif tag=='identificationNumber':
                op=next(n for n in loc['children'] if n['tag']=='EconomicOperator');op['children'].append(copy.deepcopy(op['children'][0]))
            else:loc['children'].append(supplied(tag))
            ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
            with self.assertRaises(HTTPException) as x:self.public(t)
            self.assertEqual(x.exception.status_code,422)
    def test_duplicate_forbidden_target_each_filled_actual_index_direct_public422(self):
        t=fixture();loc=target(t,'');loc['children'].append(node('additionalIdentifier',text='SYNADD'));loc['children'].append(node('additionalIdentifier',text='OTHER'));ii,cc=self.direct(t);self.assertEqual([i['path'] for i in ii],[PATH+'/additionalIdentifier[2]',PATH+'/additionalIdentifier[3]'])
        with self.assertRaises(HTTPException) as x:self.public(t)
        self.assertEqual(x.exception.status_code,422)
    def test_other_classifiers_prior_content_issues_and_selector_not_presence_prerequisites(self):
        t=fixture(None);target(t)
        for kw in [{'unavailable_lists':['snapshot','447COM','2LT','469COM']},{'existing_issues':[{'path':PATH+'/qualifierOfIdentification[1]'}]},{'existing_issues':[{'path':TARGET}]}]:
            ii,cc=self.direct(t,**kw);self.assertEqual(len(ii),1);self.assertEqual(cc[0]['status'],'prohibited')
        for code in [None,'','Q','Y','X']:
            t=fixture(code);target(t);ii,cc=only(self.public(t));self.assertEqual(len(ii),1);self.assertEqual(cc[0]['status'],'prohibited')
    def test_absent_location_and_other_levels_do_not_inherit_rule(self):
        t=document();cons(t)['children']=[n for n in cons(t)['children'] if n['tag']!='LocationOfGoods'];self.assertEqual(only(self.public(t)),([],[]))
        t=fixture();target(t);ii,cc=only(self.public(t));self.assertEqual([c['path'] for c in cc],[TARGET]);self.assertFalse(any('/Exporter[' in c['path'] or '/GoodsItem[' in c['path'] or 'StoringLocation' in c['path'] for c in cc))
        self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
    def test_full_model_and_report_two_restores_exact_no_auto_edit(self):
        t=fixture();loc=target(t,' SYNADD ');b=copy.deepcopy(t);r=self.public(t);n=next(n for n in loc['children'] if n['tag']=='additionalIdentifier');n['text']='';self.assertNotEqual(self.public(t),r);n['text']=' SYNADD ';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)

