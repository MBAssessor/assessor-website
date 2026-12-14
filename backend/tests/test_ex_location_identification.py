"""Full R654 p433-435 bound location branches; presence is not registry/content PASS."""
import copy
import unittest
from datetime import date
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,CON,document
from test_ex_seal_conditions import rows,leaf
from test_ex_location_conditions import cons

PATH=CON+'/LocationOfGoods[1]';CHOICE={'U':'unLocode','Y':'authorisationNumber','V':'CustomsOffice','W':'GNSS','X':'EconomicOperator','Z':'Address','T':'PostcodeAddress'}
TARGETS=list(CHOICE.values())+['ContactPerson']
def node(tag,children=(),text=''):return dict(tag=tag,text=text,children=list(children))
def supplied(tag):
    if tag=='unLocode':return node(tag,text='SYN-LOC')
    if tag=='authorisationNumber':return node(tag,text='SYN-AUTH')
    children={'CustomsOffice':[node('referenceNumber',text='SYN00000')],'GNSS':[node('latitude',text='54.123456'),node('longitude',text='25.123456')],'EconomicOperator':[node('identificationNumber',text='LTSYNTHETIC0001')],'Address':[node('streetAndNumber',text='Sintetine g. 1'),node('city',text='Vilnius'),node('country',text='LT')],'PostcodeAddress':[node('postcode',text='00000'),node('country',text='LT')],'ContactPerson':[node('sequenceNumber',text='1'),node('name',text='Kontaktas'),node('phoneNumber',text='000'),node('eMailAddress',text='syn@example.invalid')]}
    return node(tag,children[tag])
def location(t,code='U',entries=()):
    c=cons(t);c['children']=[x for x in c['children'] if x['tag']!='LocationOfGoods'];cc=[node('typeOfLocation',text='A')]
    if code is not None:cc.append(node('qualifierOfIdentification',text=code))
    n=node('LocationOfGoods',cc+copy.deepcopy(list(entries)));c['children'].append(n);return n
def fixture(code='U',entries=()):
    t=document();location(t,code,entries);return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R654LT']],[c for c in r['field_conditions'] if c['rules']==['R654LT']]

