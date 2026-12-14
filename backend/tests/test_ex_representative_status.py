"""Direct R972 p.128/483 status restriction, not EORI or representation rights."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
REP='Declaration/Representative[1]';STATUS=REP+'/status[1]';OFFICE='Declaration/CustomsOfficeOfPresentation[1]';REFERENCE=OFFICE+'/referenceNumber[1]';GROUPS=[STATUS]
def in_scope(p):return p.startswith('Declaration/Representative[') and '/status[' in p
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R972LT']],[c for c in r['field_conditions'] if c['rules']==['R972LT']]
def fixture(status='2',office='LTVC0100'):
 t=document(offices=(office,'LTKA1000'));at(t,REP,True)['children']=[node('identificationNumber',text='LT1'),node('status',text=status)];return t
def remove(t,p):
 parent,tag=p.rsplit('/',1);tag=tag.split('[')[0];n=at(t,parent);n['children']=[c for c in n['children'] if c['tag']!=tag]
class TestRepresentativeStatus(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,cov=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status='constraint',errors=0):
  ii,cc=only(self.public(t));self.assertEqual([(c['path'],c['status']) for c in cc],[(STATUS,status)]);self.assertEqual(len(ii),errors);self.assertTrue(all(c['source_pages']==[483] for c in cc));return ii,cc
 def test_lithuanian_office_direct_and_indirect_allowed(self):
  for code in ['2','3']:self.check(fixture(code))
 def test_foreign_office_only_direct_allowed(self):
  self.check(fixture('2','AT010000'));self.check(fixture('3','AT010000'),errors=1)
 def test_classifier_valid_one_rejected_in_both_branches(self):
  for office in ['LTVC0100','AT010000']:self.check(fixture('1',office),errors=1)
 def test_missing_office_or_reference_node_explicit_else(self):
  for p in [OFFICE,REFERENCE]:
   t=fixture('3');remove(t,p);self.check(t)
 def test_blank_or_invalid_office_not_false_absence(self):
  for raw in ['', ' ', 'ltvc0100','ZZZZ9999','AT1',' LTVC0100','AT010000 ']:self.check(fixture('3',raw),'pending')
 def test_classifier_unavailability_is_dependency_specific(self):
  t=fixture('2');ii,cc=self.direct(t,unavailable_lists=['COL']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  remove(t,OFFICE);ii,cc=self.direct(t,unavailable_lists=['COL']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
  ii,cc=self.direct(t,unavailable_lists=['450COM']);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with patch('app.services.ex_conditional_validation.dated_lists',return_value=({},['450COM','COL'])):
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_missing_blank_invalid_status_stays_pending(self):
  t=fixture();remove(t,STATUS);self.check(t,'pending')
  for raw in ['', ' ', '4', '22', 'x']:self.check(fixture(raw),'pending')
 def test_raw_status_not_trimmed_or_coerced(self):
  for raw in [' 2','2 ','02','+2','２','٣']:
   t=fixture(raw);self.check(t,'pending');self.assertEqual(at(t,STATUS)['text'],raw)
 def test_absent_representative_does_not_require_status(self):
  t=document();ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(cc,[])
 def test_status_constraint_independent_of_eori_and_group_use(self):
  for identifier in ['', 'bad', 'LT1']:
   t=fixture();at(t,REP+'/identificationNumber[1]')['text']=identifier;self.check(t)
  t=fixture();remove(t,REP+'/identificationNumber[1]');r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint');self.assertTrue(all(c['status']=='pending' for c in r['field_conditions'] if c['rules']==['R1168LT']))
 def test_duplicate_representatives_keep_actual_indices_pending(self):
  t=fixture();t['children'].append(copy.deepcopy(at(t,REP)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],[STATUS,'Declaration/Representative[2]/status[1]']);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_status_keeps_both_raw_indices_pending(self):
  t=fixture();at(t,REP)['children'].append(node('status',text='3'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],[STATUS,REP+'/status[2]']);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_office_or_reference_never_chooses_first(self):
  for p,v in [('Declaration',copy.deepcopy(at(fixture(),OFFICE))),(OFFICE,node('referenceNumber',text='AT010000'))]:
   t=fixture('3');at(t,p)['children'].append(v);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_unpinned_status_or_office_binding_pending(self):
  for path,key,val in [('Representative/status','source_page',129),('Representative/status','codelist','94'),('Representative/status','rules',[]),('CustomsOfficeOfPresentation/referenceNumber','source_page',128)]:
   s=copy.deepcopy(SPEC);n=s['tree']
   for tag in path.split('/'):n=next(c for c in n['children'] if c['tag']==tag)
   n[key]=val;ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_existing_dependency_issues_block_only_their_paths(self):
  for path in [STATUS,REFERENCE]:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':path}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(),existing_issues=[{'path':REP+'/identificationNumber[1]'}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
 def test_foreign_status_change_and_two_exact_restores(self):
  t=fixture('2','AT010000');b=copy.deepcopy(t);r=self.public(t);at(t,STATUS)['text']='3';self.check(t,errors=1);at(t,STATUS)['text']='2';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
