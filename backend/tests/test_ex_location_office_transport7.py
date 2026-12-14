"""R969 non-R transport OR witness, existing known office comparison only."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import fixture as rfixture,remove,only,other_codes,CON,LOC,OFFICE,REF,AD
BORDER=CON+'/modeOfTransportAtBorder[1]';INLAND=CON+'/inlandModeOfTransport[1]';GROUPS=[LOC]
def in_scope(p):return '/LocationOfGoods[' in p and '/CustomsOffice[' in p and '/referenceNumber[' in p
def fixture(border='7',inland='1',code='LTVR3000',add='A'):
 t=rfixture(add,code)
 for p,raw in [(BORDER,border),(INLAND,inland)]:
  if raw is None:
   parent,seg=p.rsplit('/',1)
   if rows(at(t,parent),seg.split('[')[0]):remove(t,p)
  else:at(t,p,True)['text']=raw
 return t
class TestLocationOfficeTransport7(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),1);self.assertEqual(cc[0]['path'],REF);self.assertEqual(cc[0]['status'],status);self.assertEqual(cc[0]['source_pages'],[482]);self.assertEqual(len(ii),errors);return ii,cc
 def test_border_seven_matching_code_for_known_non_r_types(self):
  for add in ['A','B','C','D','E','F','X','Y','Z']:self.check(fixture(add=add),'constraint')
 def test_inland_seven_is_independent_witness(self):
  for border in ['1','2',None,'Q',' ']:self.check(fixture(border,'7'),'constraint')
 def test_both_sevens_still_one_target_comparison(self):
  self.check(fixture('7','7'),'constraint')
  for code in ['LTPR2000','LTSR1000']:self.check(fixture('7','7',code),'constraint',1)
 def test_other_known_lt_and_foreign_codes_fail_seven_branch(self):
  for code in other_codes():self.check(fixture(code=code),'constraint',1)
 def test_one_witness_survives_absent_blank_invalid_other_mode(self):
  for other in [None,'',' ','Q','6',' 7','7 ','77']:
   self.check(fixture('7',other),'constraint');self.check(fixture(other,'7'),'constraint')
  t=fixture('7','1');at(t,INLAND)['children']=[node('invalid',text='x')];ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
 def test_two_known_non_sevens_and_unknown_terminal_boundary(self):
  for b,i in [('1','2'),(None,'1'),('Q','1'),(None,None),('',' '),(' 7','Q')]:self.check(fixture(b,i),'constraint' if (b,i)==('1','2') else 'pending')
 def test_unknown_additional_type_cannot_enter_transport_else_if(self):
  for add in ['',' ','Q','a',' A','U','V']:self.check(fixture(add=add),'pending')
  t=fixture();remove(t,AD);self.check(t,'pending')
 def test_new_transport_branch_preserves_r_priority_without_465com(self):
  t=fixture('7','7','LTPR2000','R');ii,cc=self.direct(t,unavailable_lists=['465COM']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint');self.assertIn('R turi pirmenybę',cc[0]['reason'])
 def test_known_witness_and_duplicate_other_public_rejection_direct_constraint(self):
  for duplicate in ['inlandModeOfTransport','modeOfTransportAtBorder']:
   t=fixture('7','7','LTPR2000');at(t,CON)['children'].append(node(duplicate,text='1'));ii,cc=self.direct(t);self.assertEqual(len(ii),1);self.assertEqual(cc[0]['status'],'constraint')
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_only_duplicate_sevens_are_not_reliable_witness(self):
  for duplicate,b,i in [('inlandModeOfTransport','1','7'),('modeOfTransportAtBorder','7','1')]:
   t=fixture(b,i);at(t,CON)['children'].append(node(duplicate,text='7'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_existing_issues_guard_witness_per_field_and_parent(self):
  for p,status in [(INLAND,'constraint'),(BORDER,'pending'),(CON,'pending'),(AD,'pending'),(REF,'pending')]:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)
  ii,cc=self.direct(fixture('7','7'),existing_issues=[{'path':BORDER}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
 def test_mode_binding_is_required_only_for_reliable_witness(self):
  for p,other,status in [(INLAND,'1','constraint'),(BORDER,'1','pending'),(BORDER,'7','constraint')]:
   s=copy.deepcopy(SPEC);at(s['tree'],p)['source_page']=132;ii,cc=self.direct(fixture('7',other),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)
 def test_only_necessary_classifiers_gate_active_transport_branch(self):
  for missing,status in [(['17CMP'],'pending'),(['COL'],'pending'),(['465COM'],'pending'),(['snapshot'],'pending'),(['94LT','56','447COM','469COM'],'constraint')]:
   ii,cc=self.direct(fixture(),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)
 def test_absent_empty_or_raw_invalid_office_remains_pending(self):
  for p in [LOC,OFFICE,REF]:
   t=fixture();remove(t,p);self.check(t,'pending')
  for raw in ['', ' ','ltvr3000',' LTVR3000','LTVR3000 ','XXXX0000']:self.check(fixture(code=raw),'pending')
 def test_r654_r655_diagnostics_do_not_become_location_pass(self):
  t=fixture();at(t,LOC+'/qualifierOfIdentification[1]')['text']='Z';self.check(t,'constraint');r=self.public(t);self.assertTrue(any(c['rules']==['R654LT'] and c['path']==OFFICE and c['status']=='prohibited' for c in r['field_conditions']))
  t=fixture();at(t,LOC+'/authorisationNumber[1]',True)['text']='SYN-AUTH';self.check(t,'constraint');self.assertTrue(any(c['rules']==['R655LT'] and c['status']=='pending' for c in self.public(t)['field_conditions']))
 def test_one_condition_two_full_model_and_report_restores(self):
  t=fixture(code='LTPR2000');b=copy.deepcopy(t);r=self.public(t);at(t,REF)['text']='LTVR3000';self.check(t,'constraint');at(t,REF)['text']='LTPR2000';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
