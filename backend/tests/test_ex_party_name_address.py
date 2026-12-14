"""R645 bound root parties: exact placeholder presence, unproved trader ELSE pending."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC
from test_ex_reference_target_conditions import sample, item
from test_ex_seal_conditions import rows, leaf

SPECIAL='LT999999999999999'
def node(tag,children=(),text=''):return dict(tag=tag,text=text,children=list(children))
def address():return node('Address',[node('streetAndNumber',text='Sintetine g. 1'),node('city',text='Vilnius'),node('country',text='LT')])
def party(tag,identifier=SPECIAL,name=None,addr=None):
    cc=[]
    if name is not None:cc.append(node('name',text=name))
    if identifier is not None:cc.append(node('identificationNumber',text=identifier))
    if addr is not None:cc.append(copy.deepcopy(addr))
    return node(tag,cc)
def document(identifier=SPECIAL,name=None,addr=None):
    t=sample(('1',));t['children']=[c for c in t['children'] if c['tag'] not in ['Exporter','Declarant']];t['children'].extend([party(tag,identifier,name,addr) for tag in ['Exporter','Declarant']]);return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R645LT']],[c for c in r['field_conditions'] if c['rules']==['R645LT']]

class TestPartyNameAddress(unittest.TestCase):
    def public(self,t):
        before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,before)
        self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
    def direct(self,t,**kw):
        before=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kw);self.assertEqual(t,before);self.assertFalse(cov['complete'])
        return [i for i in ii if i['rules']==['R645LT']],[c for c in cc if c['rules']==['R645LT']]
    def test_exact_placeholder_each_bound_name_and_group_required(self):
        ii,cc=only(self.public(document()));self.assertEqual(len(ii),4);self.assertEqual([c['status'] for c in cc],['required']*4)
        self.assertEqual([c['path'] for c in cc],[f'Declaration/{tag}[1]/{field}[1]' for tag in ['Exporter','Declarant'] for field in ['name','Address']]);self.assertTrue(all(c['source_pages']==[432,433] for c in cc))
    def test_filled_name_address_presence_is_not_eori_or_content_pass(self):
        ii,cc=only(self.public(document(name='Sintetinis asmuo',addr=address())));self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['required']*4)
    def test_blank_name_missing_name_both_require_filling(self):
        for name in [None,'',' \t\r\n']:
            ii,cc=only(self.public(document(name=name,addr=address())));self.assertEqual(len(ii),2);self.assertTrue(all('/name[1]' in i['path'] for i in ii))
    def test_empty_address_present_separate_inner_missing_diagnostics(self):
        r=self.public(document(name='Asmuo',addr=node('Address')));ii,cc=only(r);self.assertEqual(ii,[])
        self.assertTrue(any('Address[1]/streetAndNumber' in i['path'] for i in r['issues']));self.assertTrue(any('Address[1]/country' in i['path'] for i in r['issues']))
    def test_invalid_nonblank_name_and_address_content_not_missing(self):
        a=address();leaf(a,'city','V'*36);r=self.public(document(name='N'*71,addr=a));ii,cc=only(r);self.assertEqual(ii,[])
        self.assertTrue(any('/name[1]' in i['path'] and i.get('kind')!='conditional' for i in r['issues']));self.assertTrue(any('/city[1]' in i['path'] for i in r['issues']))
    def test_missing_blank_invalid_padded_lowercase_duplicate_dependency_pending(self):
        for identifier in [None,'',' ','Q','lt999999999999999',' LT999999999999999',SPECIAL+' ','LT','LT'+'A'*16,'LTABC DEF','LTABC\n','LTĄ1']:
            ii,cc=only(self.public(document(identifier)));self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending']*4)
    def test_syntax_valid_nonplaceholder_not_confirmed_trader_or_else_prohibition(self):
        for identifier in ['LTSYNTHETIC0001','DE123','LT999999999999998','LT99999999999999','LT!']:
            r=self.public(document(identifier,name='Asmuo',addr=address()));ii,cc=only(r);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending']*4)
            self.assertTrue(all('EORI statusas / MPR' in c['reason'] for c in cc))
    def test_existing_invalid_and_unavailable_classifier_are_different_dependencies(self):
        ii,cc=self.direct(document(),existing_issues=[{'path':'Declaration/Exporter[1]/identificationNumber[1]'}]);self.assertEqual([c['status'] for c in cc],['pending','pending','required','required']);self.assertEqual(len(ii),2)
        ii,cc=self.direct(document(),unavailable_lists=['snapshot','505COM']);self.assertEqual([c['status'] for c in cc],['required']*4);self.assertEqual(len(ii),4)
    def test_duplicate_identifier_direct_pending_public422(self):
        t=document();rows(t,'Exporter')[0]['children'].append(node('identificationNumber',text=SPECIAL));ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],['pending','pending','required','required']);self.assertEqual(len(ii),2)
        with self.assertRaises(HTTPException) as x:self.public(t)
        self.assertEqual(x.exception.status_code,422)
    def test_duplicate_target_is_pending_only_for_that_target_public422(self):
        for tag,expected in [('name',['pending','required','required','required']),('Address',['required','pending','required','required'])]:
            t=document(name='Asmuo',addr=address());p=rows(t,'Exporter')[0];p['children'].append(node('name',text='Kitas') if tag=='name' else address());ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],expected);self.assertEqual(ii,[])
            with self.assertRaises(HTTPException) as x:self.public(t)
            self.assertEqual(x.exception.status_code,422)
    def test_absent_groups_and_unbound_consignees_contact_names_untouched(self):
        t=sample(('1',));t['children']=[c for c in t['children'] if c['tag'] not in ['Exporter','Declarant']];gi=item(t);gi['children'].append(party('Consignee',name='Gavejas',addr=address()));ii,cc=only(self.public(t));self.assertEqual((ii,cc),([],[]))
        t=document();rows(t,'Declarant')[0]['children'].append(node('ContactPerson',[node('sequenceNumber',text='1'),node('name',text='Kontaktas'),node('phoneNumber',text='000'),node('eMailAddress',text='syn@example.invalid')]));ii,cc=only(self.public(t));self.assertEqual(len(cc),4);self.assertFalse(any('ContactPerson' in c['path'] for c in cc))
    def test_duplicate_bound_party_direct_pending_no_first_group_assumption(self):
        t=document();t['children'].append(party('Exporter'));ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],['pending']*4+['required']*2);self.assertEqual(len(ii),2);self.assertTrue(any('Exporter[2]' in c['path'] for c in cc))
        with self.assertRaises(HTTPException) as x:self.public(t)
        self.assertEqual(x.exception.status_code,422)
    def test_raw_model_full_report_both_restores_and_nonex_unchanged(self):
        t=document();before=copy.deepcopy(t);r=self.public(t);leaf(rows(t,'Exporter')[0],'name',' Sintetinis ');changed=self.public(t);self.assertNotEqual(changed,r);leaf(rows(t,'Exporter')[0],'name',None)
        self.assertEqual(t,before);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
        self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
