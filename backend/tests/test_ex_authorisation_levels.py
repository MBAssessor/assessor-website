"""R614 explicit type/reference pair, not MLS permit validity or holder rights."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ROOT='Declaration';SHIP=ROOT+'/GoodsShipment[1]';I1=SHIP+'/GoodsItem[1]';I2=SHIP+'/GoodsItem[2]';H=ROOT+'/Authorisation[1]';A=I1+'/Authorisation[1]';B=I2+'/Authorisation[1]';GROUPS=[A,B]
def in_scope(p):return re.fullmatch(r'Declaration/GoodsShipment\[\d+\]/GoodsItem\[\d+\]/Authorisation\[\d+\]/referenceNumber\[1\]',p) is not None
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R614LT']],[c for c in r['field_conditions'] if c['rules']==['R614LT']]
def auth(code='C626',ref='SYN-A',seq='1',holder='LT-SYN-H'):return node('Authorisation',children=[node('sequenceNumber',text=seq),node('type',text=code),node('referenceNumber',text=ref),node('holderOfAuthorisation',text=holder)])
def fixture(header=False,first=True,second=False):
 t=document(procedures=('10','10'))
 for p,yes in [(H,header),(A,first),(B,second)]:
  if yes:at(t,p,True).update(auth())
 return t
def remove(t,p):
 parent,last=p.rsplit('/',1);tag,num=re.fullmatch(r'(\w+)\[(\d+)\]',last).groups();n=at(t,parent);n['children'].remove(rows(n,tag)[int(num)-1])
class TestAuthorisationLevels(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,cov=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,wanted,errors=()):
  ii,cc=only(self.public(t));self.assertEqual({c['path']:c['status'] for c in cc},{p+'/referenceNumber[1]':z for p,z in wanted.items()});self.assertEqual([i['path'] for i in ii],[p+'/referenceNumber[1]' for p in errors]);self.assertTrue(all(c['source_pages']==[431] for c in cc));return ii,cc
 def test_declaration_and_one_item_exact_pair_rejected(self):self.check(fixture(header=True),{A:'constraint'},[A])
 def test_same_pair_on_both_items_requires_declaration_level(self):self.check(fixture(second=True),{A:'constraint',B:'constraint'},[A,B])
 def test_pair_on_only_one_of_two_items_not_shared(self):self.check(fixture(),{A:'constraint'})
 def test_type_and_reference_both_define_identity(self):
  for field,val in [('type','C627'),('referenceNumber','SYN-B')]:
   t=fixture(header=True);at(t,H+'/'+field+'[1]')['text']=val;self.check(t,{A:'constraint'})
 def test_sequence_and_holder_are_not_identity_parts(self):
  t=fixture(header=True);at(t,A+'/sequenceNumber[1]')['text']='9';at(t,A+'/holderOfAuthorisation[1]')['text']='LT-SYN-X';self.check(t,{A:'constraint'},[A])
 def test_reference_spaces_and_case_remain_raw(self):
  for ref in [' SYN-A','SYN-A ','syn-a']:
   t=fixture(header=True);at(t,A+'/referenceNumber[1]')['text']=ref;self.check(t,{A:'constraint'});self.assertEqual(at(t,A+'/referenceNumber[1]')['text'],ref)
 def test_empty_partial_rows_are_unknown_not_equal_or_used_policy(self):
  for path in [H,A]:
   t=fixture(header=True);at(t,path)['children']=[];self.check(t,{A:'pending'})
  t=fixture();at(t,B,True)['children']=[];self.check(t,{A:'pending',B:'pending'})
 def test_code_lists_are_level_specific(self):
  t=fixture(header=True);at(t,H+'/type[1]')['text']='C501';self.check(t,{A:'constraint'})
  t=fixture();at(t,A+'/type[1]')['text']='C501';self.check(t,{A:'pending'})
  t=fixture(header=True);at(t,H+'/type[1]')['text']='XXXX';self.check(t,{A:'pending'})
 def test_missing_blank_invalid_key_dependencies_pending(self):
  for path in [H+'/type[1]',H+'/referenceNumber[1]',A+'/type[1]',A+'/referenceNumber[1]']:
   t=fixture(header=True);remove(t,path);self.check(t,{A:'pending'})
  for ref in ['', ' ', 'Ž', 'S'*36]:
   t=fixture();at(t,A+'/referenceNumber[1]')['text']=ref;self.check(t,{A:'pending'})
 def test_classifier_unavailability_only_blocks_dependent_clause(self):
  ii,cc=self.direct(fixture(),unavailable_lists=['412COM']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
  ii,cc=self.direct(fixture(header=True),unavailable_lists=['412COM']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(header=True,second=True),unavailable_lists=['412COM']);self.assertEqual(len(ii),2);self.assertTrue(all(c['status']=='constraint' for c in cc))
  ii,cc=self.direct(fixture(),unavailable_lists=['486COM']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_known_violation_witness_survives_unknown_neighbour(self):
  t=fixture(header=True);at(t,ROOT+'/Authorisation[2]',True)['children']=[];self.check(t,{A:'constraint'},[A])
  t=fixture(second=True);at(t,I2+'/Authorisation[2]',True)['children']=[];self.check(t,{A:'constraint',B:'constraint',I2+'/Authorisation[2]':'pending'},[A,B])
 def test_duplicate_key_leaf_unknown_direct_original_public422(self):
  for tag in ['type','referenceNumber']:
   t=fixture(header=True);at(t,A)['children'].append(node(tag,text='C627' if tag=='type' else 'SYN-B'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_max10_authorisation_guard_keeps_actual_row_indices(self):
  t=fixture()
  for i in range(2,11):at(t,I1+f'/Authorisation[{i}]',True).update(auth(ref='SYN-'+str(i),seq=str(i)))
  ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),10);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertTrue(cc[-1]['path'].endswith('/Authorisation[10]/referenceNumber[1]'))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_shipment_scope_not_mixed(self):
  t=fixture(second=True);t['children'].append(copy.deepcopy(at(t,SHIP)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_unpinned_binding_and_existing_key_issue_pending(self):
  s=copy.deepcopy(SPEC);n=s['tree']
  for tag in ['GoodsShipment','GoodsItem','Authorisation','referenceNumber']:n=next(c for c in n['children'] if c['tag']==tag)
  n['source_page']=145;ii,cc=self.direct(fixture(header=True),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(header=True),existing_issues=[{'path':H+'/referenceNumber[1]'}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_singleton_all_item_boundary_pending_but_level_overlap_proven_and_restores(self):
  t=fixture();remove(t,I2);self.check(t,{A:'pending'});at(t,H,True).update(auth());self.check(t,{A:'constraint'},[A])
  b=fixture();r=self.public(b);t=copy.deepcopy(b);at(t,H,True).update(auth());self.check(t,{A:'constraint'},[A]);remove(t,H);self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
