"""R968 root C514 presence only; no MLS validity, rights or converse policy."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ROOT='Declaration';PATH=ROOT+'/Authorisation';H=PATH+'[1]';AD=ROOT+'/additionalDeclarationType[1]';GROUPS=[PATH]
def in_scope(p):return p==PATH
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R968LT']],[c for c in r['field_conditions'] if c['rules']==['R968LT']]
def auth(code='C514',ref='SYN-C514',seq='1',holder='LT-SYN-H'):return node('Authorisation',children=[node('sequenceNumber',text=seq),node('type',text=code),node('referenceNumber',text=ref),node('holderOfAuthorisation',text=holder)])
def fixture(add='Z',code=None):
 t=document(procedures=('10','10'));at(t,AD)['text']=add
 if code:at(t,H,True).update(auth(code))
 return t
def remove(t,p):
 parent,last=p.rsplit('/',1);tag,num=last[:-1].split('[');par=at(t,parent);par['children'].remove(rows(par,tag)[int(num)-1])
class TestC514Authorisation(unittest.TestCase):
 def public(self,t):
  before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,before);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),1);self.assertEqual(cc[0]['path'],PATH);self.assertEqual(cc[0]['status'],status);self.assertEqual(cc[0]['source_pages'],[482]);self.assertEqual(len(ii),errors);return ii,cc
 def test_z_without_c514_requires_one_collection_issue(self):
  for add in ['Z']:self.check(fixture(add),'required',1)
 def test_z_with_c514_satisfies_only_type_presence(self):
  for add in ['Z']:self.check(fixture(add,'C514'),'required')
 def test_other_dated_types_no_converse_prohibition(self):
  for add in ['A','B','C','D','E','F','R','X','Y']:
   self.check(fixture(add),'optional');self.check(fixture(add,'C514'),'optional')
 def test_v_mismatch_pending_separate_from_u(self):
  for raw in ['V','U']:
   for code in [None,'C514']:
    t=fixture(raw,code);self.check(t,'pending');self.assertTrue(any(i['path']==AD and i.get('kind')!='conditional' for i in self.public(t)['issues']))
 def test_valid_other_root_type_does_not_satisfy_c514(self):self.check(fixture('Z','C501'),'required',1)
 def test_item_level_authorisation_not_root_witness(self):
  t=fixture();at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]/Authorisation[1]',True).update(auth('C626'));self.check(t,'required',1)
 def test_empty_or_missing_type_group_unknown(self):
  for complete in [False,True]:
   t=fixture('Z','C514');at(t,H)['children']=[] if not complete else [node('sequenceNumber',text='1')];self.check(t,'pending')
 def test_blank_unlisted_case_and_spaces_not_coerced(self):
  for code in ['', ' ', 'c514', ' C514', 'C514 ', 'XXXX']:
   t=fixture('Z','C514');at(t,H+'/type[1]')['text']=code;self.check(t,'pending');self.assertEqual(at(t,H+'/type[1]')['text'],code)
 def test_missing_blank_invalid_trigger_pending(self):
  t=fixture();remove(t,AD);self.check(t,'pending')
  for raw in ['', ' ', 'c', 'CC', 'Q']:
   t=fixture(raw,'C514');self.check(t,'pending');self.assertEqual(at(t,AD)['text'],raw)
 def test_known_witness_survives_unknown_neighbour_indices(self):
  t=fixture('Z','C514');at(t,PATH+'[2]',True)['children']=[node('sequenceNumber',text='2')];self.check(t,'required')
  t=fixture('Z','C501');at(t,PATH+'[2]',True).update(auth(seq='2'));self.check(t,'required');self.assertEqual(at(t,PATH+'[2]/type[1]')['text'],'C514')
 def test_unknown_neighbour_without_witness_pending(self):
  t=fixture('Z','C501');at(t,PATH+'[2]',True)['children']=[];self.check(t,'pending')
 def test_reference_sequence_holder_not_presence_dependencies(self):
  for p in [H+'/referenceNumber[1]',H+'/sequenceNumber[1]',H+'/holderOfAuthorisation[1]']:
   t=fixture('Z','C514');remove(t,p);self.check(t,'required')
 def test_only_necessary_classifier_dependencies(self):
  for t,missing,wanted,errors in [(fixture(),['412COM'],'required',1),(fixture('A','C514'),['412COM'],'optional',0),(fixture('Z','C514'),['412COM'],'pending',0),(fixture('Z','C514'),['17CMP'],'pending',0)]:
   ii,cc=self.direct(t,unavailable_lists=missing);self.assertEqual(cc[0]['status'],wanted);self.assertEqual(len(ii),errors)
 def test_duplicate_trigger_and_type_public422_direct_pending(self):
  for p,tag,val in [(ROOT,'additionalDeclarationType','F'),(H,'type','C514')]:
   t=fixture('Z','C514');at(t,p)['children'].append(node(tag,text=val));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_max10_binding_change_and_existing_issue_guards(self):
  t=fixture('Z','C514')
  for i in range(2,11):at(t,PATH+f'[{i}]',True).update(auth(seq=str(i),ref='SYN-'+str(i)))
  ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
  s=copy.deepcopy(SPEC);a=next(n for n in s['tree']['children'] if n['tag']=='Authorisation');next(n for n in a['children'] if n['tag']=='type')['source_page']=124;ii,cc=self.direct(fixture('Z','C514'),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture('Z','C514'),existing_issues=[{'path':H+'/type[1]'}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_one_condition_two_full_restores_and_old_flags(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,H,True).update(auth());self.check(t,'required');remove(t,H);self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
