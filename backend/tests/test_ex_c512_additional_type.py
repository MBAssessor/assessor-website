"""R723 C512 restricts additional type; U codelist mismatch and R727 separate."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ROOT='Declaration';AUTH=ROOT+'/Authorisation';H=AUTH+'[1]';AD=ROOT+'/additionalDeclarationType[1]';GROUPS=[ROOT+'/additionalDeclarationType']
def in_scope(p):return re.fullmatch(r'Declaration/additionalDeclarationType\[\d+\]',p) is not None
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R723LT']],[c for c in r['field_conditions'] if c['rules']==['R723LT']]
def auth(code='C512',ref='SYN-C512',seq='1',holder='LT-SYN-H'):return node('Authorisation',children=[node('sequenceNumber',text=seq),node('type',text=code),node('referenceNumber',text=ref),node('holderOfAuthorisation',text=holder)])
def fixture(add='A',code='C512'):
 t=document(procedures=('10','10'));at(t,AD)['text']=add
 if code:at(t,H,True).update(auth(code))
 return t
def remove(t,p):
 parent,last=p.rsplit('/',1);tag,num=last[:-1].split('[');par=at(t,parent);par['children'].remove(rows(par,tag)[int(num)-1])
class TestC512AdditionalType(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual([(c['path'],c['status']) for c in cc],[(AD,status)]);self.assertTrue(all(c['source_pages']==[446,447] for c in cc));self.assertEqual(len(ii),errors);return ii,cc
 def test_active_c512_known_c_f_y_allowed(self):
  for raw in ['C','F','Y']:self.check(fixture(raw),'constraint')
 def test_active_c512_other_dated_types_rejected(self):
  for raw in ['A','B','D','E','R','X','Z']:self.check(fixture(raw),'constraint',1)
 def test_u_actual_17cmp_mismatch_pending_not_local_addition(self):
  t=fixture('U');self.check(t,'pending');self.assertTrue(any(i['path']==AD and i.get('kind')!='conditional' for i in self.public(t)['issues']))
 def test_absent_or_other_valid_root_authorisation_inactive(self):
  for code in [None,'C513']:
   for add in ['A','C']:self.check(fixture(add,code),'optional')
 def test_empty_group_missing_type_unknown(self):
  for children in [[],[node('sequenceNumber',text='1')]]:
   t=fixture();at(t,H)['children']=children;self.check(t,'pending')
 def test_blank_invalid_type_not_coerced(self):
  for raw in ['', ' ', 'c512',' C512','C512 ','XXXX']:
   t=fixture();at(t,H+'/type[1]')['text']=raw;self.check(t,'pending');self.assertEqual(at(t,H+'/type[1]')['text'],raw)
 def test_known_witness_unknown_neighbour_and_second_actual_row(self):
  t=fixture();at(t,AUTH+'[2]',True)['children']=[];self.check(t,'constraint',1)
  t=fixture(code='C513');at(t,AUTH+'[2]',True).update(auth(seq='2'));self.check(t,'constraint',1)
  t=fixture(code='C513');at(t,AUTH+'[2]',True)['children']=[];self.check(t,'pending')
 def test_missing_target_pending_with_existing_structure(self):
  t=fixture();remove(t,AD);self.check(t,'pending');self.assertTrue(any(i['path'].startswith('Declaration/additionalDeclarationType') and i.get('kind')!='conditional' for i in self.public(t)['issues']))
 def test_blank_invalid_case_space_target_pending_raw_preserved(self):
  for raw in ['', ' ', 'c', ' C','C ','CC','Q']:
   t=fixture(raw);self.check(t,'pending');self.assertEqual(at(t,AD)['text'],raw)
 def test_inactive_does_not_choose_missing_target_policy(self):
  t=fixture(code=None);remove(t,AD);self.check(t,'optional');self.check(fixture(' ',None),'optional')
 def test_permit_reference_sequence_holder_not_trigger_dependencies(self):
  for p in [H+'/referenceNumber[1]',H+'/sequenceNumber[1]',H+'/holderOfAuthorisation[1]']:
   t=fixture();remove(t,p);self.check(t,'constraint',1)
 def test_item_authorisation_does_not_trigger_root_rule(self):
  t=fixture(code=None);at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]/Authorisation[1]',True).update(auth('C626'));self.check(t,'optional')
 def test_unrelated_declaration_type_and_office_not_dependencies(self):
  t=fixture();at(t,'Declaration/declarationType[1]')['text']='CO';self.check(t,'constraint',1)
  t=fixture('C');at(t,'Declaration/CustomsOfficeOfPresentation[1]/referenceNumber[1]')['text']='AT010000';self.check(t,'constraint')
 def test_classifier_dependency_scope(self):
  ii,cc=self.direct(fixture(code=None),unavailable_lists=['17CMP','412COM']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'optional')
  ii,cc=self.direct(fixture(code='C513'),unavailable_lists=['17CMP']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'optional')
  for missing in ['17CMP','412COM']:
   ii,cc=self.direct(fixture(),unavailable_lists=[missing]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_duplicate_target_type_and_max10_guards_actual_indices(self):
  for p,value,wanted in [(ROOT,node('additionalDeclarationType',text='C'),[AD,ROOT+'/additionalDeclarationType[2]']),(H,node('type',text='C512'),[AD])]:
   t=fixture();at(t,p)['children'].append(value);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],wanted);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
  t=fixture()
  for i in range(2,11):at(t,AUTH+f'[{i}]',True).update(auth(seq=str(i),ref='SYN-'+str(i)))
  ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_bindings_existing_issues_and_two_full_restores(self):
  s=copy.deepcopy(SPEC);next(n for n in s['tree']['children'] if n['tag']=='additionalDeclarationType')['rules']=[];ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  for p in [AD,H+'/type[1]']:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,AD)['text']='C';self.check(t,'constraint');at(t,AD)['text']='A';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
