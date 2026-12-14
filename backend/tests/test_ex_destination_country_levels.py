"""R740p452453 common populated-shipment prohibition; no date/ELSE/blank policy."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,sqlite3,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_reference_target_conditions import sample
from test_ex_location_identification import node
from test_ex_location_office_r import remove
SHIP='Declaration/GoodsShipment[1]';SOURCE=SHIP+'/countryOfDestination[1]';GROUPS=[SHIP]
def target(i=1,ship=1):return f'Declaration/GoodsShipment[{ship}]/GoodsItem[{i}]/countryOfDestination[1]'
def in_scope(p):return '/GoodsItem[' in p and '/countryOfDestination[' in p
def fixture(source='LT',items=(None,None)):
 t=sample(tuple(str(i+1) for i in range(len(items))));g=at(t,SHIP);g['children']=[c for c in g['children'] if c['tag']!='countryOfDestination']
 if source is not None:g['children'].append(node('countryOfDestination',text=source))
 for n,value in zip(rows(g,'GoodsItem'),items):
  n['children']=[c for c in n['children'] if c['tag']!='countryOfDestination']
  if value is not None:n['children'].append(node('countryOfDestination',text=value))
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R740LT']],[c for c in r['field_conditions'] if c['rules']==['R740LT']]
class TestDestinationCountryLevels(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,statuses,errors=()):
  ii,cc=only(self.public(t));self.assertEqual([c['status'] for c in cc],statuses);self.assertEqual([c['path'] for c in cc],[target(i+1) for i in range(len(statuses))]);self.assertEqual([c['path'] for c in ii],[target(i) for i in errors]);self.assertTrue(all(c['source_pages']==[452,453] for c in cc));return ii,cc
 def test_known_shipment_and_absent_item_fields_prohibited_without_error(self):self.check(fixture(),['prohibited','prohibited'])
 def test_every_item_same_or_different_country_used_is_violation(self):
  for source in ['LT','DE']:self.check(fixture(source,('LT','DE')),['prohibited','prohibited'],(1,2))
 def test_each_item_independent_absent_used_and_empty(self):self.check(fixture(items=('DE',None,'')),['prohibited','prohibited','pending'],(1,))
 def test_source_missing_blank_invalid_raw_does_not_select_else(self):
  for raw in [None,'',' ','\t','LT ',' LT','lt','ZZ','L','LTT']:self.check(fixture(raw,('LT','DE')),['pending','pending'])
 def test_missing_shipment_or_items_no_created_group_or_required_country(self):
  for p in [SHIP,SHIP+'/GoodsItem[1]']:
   t=fixture(items=('LT',));remove(t,p);self.check(t,['pending']);r=self.public(t);self.assertTrue(any(i.get('kind')!='conditional' and i['path'].endswith('GoodsShipment' if p==SHIP else 'GoodsItem') for i in r['issues']))
 def test_duplicate_source_values_pending_and_public_structural422(self):
  t=fixture(items=('LT','DE'));at(t,SHIP)['children'].append(node('countryOfDestination',text='DE'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_shipments_preserve_paths_pending_not_merge(self):
  t=fixture(items=('LT','DE'));t['children'].append(copy.deepcopy(at(t,SHIP)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],[target(1),target(2),target(1,2),target(2,2)]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_item_country_does_not_hide_other_item_violation(self):
  t=fixture(items=('LT','DE'));at(t,SHIP+'/GoodsItem[1]')['children'].append(node('countryOfDestination',text='DE'));ii,cc=self.direct(t);self.assertEqual([c['path'] for c in cc],[target(1),target(1).replace('countryOfDestination[1]','countryOfDestination[2]'),target(2)]);self.assertEqual([c['status'] for c in cc],['pending','pending','prohibited']);self.assertEqual([i['path'] for i in ii],[target(2)])
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_present_empty_or_whitespace_target_usage_stays_pending(self):
  for raw in ['', ' ','\t\r\n','\u00a0']:self.check(fixture(items=(raw,None)),['pending','prohibited'])
 def test_nonblank_invalid_target_is_used_selection_issues_remain_separate(self):
  for raw in ['ZZ','lt',' LTT ','L','LT ']:
   t=fixture(items=(raw,None));self.check(t,['prohibited','prohibited'],(1,));self.assertEqual(at(t,target())['text'],raw)
  r=self.public(fixture(items=('ZZ',None)));self.assertTrue(any(i['path']==target() and i.get('rules')==['R744LT'] for i in r['issues']))
 def test_only_419com_dependency_and_lookup_unknown(self):
  for missing,status in [(['419COM'],'pending'),(['snapshot'],'pending'),(['514COM','COL','94LT','56','520COM','17CMP','479COM'],'prohibited')]:
   ii,cc=self.direct(fixture(),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],[status,status])
  for empty in [True,False]:
   def lookup(ids,day):
    if ids=={'419COM'}:
     if empty:return {},[]
     raise sqlite3.OperationalError('synthetic unavailable419COM')
    return dated_lists(ids,day)
   with patch('app.services.ex_conditional_validation.dated_lists',lookup):
    ii,cc=self.direct(fixture(items=('LT','DE')));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_exact_bindings_and_common_catalog_preserved(self):
  for path,key,value in [(SOURCE,'source_page',130),(SOURCE,'facets',{'base':'string','maxLength':'2'}),(target(),'codelist','OTHER'),(target(),'source_page',141),(target(),'rules',[]),(SHIP,'max',2),(SHIP+'/GoodsItem[1]','max',1000)]:
   s=copy.deepcopy(SPEC);at(s['tree'],path)[key]=value;ii,cc=self.direct(fixture(items=('LT','DE')),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  s=copy.deepcopy(SPEC);s['rules']['R740LT']='one unrelated branch';ii,cc=self.direct(fixture(items=('LT','DE')),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_source_issues_guard_but_target_content_issue_does_not_hide_use(self):
  for p in [SOURCE,SHIP,'Declaration/GoodsShipment',SHIP+'/countryOfDestination']:
   ii,cc=self.direct(fixture(items=('LT','DE')),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  for p in [target(),'Declaration/additionalDeclarationType[1]',SHIP+'/GoodsItem[1]/goodsItemNumber[1]']:
   ii,cc=self.direct(fixture(items=('LT','DE')),existing_issues=[{'path':p}]);self.assertEqual([i['path'] for i in ii],[target(1),target(2)]);self.assertTrue(all(c['status']=='prohibited' for c in cc))
 def test_all_formula_branches_prohibition_without_date_or_type_selection(self):
  for source in ['LT',None]:
   for additional,security in [('B','2'),('C','2'),('E','2'),('F','2'),('A','1'),('R','2')]:
    t=fixture(source,('DE',None));at(t,'Declaration/additionalDeclarationType[1]',True)['text']=additional;at(t,'Declaration/security[1]',True)['text']=security;self.check(t,['prohibited','prohibited'] if source else ['pending','pending'],(1,) if source else ())
  for previous in ['71','78','00','XX']:
   t=fixture(None,('DE',None));at(t,SHIP+'/GoodsItem[1]/Procedure[1]/previousProcedure[1]',True)['text']=previous;ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  for circumstance in ['A20','A50','']:
   t=fixture(None,('DE',None));at(t,'Declaration/specificCircumstanceIndicator[1]',True)['text']=circumstance;ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_actual_indices_do_not_follow_numbers_or_reorder(self):
  t=fixture(items=('LT','DE','FR'));at(t,SHIP+'/GoodsItem[2]/goodsItemNumber[1]')['text']='20';self.check(t,['prohibited']*3,(1,2,3));self.assertEqual(at(t,SHIP+'/GoodsItem[2]/goodsItemNumber[1]')['text'],'20')
 def test_one_condition_whole_model_and_report_restored_twice(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,target(),True)['text']='DE';self.check(t,['prohibited','prohibited'],(1,));remove(t,target());self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
