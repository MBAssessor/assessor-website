"""Official R720/R721 eight IE515 bindings and dated exceptions; presence only."""
import copy,sqlite3,unittest
from datetime import date
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC,document
from test_ex_location_identification import node

GROUPS=['Declaration/Exporter[1]/Address[1]','Declaration/Declarant[1]/Address[1]','Declaration/GoodsShipment[1]/Consignment[1]/Consignor[1]/Address[1]','Declaration/GoodsShipment[1]/Consignment[1]/Consignee[1]/Address[1]','Declaration/GoodsShipment[1]/Consignment[1]/LocationOfGoods[1]/Address[1]','Declaration/GoodsShipment[1]/Consignment[1]/LocationOfGoods[1]/PostcodeAddress[1]','Declaration/GoodsShipment[1]/GoodsItem[1]/Consignor[1]/Address[1]','Declaration/GoodsShipment[1]/GoodsItem[1]/Consignee[1]/Address[1]']
TARGETS=[g+('/houseNumber[1]' if 'PostcodeAddress' in g else '/postcode[1]') for g in GROUPS]
def rows(n,tag):return [c for c in n['children'] if c['tag']==tag]
def at(t,path,create=False):
    n=t
    for seg in path.split('/')[1:]:
        tag,num=seg[:-1].split('[');num=int(num)
        while create and len(rows(n,tag))<num:n['children'].append(node(tag))
        n=rows(n,tag)[num-1]
    return n
def fixture(filled=False,exceptions=False):
    t=document()
    for g in GROUPS:
        n=at(t,g,True);country='IE' if 'PostcodeAddress' in g and exceptions else 'NL' if 'PostcodeAddress' in g else 'HR' if exceptions else 'LT'
        n['children']=[node('country',text=country)]
        if filled:n['children'].append(node('houseNumber' if 'PostcodeAddress' in g else 'postcode',text='SYN1'))
    return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in [['R720LT'],['R721LT']]],[c for c in r['field_conditions'] if c['rules'] in [['R720LT'],['R721LT']]]
def bypath(cc):return {c['path']:c for c in cc}

