"""Original R743p453 bounded >=2 clear valid item countries; no policy inference."""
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
from test_ex_destination_country_levels import fixture,SHIP,SOURCE,target,only as r740

def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R743LT']],[c for c in r['field_conditions'] if c['rules']==['R743LT']]
class TestCommonItemDestinationCountry(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,n,status,errors=()):
  ii,cc=only(self.public(t));self.assertEqual([c['status'] for c in cc],[status]*n);self.assertEqual([c['path'] for c in cc],[target(i+1) for i in range(n)]);self.assertEqual([i['path'] for i in ii],[target(i) for i in errors]);self.assertTrue(all(c['source_pages']==[453] for c in cc));return ii,cc
 def test_two_equal_valid_codes_issue_each_item_without_mutation(self):
  for code in ['LT','DE','FR','QQ','QR','QV']:self.check(fixture(None,(code,code)),2,'constraint',(1,2))
 def test_three_equal_valid_codes_issue_every_item(self):self.check(fixture(None,('DE','DE','DE')),3,'constraint',(1,2,3))
 def test_different_known_codes_clear_constraint_without_issue(self):
  for codes in [('LT','DE'),('DE','LT','DE'),('FR','DE','LT')]:self.check(fixture(None,codes),len(codes),'constraint')
 def test_single_known_item_is_pending_not_all_equal(self):self.check(fixture(None,('LT',)),1,'pending')
 def test_missing_or_blank_any_item_keeps_whole_comparison_pending(self):
  for raw in [None,'',' ','\t','\u00a0']:self.check(fixture(None,('LT',raw,'LT')),3,'pending')
 def test_invalid_exact_raw_any_item_does_not_normalize_or_compare(self):
  for raw in ['lt','LT ',' LT','ZZ','L','LTT']:self.check(fixture(None,('LT',raw)),2,'pending')
 def test_shipment_country_independent_and_r740_neighbour_preserved(self):
  for src in [None,'','LT','DE','ZZ','QQ']:
   t=fixture(src,('LT','LT'));self.check(t,2,'constraint',(1,2));ii,cc=r740(self.public(t));self.assertEqual([c['status'] for c in cc],['prohibited']*2 if src in ['LT','DE','QQ'] else ['pending']*2);self.assertEqual(len(ii),2 if src in ['LT','DE','QQ'] else 0)
 def test_missing_shipment_or_items_no_created_groups(self):
  for path in [SHIP,SHIP+'/GoodsItem[1]']:
   t=fixture(None,('LT',));remove(t,path);self.check(t,1,'pending')
 def test_duplicate_item_country_public422_direct_all_pending(self):
  t=fixture(None,('LT','LT'));at(t,SHIP+'/GoodsItem[1]')['children'].append(node('countryOfDestination',text='DE'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],[target(),target().replace('[1]','[1]',1).rsplit('[1]',1)[0]+'[2]',target(2)]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_shipments_public422_direct_no_merged_comparison(self):
  t=fixture(None,('LT','LT'));t['children'].append(copy.deepcopy(at(t,SHIP)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_item_child_or_group_text_unknown_public422_direct_pending(self):
  for path in [target(),SHIP+'/GoodsItem[1]',SHIP]:
   t=fixture(None,('LT','LT'));n=at(t,path)
   if path==target():n['children'].append(node('unknown',text='LT'))
   else:n['text']='SYN-TEXT'
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_only419com_dependency_missing_or_unavailable_pending(self):
  for missing,status in [(['419COM'],'pending'),(['snapshot'],'pending'),(['514COM','COL','94LT','56','520COM','17CMP'],'constraint')]:
   ii,cc=self.direct(fixture(None,('LT','LT')),unavailable_lists=missing);self.assertEqual(len(ii),2 if status=='constraint' else 0);self.assertEqual([c['status'] for c in cc],[status]*2)
  for empty in [True,False]:
   def lookup(ids,day):
    if ids=={'419COM'}:
     if empty:return {},[]
     raise sqlite3.OperationalError('synthetic unavailable419COM')
    return dated_lists(ids,day)
   with patch('app.services.ex_conditional_validation.dated_lists',lookup):
    ii,cc=self.direct(fixture(None,('LT','LT')));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_exact_direct_rules_catalog_binding_neighbour_description_preserved(self):
  self.assertIn('R743LT',SPEC['rules']);self.assertIn('R743LT',at(SPEC['tree'],target())['rules']);self.assertIn('R741LT',at(SPEC['tree'],target())['description'])
  for path,key,value in [(target(),'source_page',141),(target(),'facets',{'base':'string','maxLength':'2'}),(target(),'rules',[]),(target(),'codelist','OTHER'),(SHIP,'max',2),(SHIP+'/GoodsItem[1]','max',1000)]:
   s=copy.deepcopy(SPEC);at(s['tree'],path)[key]=value;ii,cc=self.direct(fixture(None,('LT','LT')),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  s=copy.deepcopy(SPEC);s['rules']['R743LT']='unrelated sentence';ii,cc=self.direct(fixture(None,('LT','LT')),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_relevant_issue_unknown_unrelated_issue_not_country_dependency(self):
  for p in [target(),SHIP+'/GoodsItem[2]/countryOfDestination',SHIP+'/GoodsItem[1]',SHIP,SHIP+'/GoodsItem']:
   ii,cc=self.direct(fixture(None,('LT','LT')),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  for p in [SOURCE,SHIP+'/GoodsItem[1]/goodsItemNumber[1]','Declaration/additionalDeclarationType[1]']:
   ii,cc=self.direct(fixture(None,('LT','LT')),existing_issues=[{'path':p}]);self.assertEqual(len(ii),2);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_indices_not_numbers_and_no_date_a20_branch_activation(self):
  for val in ['A','B','R']:
   t=fixture(None,('LT','LT'));at(t,'Declaration/additionalDeclarationType[1]')['text']=val;at(t,SHIP+'/GoodsItem[2]/goodsItemNumber[1]')['text']='20';self.check(t,2,'constraint',(1,2))
  for val in ['A20','A50','']:
   t=fixture(None,('LT','LT'));at(t,'Declaration/specificCircumstanceIndicator[1]',True)['text']=val;ii,cc=self.direct(t);self.assertEqual(len(ii),2);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_one_condition_whole_model_response_restored_twice(self):
  t=fixture(None,('LT','LT'));b=copy.deepcopy(t);r=self.public(t);at(t,target(2))['text']='DE';self.check(t,2,'constraint');at(t,target(2))['text']='LT';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
