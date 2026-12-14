"""Original R737p451 bounded >=2 clear valid item countries; no policy inference."""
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
from test_ex_reference_target_conditions import sample
SHIP='Declaration/GoodsShipment[1]';SOURCE=SHIP+'/natureOfTransaction[1]'
def target(i=1):return f'Declaration/GoodsShipment[1]/GoodsItem[{i}]/natureOfTransaction[1]'
def in_scope(path):return '/GoodsItem[' in path and '/natureOfTransaction[' in path
def fixture(source='1',items=(None,None)):
 t=sample(tuple(str(i+1) for i in range(len(items))));g=at(t,SHIP);g['children']=[c for c in g['children'] if c['tag']!='natureOfTransaction']
 if source is not None:g['children'].append(node('natureOfTransaction',text=source))
 for n,value in zip(rows(g,'GoodsItem'),items):
  n['children']=[c for c in n['children'] if c['tag']!='natureOfTransaction']
  if value is not None:n['children'].append(node('natureOfTransaction',text=value))
 return t


def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R737LT']],[c for c in r['field_conditions'] if c['rules']==['R737LT']]
class TestCommonItemTransaction(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,n,status,errors=()):
  ii,cc=only(self.public(t));self.assertEqual([c['status'] for c in cc],[status]*n);self.assertEqual([c['path'] for c in cc],[target(i+1) for i in range(n)]);self.assertEqual([i['path'] for i in ii],[target(i) for i in errors]);self.assertTrue(all(c['source_pages']==[451] for c in cc));return ii,cc
 def test_two_equal_valid_codes_issue_each_item_without_mutation(self):
  for code in ['1','11','21','99']:self.check(fixture(None,(code,code)),2,'constraint',(1,2))
 def test_three_equal_valid_codes_issue_every_item(self):self.check(fixture(None,('21','21','21')),3,'constraint',(1,2,3))
 def test_different_known_codes_clear_constraint_without_issue(self):
  for codes in [('11','21'),('21','11','21'),('1','21','11'),('1','11')]:self.check(fixture(None,codes),len(codes),'constraint')
 def test_single_known_item_is_pending_not_all_equal(self):self.check(fixture(None,('11',)),1,'pending')
 def test_missing_or_blank_any_item_keeps_whole_comparison_pending(self):
  for raw in [None,'',' ','\t','\u00a0']:self.check(fixture(None,('11',raw,'11')),3,'pending')
 def test_invalid_exact_raw_any_item_does_not_normalize_or_compare(self):
  for raw in ['1.0','11 ',' 11','00','0','111','01','+1','1 ',' 1']:self.check(fixture(None,('11',raw)),2,'pending')
 def test_shipment_transaction_independent_and_country_neighbours_preserved(self):
  base=self.public(fixture(None,('1','1')))
  neighbour={'R738LT','R739LT','R740LT','R743LT'}
  def oldparts(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and set(i['rules'])&neighbour],[c for c in r['field_conditions'] if set(c['rules'])&neighbour]
  for src in [None,'','1','11','00']:
   t=fixture(src,('1','1'));self.check(t,2,'constraint',(1,2));self.assertEqual(oldparts(self.public(t)),oldparts(base))
 def test_missing_shipment_or_items_no_created_groups(self):
  for path in [SHIP,SHIP+'/GoodsItem[1]']:
   t=fixture(None,('11',));remove(t,path);self.check(t,1,'pending')
 def test_duplicate_item_country_public422_direct_all_pending(self):
  t=fixture(None,('11','11'));at(t,SHIP+'/GoodsItem[1]')['children'].append(node('natureOfTransaction',text='21'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],[target(),target().replace('[1]','[1]',1).rsplit('[1]',1)[0]+'[2]',target(2)]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_shipments_public422_direct_no_merged_comparison(self):
  t=fixture(None,('11','11'));t['children'].append(copy.deepcopy(at(t,SHIP)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_item_child_or_group_text_unknown_public422_direct_pending(self):
  for path in [target(),SHIP+'/GoodsItem[1]',SHIP]:
   t=fixture(None,('11','11'));n=at(t,path)
   if path==target():n['children'].append(node('unknown',text='11'))
   else:n['text']='SYN-TEXT'
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_only7cmp_dependency_missing_or_unavailable_pending(self):
  for missing,status in [(['7CMP'],'pending'),(['snapshot'],'pending'),(['514COM','419COM','COL','94LT','56','520COM','17CMP'],'constraint')]:
   ii,cc=self.direct(fixture(None,('11','11')),unavailable_lists=missing);self.assertEqual(len(ii),2 if status=='constraint' else 0);self.assertEqual([c['status'] for c in cc],[status]*2)
  for empty in [True,False]:
   def lookup(ids,day):
    if ids=={'7CMP'}:
     if empty:return {},[]
     raise sqlite3.OperationalError('synthetic unavailable7CMP')
    return dated_lists(ids,day)
   with patch('app.services.ex_conditional_validation.dated_lists',lookup):
    ii,cc=self.direct(fixture(None,('11','11')));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_exact_direct_description_binding_omission_preserved(self):
  self.assertNotIn('R737LT',SPEC['rules']);self.assertNotIn('R737LT',at(SPEC['tree'],target())['rules'])
  for path,key,value in [(target(),'source_page',140),(target(),'facets',{'base':'string','length':'2'}),(target(),'description','Country of export'),(target(),'codelist','OTHER'),(SHIP,'max',2),(SHIP+'/GoodsItem[1]','max',1000)]:
   s=copy.deepcopy(SPEC);at(s['tree'],path)[key]=value;ii,cc=self.direct(fixture(None,('11','11')),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_relevant_issue_unknown_unrelated_issue_not_country_dependency(self):
  for p in [target(),SHIP+'/GoodsItem[2]/natureOfTransaction',SHIP+'/GoodsItem[1]',SHIP,SHIP+'/GoodsItem']:
   ii,cc=self.direct(fixture(None,('11','11')),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  for p in [SOURCE,SHIP+'/GoodsItem[1]/goodsItemNumber[1]','Declaration/additionalDeclarationType[1]']:
   ii,cc=self.direct(fixture(None,('11','11')),existing_issues=[{'path':p}]);self.assertEqual(len(ii),2);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_indices_not_numbers_and_no_date_a20_branch_activation(self):
  for val in ['A','B','R']:
   t=fixture(None,('11','11'));at(t,'Declaration/additionalDeclarationType[1]')['text']=val;at(t,SHIP+'/GoodsItem[2]/goodsItemNumber[1]')['text']='20';self.check(t,2,'constraint',(1,2))
  for val in ['A20','A50','']:
   t=fixture(None,('11','11'));at(t,'Declaration/specificCircumstanceIndicator[1]',True)['text']=val;ii,cc=self.direct(t);self.assertEqual(len(ii),2);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_one_condition_whole_model_response_restored_twice(self):
  t=fixture(None,('11','11'));b=copy.deepcopy(t);r=self.public(t);at(t,target(2))['text']='21';self.check(t,2,'constraint');at(t,target(2))['text']='11';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
