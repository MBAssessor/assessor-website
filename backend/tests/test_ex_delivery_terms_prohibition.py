"""OriginalR745 positive and known-false predicates, raw members and empty-group boundary."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,sqlite3,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import remove
from test_ex_transaction_positive_prohibition import fixture as base,AD,proc,SHIP
DT='Declaration/declarationType[1]';TARGET=SHIP+'/DeliveryTerms[1]'
def in_scope(p):return '/DeliveryTerms[' in p
def fixture(ad='A',dt='EX',requested=('10','10'),terms=True):
 t=base(ad,requested,source=None)
 if dt is None:remove(t,DT)
 else:at(t,DT,True)['text']=dt
 if terms:at(t,TARGET,True)['children']=[node('incotermCode',text='XXX'),node('text',text='SYN terms')]
 elif rows(at(t,SHIP),'DeliveryTerms'):remove(t,TARGET)
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R745LT']],[c for c in r['field_conditions'] if c['rules']==['R745LT']]
class TestDeliveryTermsProhibition(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status='prohibited',errors=1):
  r=self.public(t);ii,cc=only(r);self.assertEqual([c['status'] for c in cc],[status]);self.assertEqual([c['path'] for c in cc],[TARGET]);self.assertEqual(len(ii),errors);self.assertEqual(cc[0]['source_pages'],[454]);return r
 def test_each_simplified_additional_positive(self):
  for ad in ['B','C','E','F']:self.check(fixture(ad))
 def test_CO_and_each_requested_witness_on_each_item(self):
  for i in [1,2]:
   for code in ['76','77']:
    vals=['10','10'];vals[i-1]=code;self.check(fixture(dt='CO',requested=vals))
 def test_AD_witness_independent_unknown_or_sources(self):
  for dt in [None,'',' CO','XX']:
   self.check(fixture('B',dt,('XX',None)))
 def test_CO_witness_independent_other_unknown_item_and_AD(self):self.check(fixture(None,'CO',('XX','76')))
 def test_AND_requires_both_own_known_sources(self):
  for dt in ['EX',None,'','CO ','XX']:
   self.check(fixture(dt=dt,requested=('76','10')),'optional' if dt=='EX' else 'pending',0)
  for raw in [None,'','076','76 ','XX']:self.check(fixture(dt='CO',requested=(raw,'10')),'pending',0)
 def test_known_false_does_not_create_requiredness_and_unknown_stays_pending(self):
  for ad in ['A','D','R','X','Y','Z']:self.check(fixture(ad),'optional',0)
  for ad in [None,'',' B','U']:self.check(fixture(ad),'pending',0)
 def test_absent_group_never_creates_requiredness(self):
  self.check(fixture('B',terms=False),'prohibited',0);self.check(fixture(terms=False),'optional',0)
 def test_empty_or_whitespace_group_usage_pending(self):
  for fields in [[],[node('incotermCode',text='')],[node('text',text=' \t')]]:
   t=fixture('B');at(t,TARGET)['children']=fields;self.check(t,'pending',0)
 def test_nonblank_invalid_contents_used_and_independent_R746(self):
  for code in ['BAD','XXX','FCA']:
   t=fixture('B');at(t,TARGET+'/incotermCode[1]')['text']=code;r=self.check(t)
   self.assertTrue(any(c['rules']==['R746LT'] for c in r['field_conditions']))
 def test_correlations_preserved_without_hiding_own_witness(self):
  t=fixture('A','CO',('76','10'));self.check(t)
  diagnostics=[dict(path=proc(1),rules=['R971LT'],message='Procedūra nesuderinama su deklaracijos tipu ir papildomu tipu (30LT).'),dict(path=proc(1),rules=['R1163LT'],message='Ankstesnė procedūra nesuderinama su šios prekės prašoma procedūra (20LT).')]
  before=copy.deepcopy(diagnostics);ii,cc=self.direct(t,existing_issues=diagnostics);self.assertEqual(diagnostics,before);self.assertEqual(cc[0]['status'],'prohibited');self.assertEqual(len(ii),1)
 def test_duplicate_sources_direct_guard_and_public422(self):
  for path,tag,raw in [('Declaration','additionalDeclarationType','B'),('Declaration','declarationType','CO'),(SHIP+'/GoodsItem[1]/Procedure[1]','requestedProcedure','76')]:
   t=fixture(dt='CO',requested=('76','10')) if tag=='declarationType' else fixture()
   at(t,path)['children'].append(node(tag,text=raw));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending'])
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_group_child_or_grouptext_ambiguous(self):
  for mode in ['duplicate','child','text','unknown']:
   t=fixture('B');g=at(t,TARGET)
   if mode=='duplicate':at(t,SHIP)['children'].append(copy.deepcopy(g))
   elif mode=='child':g['children'][0]['children']=[node('unknown',text='x')]
   elif mode=='text':g['text']='x'
   else:g['children'].append(node('unknown',text='x'))
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_missing_list_only_blocks_its_branch(self):
  for missing in ['426COM','446COM']:self.assertEqual(self.direct(fixture('B'),unavailable_lists=[missing])[1][0]['status'],'prohibited')
  self.assertEqual(self.direct(fixture(dt='CO',requested=('76','XX')),unavailable_lists=['17CMP'])[1][0]['status'],'prohibited')
  for missing in ['426COM','446COM']:self.assertEqual(self.direct(fixture(dt='CO',requested=('76','10')),unavailable_lists=[missing])[1][0]['status'],'pending')
 def test_snapshot_failure_pending(self):
  def fail_only_new(ids,day):
   if ids=={'17CMP','426COM','446COM'}:raise sqlite3.OperationalError('synthetic unavailable')
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',side_effect=fail_only_new):self.assertEqual(self.direct(fixture('B'))[1][0]['status'],'pending')
 def test_binding_changes_disable_only_new_rule(self):
  for path,key,val in [('Declaration/GoodsShipment/DeliveryTerms','max',2),('Declaration/declarationType','codelist','17CMP'),('Declaration/GoodsShipment/GoodsItem/Procedure/requestedProcedure','source_page',141)]:
   spec=copy.deepcopy(SPEC);n=spec['tree']
   for tag in path.split('/')[1:]:n=next(c for c in n['children'] if c['tag']==tag)
   n[key]=val;ii,cc=self.direct(fixture('B') if 'DeliveryTerms' in path else fixture(dt='CO',requested=('76','10')),spec);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_mutation_and_two_exact_restores(self):
  t=fixture();before=copy.deepcopy(t);r0=self.check(t,'optional',0);at(t,AD)['text']='B';self.check(t);t=copy.deepcopy(before);self.assertEqual(self.public(t),r0);at(t,AD)['text']='B';self.check(t);t=copy.deepcopy(before);self.assertEqual(self.public(t),r0)
