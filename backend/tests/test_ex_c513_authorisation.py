"""R728 non-LT presentation office requires root C513; R730/MLS/roles separate."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ROOT='Declaration';PATH=ROOT+'/Authorisation';H=PATH+'[1]';OFFICE=ROOT+'/CustomsOfficeOfPresentation[1]';REF=OFFICE+'/referenceNumber[1]';GROUPS=[PATH]
def in_scope(p):return p==PATH
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R728LT']],[c for c in r['field_conditions'] if c['rules']==['R728LT']]
def auth(code='C513',ref='SYN-C513',seq='1',holder='LT-SYN-H'):return node('Authorisation',children=[node('sequenceNumber',text=seq),node('type',text=code),node('referenceNumber',text=ref),node('holderOfAuthorisation',text=holder)])
def fixture(office='AT010000',code=None):
 t=document(offices=(office,'LTKA1000'),procedures=('10','10'))
 if code:at(t,H,True).update(auth(code))
 return t
def remove(t,p):
 parent,last=p.rsplit('/',1);tag,num=last[:-1].split('[');par=at(t,parent);par['children'].remove(rows(par,tag)[int(num)-1])
class TestC513Authorisation(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),1);self.assertEqual(cc[0]['path'],PATH);self.assertEqual(cc[0]['status'],status);self.assertEqual(cc[0]['source_pages'],[448]);self.assertEqual(len(ii),errors);return ii,cc
 def test_foreign_office_absent_c513_requires_one_collection_issue(self):self.check(fixture(),'required',1)
 def test_foreign_office_c513_satisfies_only_type_presence(self):self.check(fixture(code='C513'),'required')
 def test_lt_office_neither_requires_nor_prohibits_c513(self):
  for code in [None,'C513']:self.check(fixture('LTVC0100',code),'optional')
 def test_absent_office_inactive_with_separate_structure_issue(self):
  for code in [None,'C513']:
   t=fixture(code=code);remove(t,OFFICE);self.check(t,'optional');self.assertTrue(any('CustomsOfficeOfPresentation' in i['path'] for i in self.public(t)['issues']))
 def test_empty_office_and_missing_reference_unknown_not_absence(self):
  for mode in ['empty','missing']:
   t=fixture(code='C513');remove(t,REF)
   if mode=='empty':at(t,OFFICE)['children']=[]
   self.check(t,'pending')
 def test_invalid_blank_case_space_reference_pending_raw_preserved(self):
  for raw in ['', ' ', 'at010000','ZZZZ9999','AT1',' AT010000','AT010000 ']:
   t=fixture(raw,'C513');self.check(t,'pending');self.assertEqual(at(t,REF)['text'],raw)
 def test_export_office_not_the_trigger_and_other_controls_independent(self):
  t=fixture('LTVC0100');at(t,'Declaration/CustomsOfficeOfExport[1]/referenceNumber[1]')['text']='AT010000';self.check(t,'optional')
  t=fixture();at(t,'Declaration/additionalDeclarationType[1]')['text']='C';self.check(t,'required',1)
 def test_other_valid_root_type_not_c513(self):self.check(fixture(code='C512'),'required',1)
 def test_item_authorisation_not_root_witness(self):
  t=fixture();at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]/Authorisation[1]',True).update(auth('C626'));self.check(t,'required',1)
 def test_blank_unlisted_type_not_coerced(self):
  for code in ['', ' ', 'c513',' C513','C513 ','XXXX']:
   t=fixture(code='C513');at(t,H+'/type[1]')['text']=code;self.check(t,'pending')
 def test_known_witness_and_unknown_neighbour_real_indices(self):
  t=fixture(code='C513');at(t,PATH+'[2]',True)['children']=[];self.check(t,'required')
  t=fixture(code='C512');at(t,PATH+'[2]',True).update(auth(seq='2'));self.check(t,'required')
  t=fixture(code='C512');at(t,PATH+'[2]',True)['children']=[];self.check(t,'pending')
 def test_reference_sequence_holder_not_presence_dependencies(self):
  for p in [H+'/referenceNumber[1]',H+'/sequenceNumber[1]',H+'/holderOfAuthorisation[1]']:
   t=fixture(code='C513');remove(t,p);self.check(t,'required')
 def test_only_necessary_classifier_dependencies(self):
  t=fixture();ii,cc=self.direct(t,unavailable_lists=['412COM']);self.assertEqual(cc[0]['status'],'required');self.assertEqual(len(ii),1)
  t=fixture('LTVC0100','C513');ii,cc=self.direct(t,unavailable_lists=['412COM']);self.assertEqual(cc[0]['status'],'optional');self.assertEqual(ii,[])
  t=fixture(code='C513');remove(t,OFFICE);ii,cc=self.direct(t,unavailable_lists=['COL']);self.assertEqual(cc[0]['status'],'optional');self.assertEqual(ii,[])
  for missing in ['COL','412COM']:
   ii,cc=self.direct(fixture(code='C513'),unavailable_lists=[missing]);self.assertEqual(cc[0]['status'],'pending');self.assertEqual(ii,[])
 def test_duplicate_office_reference_type_public422_direct_pending(self):
  for p,value in [(ROOT,copy.deepcopy(at(fixture(),OFFICE))),(OFFICE,node('referenceNumber',text='LTVC0100')),(H,node('type',text='C513'))]:
   t=fixture(code='C513');at(t,p)['children'].append(value);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_max10_changed_binding_and_existing_reference_issue_guards(self):
  t=fixture(code='C513')
  for i in range(2,11):at(t,PATH+f'[{i}]',True).update(auth(seq=str(i),ref='SYN-'+str(i)))
  ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
  for tag,field,key,val in [('CustomsOfficeOfPresentation','referenceNumber','source_page',128),('Authorisation','type','description','')]:
   s=copy.deepcopy(SPEC);n=next(n for n in s['tree']['children'] if n['tag']==tag);next(n for n in n['children'] if n['tag']==field)[key]=val;ii,cc=self.direct(fixture(code='C513'),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(code='C513'),existing_issues=[{'path':REF}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_one_condition_two_full_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,H,True).update(auth());self.check(t,'required');remove(t,H);self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
