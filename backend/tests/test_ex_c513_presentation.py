"""R730 converse literal prefix; R728/MLS validity, rights and roles separate."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ROOT='Declaration';AUTH=ROOT+'/Authorisation';H=AUTH+'[1]';OFFICE=ROOT+'/CustomsOfficeOfPresentation[1]';REF=OFFICE+'/referenceNumber[1]';GROUPS=[ROOT+'/CustomsOfficeOfPresentation']
def in_scope(p):return re.fullmatch(r'Declaration/CustomsOfficeOfPresentation\[\d+\]/referenceNumber\[\d+\]',p) is not None
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R730LT']],[c for c in r['field_conditions'] if c['rules']==['R730LT']]
def auth(code='C513',ref='SYN-C513',seq='1',holder='LT-SYN-H'):return node('Authorisation',children=[node('sequenceNumber',text=seq),node('type',text=code),node('referenceNumber',text=ref),node('holderOfAuthorisation',text=holder)])
def fixture(office='LTVC0100',code='C513'):
 t=document(offices=(office,'LTKA1000'),procedures=('10','10'))
 if code:at(t,H,True).update(auth(code))
 return t
def remove(t,p):
 parent,last=p.rsplit('/',1);tag,num=last[:-1].split('[');par=at(t,parent);par['children'].remove(rows(par,tag)[int(num)-1])
class TestC513Presentation(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual([(c['path'],c['status']) for c in cc],[(REF,status)]);self.assertTrue(all(c['source_pages']==[448,449] for c in cc));self.assertEqual(len(ii),errors);return ii,cc
 def test_active_c513_lithuanian_reference_rejected(self):self.check(fixture(),'constraint',1)
 def test_active_c513_foreign_reference_satisfies_only_prefix(self):self.check(fixture('AT010000'),'constraint')
 def test_absent_or_other_valid_authorisation_inactive(self):
  for code in [None,'C512']:
   for office in ['LTVC0100','AT010000']:self.check(fixture(office,code),'optional')
 def test_empty_group_missing_type_trigger_pending(self):
  for children in [[],[node('sequenceNumber',text='1')]]:
   t=fixture();at(t,H)['children']=children;self.check(t,'pending')
 def test_invalid_blank_case_space_type_pending(self):
  for raw in ['', ' ', 'c513',' C513','C513 ','XXXX']:
   t=fixture();at(t,H+'/type[1]')['text']=raw;self.check(t,'pending');self.assertEqual(at(t,H+'/type[1]')['text'],raw)
 def test_known_witness_with_unknown_neighbour_and_actual_second_row(self):
  t=fixture();at(t,AUTH+'[2]',True)['children']=[];self.check(t,'constraint',1)
  t=fixture(code='C512');at(t,AUTH+'[2]',True).update(auth(seq='2'));self.check(t,'constraint',1)
  t=fixture(code='C512');at(t,AUTH+'[2]',True)['children']=[];self.check(t,'pending')
 def test_missing_office_or_reference_pending_with_structure_separate(self):
  for p in [OFFICE,REF]:
   t=fixture();remove(t,p);self.check(t,'pending');self.assertTrue(any('CustomsOfficeOfPresentation' in i['path'] and i.get('kind')!='conditional' for i in self.public(t)['issues']))
 def test_blank_invalid_raw_reference_not_nonlt_pass(self):
  for raw in ['', ' ', 'at010000','ZZZZ9999','AT1',' AT010000','AT010000 ']:
   t=fixture(raw);self.check(t,'pending');self.assertEqual(at(t,REF)['text'],raw)
 def test_inactive_rule_does_not_add_reference_use_policy(self):
  t=fixture(code=None);remove(t,OFFICE);self.check(t,'optional')
  self.check(fixture(' ',None),'optional')
 def test_reference_sequence_holder_not_trigger_dependencies(self):
  for p in [H+'/referenceNumber[1]',H+'/sequenceNumber[1]',H+'/holderOfAuthorisation[1]']:
   t=fixture();remove(t,p);self.check(t,'constraint',1)
 def test_item_level_authorisation_not_root_trigger(self):
  t=fixture(code=None);at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]/Authorisation[1]',True).update(auth('C626'));self.check(t,'optional')
 def test_export_office_and_other_fields_not_target_or_trigger(self):
  t=fixture();at(t,'Declaration/CustomsOfficeOfExport[1]/referenceNumber[1]')['text']='AT010000';self.check(t,'constraint',1)
  t=fixture('AT010000');at(t,'Declaration/additionalDeclarationType[1]')['text']='C';self.check(t,'constraint')
 def test_classifier_dependency_scope(self):
  ii,cc=self.direct(fixture(code=None),unavailable_lists=['COL','412COM']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'optional')
  ii,cc=self.direct(fixture(code='C512'),unavailable_lists=['COL']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'optional')
  for missing in ['COL','412COM']:
   ii,cc=self.direct(fixture(),unavailable_lists=[missing]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_duplicate_office_reference_and_type_keep_indices_public422(self):
  for p,value,wanted in [(ROOT,copy.deepcopy(at(fixture(),OFFICE)),[REF,ROOT+'/CustomsOfficeOfPresentation[2]/referenceNumber[1]']),(OFFICE,node('referenceNumber',text='AT010000'),[REF,OFFICE+'/referenceNumber[2]']),(H,node('type',text='C513'),[REF])]:
   t=fixture();at(t,p)['children'].append(value);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],wanted);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_max10_binding_and_existing_issue_guards(self):
  t=fixture()
  for i in range(2,11):at(t,AUTH+f'[{i}]',True).update(auth(seq=str(i),ref='SYN-'+str(i)))
  ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
  s=copy.deepcopy(SPEC);n=next(n for n in s['tree']['children'] if n['tag']=='CustomsOfficeOfPresentation');n['children'][0]['rules']=[];ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  for p in [REF,H+'/type[1]']:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_one_condition_two_full_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,REF)['text']='AT010000';self.check(t,'constraint');at(t,REF)['text']='LTVC0100';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
