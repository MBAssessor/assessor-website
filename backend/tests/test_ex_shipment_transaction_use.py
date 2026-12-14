"""Full original R736 common shipment-use conclusion; exact known7CMP only."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,sqlite3,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_transaction_positive_prohibition import fixture,only,SHIP,SOURCE,target,AD,proc,SPEC
from test_ex_address_postcode_conditions import at
from test_ex_location_office_r import remove
from test_ex_location_identification import node
def in_scope(path):return '/GoodsItem[' in path and '/natureOfTransaction[' in path
class TestShipmentTransactionUse(unittest.TestCase):
 def public(self,t):
  old=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,old);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  old=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,old);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,statuses,errors=()):
  ii,cc=only(self.public(t));self.assertEqual([c['status'] for c in cc],statuses);self.assertEqual([i['path'] for i in ii],[target(i) for i in errors]);self.assertEqual([c['path'] for c in cc],[target(i) for i in range(len(statuses))]);self.assertTrue(all(c['source_pages']==[450,451] for c in cc));return ii,cc
 def test_one_and_two_character_codes_are_exact_valid_sources(self):
  for raw in ['1','11','21','99']:self.check(fixture(source=raw),['pending','prohibited','prohibited'],(1,2))
 def test_all29_current_source_codes_activate_only_item_prohibition(self):
  codes,missing=dated_lists({'7CMP'},__import__('datetime').date.today().isoformat());self.assertEqual(missing,[]);self.assertEqual(len(codes['7CMP']),29)
  for raw in sorted(codes['7CMP']):self.check(fixture(source=raw),['pending','prohibited','prohibited'],(1,2))
 def test_absent_empty_whitespace_unknown_and_nonexact_source_pending(self):
  for raw in [None,'',' ','\t','\u00a0','00','01','+1','1 ',' 1','1.0','111']:self.check(fixture(source=raw),['pending']*3)
 def test_unknown_ad_and_procedure_or_values_do_not_negate_known_shipment(self):self.check(fixture(None,('XX',None),('XX',None)),['pending','prohibited','prohibited'],(1,2))
 def test_only7CMP_dependency_required_for_shipment_witness(self):
  for missing in [['17CMP','445COM','446COM'],['COL','514COM','419COM','94LT','56','520COM']]:
   ii,cc=self.direct(fixture(),unavailable_lists=missing);self.assertEqual([c['status'] for c in cc],['pending','prohibited','prohibited']);self.assertEqual(len(ii),2)
  for missing in [['7CMP'],['snapshot']]:
   ii,cc=self.direct(fixture(),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_snapshot_failure_of7CMP_does_not_invent_known_source(self):
  def lookup(ids,day):
   if ids=={'7CMP'}:raise sqlite3.OperationalError('synthetic unavailable7CMP')
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',lookup):
   ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_absent_targets_unused_and_present_empty_targets_pending(self):
  self.check(fixture(items=(None,'21')),['pending','prohibited','prohibited'],(2,))
  for raw in ['',' ','\t','\u00a0']:self.check(fixture(items=(raw,'21')),['pending','pending','prohibited'],(2,))
 def test_nonblank_invalid_target_used_and_format_diagnostics_separate(self):
  for raw in ['00','01','+1','1.0','111','11 ']:
   t=fixture(items=(raw,'21'));self.check(t,['pending','prohibited','prohibited'],(1,2));self.assertEqual(at(t,target(1))['text'],raw)
   if raw!='11 ':self.assertTrue(any(i['path']==target(1) and i.get('kind')!='conditional' for i in self.public(t)['issues']))
 def test_duplicate_source_not_witness_and_public_structure422(self):
  t=fixture();at(t,SHIP)['children'].append(node('natureOfTransaction',text='11'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_invalid_own_source_or_group_evidence_pending(self):
  for p in [SOURCE,SHIP,'Declaration/GoodsShipment','Declaration']:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_duplicate_target_ambiguous_item_only_and_other_item_prohibited(self):
  t=fixture();at(t,SHIP+'/GoodsItem[1]')['children'].append(node('natureOfTransaction',text='11'));ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],['pending','pending','pending','prohibited']);self.assertEqual([i['path'] for i in ii],[target(2)])
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_singleton_and_third_item_actual_indices_without_r737_policy(self):
  t=fixture();remove(t,SHIP+'/GoodsItem[2]');self.check(t,['pending','prohibited'],(1,));self.assertTrue(all(c['status']=='pending' for c in self.public(t)['field_conditions'] if c['rules']==['R737LT']))
  t=fixture(items=('11','21','99'));at(t,SHIP+'/GoodsItem[3]/goodsItemNumber[1]',True)['text']='20';self.check(t,['pending','prohibited','prohibited','prohibited'],(1,2,3))
 def test_full_formula_and_direct_field_binding_required(self):
  for path,key,value in [(SOURCE,'source_page',130),(SOURCE,'facets',{'base':'integer','totalDigits':'2'}),(target(1),'rules',[]),(SHIP,'max',2)]:
   s=copy.deepcopy(SPEC);at(s['tree'],path)[key]=value;ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  s=copy.deepcopy(SPEC);s['rules']['R736LT']=s['rules']['R736LT'].replace('(on any item)','(unconfirmed)');ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_existing_positive_witness_retained_despite_bad_shipment_dependency(self):
  for raw in [None,'',' ','00','1.0']:
   t=fixture('B',source=raw);ii,cc=self.direct(t,unavailable_lists=['7CMP']);self.assertEqual([c['status'] for c in cc],['pending' if raw in ['', ' '] else 'prohibited','prohibited','prohibited']);self.assertEqual(len(ii),2+int(raw is not None and bool(raw.strip())))
 def test_r737_diagnostics_and_one_r736_condition_per_target_preserved(self):
  t=fixture(source=None,items=('11','11'));r=self.public(t);at(t,SOURCE,True)['text']='1';after=self.public(t);self.check(t,['pending','prohibited','prohibited'],(1,2));self.assertEqual([c for c in r['field_conditions'] if c['rules']==['R737LT']],[c for c in after['field_conditions'] if c['rules']==['R737LT']]);self.assertEqual([i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R737LT']],[i for i in after['issues'] if i.get('kind')=='conditional' and i['rules']==['R737LT']]);self.assertEqual(len({c['path'] for c in only(after)[1]}),3)
 def test_one_source_change_restores_whole_model_and_report_twice(self):
  t=fixture(source='1');old=copy.deepcopy(t);r=self.public(t);at(t,SOURCE)['text']='00';self.check(t,['pending']*3);at(t,SOURCE)['text']='1';self.assertEqual(t,old);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
