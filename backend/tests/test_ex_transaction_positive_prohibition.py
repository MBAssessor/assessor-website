"""Full originalR736 common positive OR only; no TP/ELSE/use-policy choices."""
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
from test_ex_common_item_transaction import fixture as transaction_fixture,SHIP,SOURCE,target as itemtarget
AD='Declaration/additionalDeclarationType[1]'
def target(i=0):return SOURCE if i==0 else itemtarget(i)
def proc(i,tag='requestedProcedure'):return SHIP+f'/GoodsItem[{i}]/Procedure[1]/'+tag+'[1]'
def in_scope(path):return '/natureOfTransaction[' in path
def fixture(adt='A',requested=('10','10'),previous=('00','00'),source='1',items=('11','21')):
 t=transaction_fixture(source,items)
 for p,v in [(AD,adt)]+[(proc(i,tag),v) for tag,vals in [('requestedProcedure',requested),('previousProcedure',previous)] for i,v in enumerate(vals,1)]:
  if v is None:remove(t,p)
  else:at(t,p,True)['text']=v
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R736LT']],[c for c in r['field_conditions'] if c['rules']==['R736LT']]
class TestTransactionPositiveProhibition(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,statuses,errors=()):
  ii,cc=only(self.public(t));self.assertEqual([c['status'] for c in cc],statuses);self.assertEqual([c['path'] for c in cc],[target(i) for i in range(len(statuses))]);self.assertEqual([i['path'] for i in ii],[target(i) for i in errors]);self.assertTrue(all(c['source_pages']==[450,451] for c in cc));return ii,cc
 def test_each_positive_additional_type_prohibits_both_levels(self):
  for ad in ['B','C','E','F']:self.check(fixture(ad),['prohibited']*3,(0,1,2))
 def test_requested_positive_each_actual_item_and_code(self):
  for i in [1,2]:
   for code in ['76','77']:
    vals=['10','10'];vals[i-1]=code;t=fixture(requested=vals);self.check(t,['prohibited']*3,(0,1,2))
    r=self.public(t);self.assertTrue(any(x['path']==proc(i) and x['rules']==['R971LT'] for x in r['issues']))
 def test_previous_positive_each_actual_item_and_code(self):
  for i in [1,2]:
   for code in ['76','77']:
    vals=['00','00'];vals[i-1]=code;self.check(fixture(previous=vals),['prohibited']*3,(0,1,2))
 def test_other_item_positive_propagates_to_all_target_leaves(self):self.check(fixture(previous=('00','77'),items=(None,'11')),['prohibited']*3,(0,2))
 def test_known_requested_witness_survives_other_unknown_or_values(self):self.check(fixture(None,('76','XX'),('XX',None)),['prohibited']*3,(0,1,2))
 def test_additional_witness_survives_missing_or_ambiguous_procedure_sources(self):
  for mode in ['missing','duplicate']:
   t=fixture('B');g=at(t,SHIP+'/GoodsItem[1]');p=at(t,SHIP+'/GoodsItem[1]/Procedure[1]')
   if mode=='missing':g['children'].remove(p)
   else:g['children'].append(copy.deepcopy(p))
   ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],['prohibited']*3);self.assertEqual(len(ii),3)
 def test_no_clear_positive_never_activates_date_else_or_requiredness(self):
  for ad in ['A','R','D','Z',None,'',' B','V']:self.check(fixture(ad,source=None),['pending']*3)
  for raw in [None,'','076','+76','76 ','XX']:self.check(fixture(requested=(raw,'10'),previous=('00',raw),source=None),['pending']*3)
 def test_absent_and_present_empty_target_usage_are_distinct(self):
  self.check(fixture('B',source=None,items=(None,'11')),['prohibited']*3,(2,))
  for raw in ['',' ','\t','\u00a0']:self.check(fixture('B',source=raw,items=('11',raw)),['pending','prohibited','pending'],(1,))
 def test_invalid_nonblank_target_is_used_with_separate_format_diagnostics(self):
  for raw in ['00','1.0','+1','01','11 ']:
   t=fixture('B',items=(raw,'21'));self.check(t,['prohibited']*3,(0,1,2));self.assertEqual(at(t,target(1))['text'],raw)
 def test_duplicate_positive_source_is_not_witness_public422(self):
  for path,tag,value in [('Declaration','additionalDeclarationType','B'),(SHIP+'/GoodsItem[1]/Procedure[1]','requestedProcedure','76')]:
   t=fixture(source=None);at(t,path)['children'].append(node(tag,text=value));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_or_ambiguous_target_pending_without_hiding_other_target(self):
  t=fixture('B');at(t,SHIP+'/GoodsItem[1]')['children'].append(node('natureOfTransaction',text='11'));ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],['prohibited','pending','pending','prohibited']);self.assertEqual([i['path'] for i in ii],[target(0),target(2)])
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_only_dependency_for_each_positive_or_witness_required(self):
  for t,missing in [(fixture('B'),['445COM','446COM','7CMP']), (fixture(requested=('76','10')),['17CMP','445COM','7CMP']), (fixture(previous=('00','77')),['17CMP','446COM','7CMP'])]:
   ii,cc=self.direct(t,unavailable_lists=missing);self.assertEqual(len(ii),3);self.assertTrue(all(c['status']=='prohibited' for c in cc))
  ii,cc=self.direct(fixture('B'),unavailable_lists=['snapshot']);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  def lookup(ids,day):
   if ids=={'17CMP','445COM','446COM'}:raise sqlite3.OperationalError('synthetic unavailable witnesses')
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',lookup):
   ii,cc=self.direct(fixture('B',source=None));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
   ii,cc=self.direct(fixture('B'));self.assertEqual([i['path'] for i in ii],[target(1),target(2)]);self.assertEqual([c['status'] for c in cc],['pending','prohibited','prohibited'])
 def test_exact_binding_and_full_both_date_formula_required(self):
  for path,key,value in [(SOURCE,'source_page',130),(target(1),'facets',{'base':'integer','totalDigits':'2'}),(target(1),'rules',[]),(SHIP,'max',2),(SHIP+'/GoodsItem[1]/Procedure[1]','max',2)]:
   s=copy.deepcopy(SPEC);at(s['tree'],path)[key]=value;ii,cc=self.direct(fixture('B'),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  s=copy.deepcopy(SPEC);s['rules']['R736LT']='only one unrelated branch';ii,cc=self.direct(fixture('B'),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_invalid_one_source_does_not_hide_other_known_witness_or_target_use(self):
  for t,p in [(fixture('B'),proc(1)),(fixture(requested=('76','10')),AD),(fixture(previous=('00','77')),proc(1)),(fixture('B'),target(1))]:
   ii,cc=self.direct(t,existing_issues=[{'path':p}]);self.assertEqual(len(ii),3);self.assertTrue(all(c['status']=='prohibited' for c in cc))
 def test_r737_neighbour_and_actual_indices_preserved(self):
  t=fixture(items=('11','11'));before=self.public(t);at(t,AD)['text']='B';at(t,SHIP+'/GoodsItem[2]/goodsItemNumber[1]')['text']='20';after=self.public(t);self.check(t,['prohibited']*3,(0,1,2))
  for key in ['issues','field_conditions']:self.assertEqual([x for x in before[key] if x.get('rules')==['R737LT']],[x for x in after[key] if x.get('rules')==['R737LT']])
 def test_one_condition_whole_model_response_restored_twice(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,AD)['text']='B';self.check(t,['prohibited']*3,(0,1,2));at(t,AD)['text']='A';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
