"""R675's two direct raw XML string values; no MPR identity or BAP rights claim."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect,profile
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
DECL='Declaration/Declarant[1]';REP='Declaration/Representative[1]';DID=DECL+'/identificationNumber[1]';RID=REP+'/identificationNumber[1]';GROUPS=[RID]
def in_scope(p):return p.startswith('Declaration/Representative[') and '/identificationNumber[' in p
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R675LT']],[c for c in r['field_conditions'] if c['rules']==['R675LT']]
def fixture(declarant='LT-SYN-A',representative='LT-SYN-B'):
 t=document();at(t,DID)['text']=declarant;at(t,REP,True)['children']=[node('identificationNumber',text=representative),node('status',text='2')];return t
def remove(t,p):
 parent,tag=p.rsplit('/',1);tag=tag.split('[')[0];n=at(t,parent);n['children']=[c for c in n['children'] if c['tag']!=tag]
class TestRepresentativeDeclarantIdentifiers(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,cov=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status='constraint',errors=0):
  ii,cc=only(self.public(t));self.assertEqual([(c['path'],c['status']) for c in cc],[(RID,status)]);self.assertEqual(len(ii),errors);self.assertTrue(all(c['source_pages']==[441] for c in cc));return ii,cc
 def test_different_complete_raw_values_have_no_exact_match(self):self.check(fixture())
 def test_identical_raw_values_rejected_for_both_statuses(self):
  for status in ['2','3']:
   t=fixture('LT-SYN-A','LT-SYN-A');at(t,REP+'/status[1]')['text']=status;self.check(t,errors=1)
 def test_inherited_short_and_long_syntactic_identifiers_compared(self):
  for value in ['LT!','LT'+'S'*15]:self.check(fixture(value,value),errors=1)
 def test_missing_or_blank_identifiers_unknown_each_side(self):
  for path in [DID,RID]:
   t=fixture();remove(t,path);self.check(t,'pending')
   for raw in ['', ' ', '\t']:
    t=fixture();at(t,path)['text']=raw;self.check(t,'pending')
 def test_invalid_identifier_dependency_never_false_difference(self):
  for path in [DID,RID]:
   for raw in ['LT','lt-SYN','L1-SYN','LT-SYN A','LT'+'S'*16,'LTŽ']:
    t=fixture();at(t,path)['text']=raw;self.check(t,'pending')
 def test_raw_strings_not_trimmed_or_case_folded_no_external_verdict(self):
  t=fixture('LT-SYN-A','LT-syn-a');self.check(t);self.assertEqual(at(t,RID)['text'],'LT-syn-a')
  for raw in [' LT-SYN-A','LT-SYN-A ']:
   t=fixture('LT-SYN-A',raw);self.check(t,'pending');self.assertEqual(at(t,RID)['text'],raw)
 def test_absent_representative_does_not_create_identifier_requirement(self):
  t=fixture();remove(t,REP);ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(cc,[])
 def test_missing_declarant_parent_stays_pending(self):
  t=fixture();remove(t,DECL);self.check(t,'pending')
 def test_duplicate_representatives_keep_indices_pending_public422(self):
  t=fixture();t['children'].append(copy.deepcopy(at(t,REP)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],[RID,'Declaration/Representative[2]/identificationNumber[1]']);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_declarants_do_not_choose_first(self):
  t=fixture();t['children'].append(copy.deepcopy(at(t,DECL)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_identifier_leaves_pending_and_real_indices(self):
  for parent in [DECL,REP]:
   t=fixture();at(t,parent)['children'].append(node('identificationNumber',text='LT-SYN-C'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertEqual([c['path'] for c in cc],[RID,REP+'/identificationNumber[2]'] if parent==REP else [RID])
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_unpinned_direct_field_bindings_pending(self):
  for path,key,val in [('Declarant/identificationNumber','source_page',128),('Representative/identificationNumber','source_page',127),('Representative/identificationNumber','rules',['R590LT']),('Declarant/identificationNumber','facets',{'base':'token','maxLength':'17','pattern':['[A-Z]{2}[!-~]{1,15}']})]:
   s=copy.deepcopy(SPEC);n=s['tree']
   for tag in path.split('/'):n=next(c for c in n['children'] if c['tag']==tag)
   n[key]=val;ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_existing_dependency_issues_only_block_identifiers(self):
  for path in [DID,RID]:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':path}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(),existing_issues=[{'path':REP+'/status[1]'}],unavailable_lists=['snapshot']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
 def test_identifier_comparison_does_not_decide_partial_group_use(self):
  t=fixture('LT-SYN-A','LT-SYN-A');remove(t,REP+'/status[1]');r=self.public(t);ii,cc=only(r);self.assertEqual(len(ii),1);self.assertEqual(cc[0]['status'],'constraint');self.assertTrue(all(c['status']=='pending' for c in r['field_conditions'] if c['rules']==['R1168LT']))
 def test_import_message_exceptions_not_inherited_by_ie515(self):
  t=fixture('LT-SYN-A','LT-SYN-A');at(t,REP+'/status[1]')['text']='3';at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]/AdditionalProcedure[1]/additionalProcedure[1]',True)['text']='F48';self.check(t,errors=1)
  ii,cc,_=validate_conditions(profile('ex-ie615-3.10'),t);self.assertEqual(ii,[]);self.assertEqual(cc,[])
 def test_one_identifier_change_and_two_exact_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,RID)['text']=at(t,DID)['text'];self.check(t,errors=1);at(t,RID)['text']='LT-SYN-B';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