class TestLocationIdentification(unittest.TestCase):
    def public(self,t):
        b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
    def direct(self,t,**kw):
        b=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kw);self.assertEqual(t,b);self.assertFalse(cov['complete']);return [i for i in ii if i['rules']==['R654LT']],[c for c in cc if c['rules']==['R654LT']]
    def test_all_seven_branches_exact_required_and_prohibited_targets(self):
        for code,chosen in CHOICE.items():
            ii,cc=only(self.public(fixture(code)));self.assertEqual([i['path'] for i in ii],[PATH+'/'+chosen+'[1]']);self.assertEqual([c['path'] for c in cc],[PATH+'/'+tag+'[1]' for tag in TARGETS]);self.assertTrue(all(c['source_pages']==[433,434,435] for c in cc))
            self.assertEqual([c['status'] for c in cc],['required' if tag==chosen else 'optional' if tag=='ContactPerson' and code!='V' else 'prohibited' for tag in TARGETS])
    def test_selected_supplied_presence_only_for_all_seven(self):
        for code,chosen in CHOICE.items():self.assertEqual(only(self.public(fixture(code,[supplied(chosen)])))[0],[])
    def test_each_other_filled_target_is_prohibited_for_each_choice(self):
        for code,chosen in CHOICE.items():
            for tag in CHOICE.values():
                if tag==chosen:continue
                ii,cc=only(self.public(fixture(code,[supplied(chosen),supplied(tag)])));self.assertEqual([i['path'] for i in ii],[PATH+'/'+tag+'[1]'])
    def test_contact_v_each_row_prohibited_other_choices_no_r654_prohibition(self):
        for code,chosen in CHOICE.items():
            contacts=[supplied('ContactPerson'),supplied('ContactPerson')];leaf(contacts[1],'sequenceNumber','2');ii,cc=only(self.public(fixture(code,[supplied(chosen)]+contacts)));self.assertEqual([i['path'] for i in ii],[PATH+'/ContactPerson[1]',PATH+'/ContactPerson[2]'] if code=='V' else [])
    def test_scalar_missing_blank_whitespace_required_and_forbidden_unused(self):
        for code,chosen in [('U','unLocode'),('Y','authorisationNumber')]:
            for raw in [None,'',' \t\r\n']:
                entries=[] if raw is None else [node(chosen,text=raw)];ii,cc=only(self.public(fixture(code,entries)));self.assertEqual([i['path'] for i in ii],[PATH+'/'+chosen+'[1]'])
                ii,cc=only(self.public(fixture('Z',[supplied('Address')]+entries)));self.assertEqual(ii,[])
    def test_required_empty_group_present_but_inner_missing_and_forbidden_empty_used(self):
        for code,chosen in CHOICE.items():
            if chosen in ['unLocode','authorisationNumber']:continue
            t=fixture(code,[node(chosen)]);r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any('/'+chosen+'[1]/' in i['path'] for i in r['issues']))
            ii,cc=only(self.public(fixture('U',[supplied('unLocode'),node(chosen)])));self.assertEqual([i['path'] for i in ii],[PATH+'/'+chosen+'[1]'])
    def test_invalid_selected_content_not_missing_or_registry_approved(self):
        for code,chosen in CHOICE.items():
            n=supplied(chosen)
            if n['children']:n['children'][0]['text']='SYNTHETIC-CONTENT-THAT-EXCEEDS-EVERY-RELEVANT-LENGTH-'+'X'*80
            else:n['text']='X'*80
            r=self.public(fixture(code,[n]));self.assertEqual(only(r)[0],[]);self.assertTrue(any('/'+chosen+'[1]' in i['path'] and not(i.get('kind')=='conditional' and i['rules']==['R654LT']) for i in r['issues']))
    def test_missing_blank_invalid_padded_lowercase_choice_all_pending_no_else(self):
        for code in [None,'',' ','Q','UU',' U','U ','u','١']:
            ii,cc=only(self.public(fixture(code,[supplied(t) for t in CHOICE.values()])));self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending']*8)
    def test_classifier_and_prior_invalid_are_only_selector_dependencies(self):
        for kw in [{'unavailable_lists':['447COM']},{'unavailable_lists':['snapshot']},{'existing_issues':[{'path':PATH+'/qualifierOfIdentification[1]'}]}]:
            ii,cc=self.direct(fixture(),**kw);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending']*8)
        for unavailable in [['484COM'],['COL'],['469COM'],['512COM','514COM']]:
            ii,cc=self.direct(fixture(),unavailable_lists=unavailable);self.assertEqual(len(ii),1);self.assertEqual(cc[0]['status'],'required')
        ii,cc=self.direct(fixture('Q'));self.assertEqual(ii,[]);self.assertTrue(all('bendro ELSE' in c['reason'] for c in cc))
    def test_duplicate_selector_and_location_pending_direct_public422(self):
        for duplicate in ['qualifierOfIdentification','LocationOfGoods']:
            t=fixture();loc=rows(cons(t),'LocationOfGoods')[0]
            if duplicate=='qualifierOfIdentification':loc['children'].append(node(duplicate,text='Y'))
            else:cons(t)['children'].append(copy.deepcopy(loc))
            ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertEqual(len(cc),8 if duplicate=='qualifierOfIdentification' else 16)
            with self.assertRaises(HTTPException) as x:self.public(t)
            self.assertEqual(x.exception.status_code,422)
    def test_duplicate_selected_target_pending_forbidden_repeated_witnesses_exact(self):
        for code in ['U','W']:
            chosen=CHOICE[code];t=fixture(code,[supplied(chosen),supplied(chosen)]);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(next(c['status'] for c in cc if c['path']==PATH+'/'+chosen+'[1]'),'pending')
            with self.assertRaises(HTTPException) as x:self.public(t)
            self.assertEqual(x.exception.status_code,422)
        t=fixture('V',[supplied('CustomsOffice'),node('unLocode',text=''),node('unLocode',text='SYN-LOC'),node('Address'),node('Address')]);ii,cc=self.direct(t);self.assertEqual([i['path'] for i in ii],[PATH+'/unLocode[2]',PATH+'/Address[1]',PATH+'/Address[2]'])
    def test_absent_location_independent_type_additional_identifier_and_other_addresses(self):
        t=document();cons(t)['children']=[n for n in cons(t)['children'] if n['tag']!='LocationOfGoods'];self.assertEqual(only(self.public(t)),([],[]))
        t=fixture();loc=rows(cons(t),'LocationOfGoods')[0];leaf(loc,'typeOfLocation','Q');loc['children'].append(node('additionalIdentifier',text='SYN-ADD'));ii,cc=only(self.public(t));self.assertEqual([i['path'] for i in ii],[PATH+'/unLocode[1]']);self.assertFalse(any('additionalIdentifier' in c['path'] for c in cc));self.assertFalse(any('/Exporter[' in c['path'] or '/Declarant[' in c['path'] for c in cc))
        t=fixture();gs=rows(t,'GoodsShipment')[0];c2=copy.deepcopy(cons(t));gs['children'].append(c2);leaf(rows(c2,'LocationOfGoods')[0],'qualifierOfIdentification','Y');ii,cc=self.direct(t);self.assertEqual([i['path'] for i in ii],[PATH+'/unLocode[1]',PATH.replace('Consignment[1]','Consignment[2]')+'/authorisationNumber[1]'])
    def test_original_dated_start_and_rollover_not_new_lookup_policy(self):
        for day,code,status in [(date(2024,10,22),'U','pending'),(date(2024,10,23),'U','required'),(date(2025,6,23),'X','pending'),(date(2025,6,24),'X','required'),(date(2025,10,31),'T','required'),(date(2025,11,1),'T','required')]:
            class LookupDate(date):
                @classmethod
                def today(cls):return day
            with patch('app.services.customs_code_validation.date',LookupDate):ii,cc=only(self.public(fixture(code)))
            self.assertEqual(next(c['status'] for c in cc if c['path']==PATH+'/'+CHOICE[code]+'[1]'),status)
    def test_raw_data_full_model_report_double_restore_and_nonex(self):
        t=fixture('Y',[supplied('authorisationNumber')]);b=copy.deepcopy(t);r=self.public(t);selector=rows(rows(cons(t),'LocationOfGoods')[0],'qualifierOfIdentification')[0];selector['text']='V';self.assertNotEqual(self.public(t),r);selector['text']='Y';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
        self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