class TestAddressPostcodes(unittest.TestCase):
    def public(self,t):
        b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
    def direct(self,t,**kw):
        b=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kw);self.assertEqual(t,b);self.assertFalse(cov['complete']);return [i for i in ii if i['rules'] in [['R720LT'],['R721LT']]],[c for c in cc if c['rules'] in [['R720LT'],['R721LT']]]
    def test_all_eight_explicit_bindings_known_nonexception_required_exact_paths(self):
        ii,cc=only(self.public(fixture()));self.assertEqual({i['path'] for i in ii},set(TARGETS));self.assertEqual(set(bypath(cc)),set(TARGETS));self.assertTrue(all(c['status']=='required' and c['source_pages']==[446] for c in cc))
    def test_known_exception_all_eight_optional_never_prohibit_filled_values(self):
        for filled in [False,True]:
            ii,cc=only(self.public(fixture(filled,True)));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='optional' for c in cc))
    def test_missing_blank_whitespace_required_target_present_not_content_certified(self):
        for raw in ['', ' \t\r\n']:
            t=fixture(True)
            for g,path in zip(GROUPS,TARGETS):at(t,path)['text']=raw
            ii,cc=only(self.public(t));self.assertEqual({i['path'] for i in ii},set(TARGETS));self.assertTrue(all(c['status']=='required' for c in cc))
    def test_invalid_nonblank_target_content_not_missing_and_raw_retained(self):
        t=fixture(True)
        for p in TARGETS:at(t,p)['text']='X'*80
        r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='required' for c in cc));self.assertTrue(all(any(i['path']==p and i.get('kind')!='conditional' for i in r['issues']) for p in TARGETS))
    def test_missing_blank_invalid_padded_lowercase_country_not_list_nonmember(self):
        for raw in [None,'',' \t','ZZ','lt',' LT','LT ','L','123']:
            t=fixture()
            for g in GROUPS:
                n=at(t,g)
                if raw is None:n['children']=[c for c in n['children'] if c['tag']!='country']
                else:rows(n,'country')[0]['text']=raw
            ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
    def test_missing_exception_list_only_blocks_its_own_rule(self):
        for missing,rule in [('515COM','R720LT'),('513COM','R721LT')]:
            ii,cc=self.direct(fixture(),unavailable_lists=[missing]);self.assertTrue(all(c['status']==('pending' if c['rules']==[rule] else 'required') for c in cc));self.assertTrue(all(i['rules']!=[rule] for i in ii))
        original=dated_lists
        def unavailable(ids,day):
            codes,missing=original(ids,day);codes.pop('515COM',None);return codes,missing+['515COM']
        with patch('app.services.ex_conditional_validation.dated_lists',unavailable):
            ii,cc=only(self.public(fixture()));self.assertTrue(all(c['status']==('pending' if c['rules']==['R720LT'] else 'required') for c in cc))
    def test_missing_base_or_snapshot_and_lookup_error_pending_without_global_false_branch(self):
        ii,cc=self.direct(fixture(),unavailable_lists=['505COM']);self.assertEqual(sum(c['status']=='pending' for c in cc),6);self.assertEqual(len(ii),2)
        ii,cc=self.direct(fixture(),unavailable_lists=['snapshot']);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
        with patch('app.services.ex_conditional_validation.dated_lists',side_effect=sqlite3.OperationalError('synthetic unavailable')):
            ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
    def test_exception_membership_does_not_establish_country_validity_in_own_base(self):
        t=fixture();rows(at(t,GROUPS[0]),'country')[0]['text']='AQ';rows(at(t,GROUPS[5]),'country')[0]['text']='HR';ii,cc=only(self.public(t));d=bypath(cc);self.assertEqual(d[TARGETS[0]]['status'],'pending');self.assertEqual(d[TARGETS[5]]['status'],'pending')
    def test_prior_country_issue_is_dependency_but_target_issue_is_separate(self):
        ii,cc=self.direct(fixture(),existing_issues=[{'path':GROUPS[0]+'/country[1]'}]);self.assertEqual(bypath(cc)[TARGETS[0]]['status'],'pending');self.assertEqual(len(ii),7)
        ii,cc=self.direct(fixture(True),existing_issues=[{'path':TARGETS[0]}]);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='required' for c in cc))
    def test_duplicate_country_target_address_and_parent_pending_direct_public422(self):
        for kind in ['country','postcode','Address','Exporter']:
            t=fixture(True);addr=at(t,GROUPS[0])
            if kind in ['country','postcode']:addr['children'].append(copy.deepcopy(rows(addr,kind)[0]))
            elif kind=='Address':at(t,'Declaration/Exporter[1]')['children'].append(copy.deepcopy(addr))
            else:t['children'].append(copy.deepcopy(at(t,'Declaration/Exporter[1]')))
            ii,cc=self.direct(t);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].startswith('Declaration/Exporter[')))
            with self.assertRaises(HTTPException) as x:self.public(t)
            self.assertEqual(x.exception.status_code,422)
    def test_absent_groups_and_unbound_postcode_do_not_inherit_country_rule(self):
        t=document();self.assertEqual(only(self.public(t)),([],[]))
        t=fixture();r=self.public(t);ii,cc=only(r);self.assertFalse(any(c['path']==GROUPS[5]+'/postcode[1]' for c in cc));self.assertFalse(any('ContactPerson' in c['path'] for c in cc))
    def test_two_actual_items_country_scope_and_other_item_exact(self):
        t=fixture();gs=rows(t,'GoodsShipment')[0];item=rows(gs,'GoodsItem')[0];second=copy.deepcopy(item);rows(at(second,'GoodsItem/Consignor[1]/Address[1]'),'country')[0]['text']='HR';gs['children'].append(second)
        ii,cc=only(self.public(t));d=bypath(cc);p=TARGETS[6];self.assertEqual(d[p]['status'],'required');self.assertEqual(d[p.replace('GoodsItem[1]','GoodsItem[2]')]['status'],'optional')
    def test_original_515_date_end_injected_lookup_only_not_business_validation_date(self):
        for day,status in [(date(2026,3,29),'optional'),(date(2026,3,30),'required')]:
            class LookupDate(date):
                @classmethod
                def today(cls):return day
            t=fixture();rows(at(t,GROUPS[0]),'country')[0]['text']='GY'
            with patch('app.services.customs_code_validation.date',LookupDate),patch('app.services.ex_conditional_validation.date',LookupDate):ii,cc=only(self.public(t))
            self.assertEqual(bypath(cc)[TARGETS[0]]['status'],status)
    def test_full_model_report_two_restores_and_nonex_unchanged(self):
        t=fixture();b=copy.deepcopy(t);r=self.public(t);n=rows(at(t,GROUPS[0]),'country')[0];n['text']='HR';self.assertNotEqual(self.public(t),r);n['text']='LT';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))

