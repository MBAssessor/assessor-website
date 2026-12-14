"""R762 explicit presence only; R763 equality deliberately not executed."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
SHIP='Declaration/GoodsShipment[1]';CON=SHIP+'/Consignment[1]';ITEM=SHIP+'/GoodsItem[1]';SOURCE=CON+'/Consignor[1]';GROUPS=[ITEM+'/Consignor[1]'];TARGETS=GROUPS
CANONICAL='Declaration/GoodsShipment/GoodsItem/Consignor';RULES=[['R762LT'],['R763LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p)==CANONICAL
def only(r):return [i for i in r['issues'] if i.get('rules') in RULES],[c for c in r['field_conditions'] if c['rules'] in RULES]
def party(raw='LT1'):return node('Consignor',children=[node('identificationNumber',text=raw)])
def fixture(source=False,target=False):
 t=document()
 if source:at(t,SOURCE,True)['children']=party()['children']
 if target:at(t,GROUPS[0],True)['children']=party()['children']
 return t
class TestConsignorLevels(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),2);self.assertEqual(len(ii),errors);self.assertEqual(next(c['status'] for c in cc if c['rules']==['R762LT']),status);self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R763LT']));self.assertTrue(all(c['source_pages']==[460] for c in cc));self.assertTrue(all(i['rules']==['R762LT'] for i in ii));return ii,cc
 def test_source_absent_targets_optional_not_group_required(self):
  self.check(fixture(),'optional');self.check(fixture(target=True),'optional')
 def test_declared_source_target_absent_prohibited_without_error(self):self.check(fixture(True),'prohibited')
 def test_parallel_groups_rejected_by_R762_only(self):self.check(fixture(True,True),'prohibited',1)
 def test_empty_whitespace_source_pending_not_absent_or_declared(self):
  for raw in ['', ' ','\t','\u00a0']:
   t=fixture(True,True);at(t,SOURCE)['children']=[node('name',text=raw)];self.check(t,'pending')
  t=fixture(True,True);at(t,SOURCE)['children']=[];self.check(t,'pending')
 def test_empty_target_pending_when_source_declared(self):
  for raw in ['', ' ','\t']:
   t=fixture(True,True);at(t,GROUPS[0])['children']=[node('name',text=raw)];self.check(t,'pending')
 def test_source_absent_does_not_classify_empty_target_usage(self):
  t=fixture(target=True);at(t,GROUPS[0])['children']=[];self.check(t,'optional')
 def test_group_content_and_MPR_validity_separate(self):
  for raw in ['LT1','LT999999999999999','LT','André']:
   t=fixture(True,True);at(t,SOURCE+'/identificationNumber[1]')['text']=raw;ii,cc=self.check(t,'prohibited',1);self.assertEqual(at(t,SOURCE+'/identificationNumber[1]')['text'],raw)
  t=fixture(True,True);at(t,SOURCE)['children']=[node('Address',children=[node('city',text='SYN-CITY')])];r=self.public(t);self.assertEqual(len(only(r)[0]),1);self.assertTrue(any(i['path'].startswith(SOURCE+'/Address') for i in r['issues']))
 def repeated(self):
  t=fixture(True,True);g=copy.deepcopy(at(t,ITEM));rows(g,'goodsItemNumber')[0]['text']='2';at(t,SHIP)['children'].append(g);return t
 def test_independent_two_goodsitem_indices(self):
  t=self.repeated();ii,cc=only(self.public(t));self.assertEqual({i['path'] for i in ii},{SHIP+'/GoodsItem[1]/Consignor[1]',SHIP+'/GoodsItem[2]/Consignor[1]'});self.assertEqual(len(cc),4);at(t,SHIP+'/GoodsItem[2]')['children']=[c for c in at(t,SHIP+'/GoodsItem[2]')['children'] if c['tag']!='Consignor'];ii,cc=only(self.public(t));self.assertEqual([i['path'] for i in ii],GROUPS)
 def test_duplicate_source_party_pending_public422(self):
  t=fixture(True,True);at(t,CON)['children'].append(party('LT2'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
  t=fixture(True,True);at(t,SOURCE)['children'].append(node('identificationNumber',text='LT2'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def test_duplicate_target_actual_index2_pending_public422(self):
  t=fixture(True,True);at(t,ITEM)['children'].append(party('LT2'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertIn(ITEM+'/Consignor[2]',{c['path'] for c in cc});self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def test_missing_duplicate_required_ancestors_pending(self):
  for p in [SHIP,CON]:
   t=fixture(True,True);at(t,p.rsplit('/',1)[0])['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
  t=fixture(True,True);at(t,SHIP)['children']=[c for c in at(t,SHIP)['children'] if c['tag']!='Consignment'];ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_unpinned_rule_or_binding_and_list_missing(self):
  s=copy.deepcopy(SPEC);s['rules']['R762LT']='unconfirmed';ii,cc=self.direct(fixture(True,True),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with patch('app.services.ex_conditional_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture(True,True));self.assertEqual(len(ii),1);self.assertTrue(all(c['status']=='prohibited' for c in cc if c['rules']==['R762LT']))
 def test_R763_same_different_singleton_all_missing_stay_pending(self):
  for t in [fixture(),fixture(target=True),self.repeated()]:
   if len(rows(at(t,SHIP),'GoodsItem'))==2:at(t,SHIP+'/GoodsItem[2]/Consignor[1]/identificationNumber[1]')['text']='LT2'
   ii,cc=only(self.public(t));self.assertFalse(any(i['rules']==['R763LT'] for i in ii));self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R763LT']))
 def test_R613_R645_preserved_and_two_full_restores(self):
  t=fixture(True,True);r=self.public(t);self.assertTrue(any(c['rules']==['R613LT'] and c['status']=='prohibited' for c in r['field_conditions']));b=copy.deepcopy(t);at(t,SOURCE)['children']=[];self.assertNotEqual(self.public(t),r);at(t,SOURCE)['children']=copy.deepcopy(at(b,SOURCE)['children']);self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
