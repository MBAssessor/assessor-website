"""Direct R902 levels and R903 complete-single-field comparisons, p135/148/467."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
SHIP='Declaration/GoodsShipment[1]';CON=SHIP+'/Consignment[1]';ITEM=SHIP+'/GoodsItem[1]';SOURCE=CON+'/TransportCharges[1]'
CANONICAL={'Declaration/GoodsShipment/Consignment/TransportCharges','Declaration/GoodsShipment/GoodsItem/TransportCharges'}
RULES=[['R902LT'],['R903LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('rules') in RULES],[c for c in r['field_conditions'] if c['rules'] in RULES]
def charges(raw='A'):return node('TransportCharges',children=[node('methodOfPayment',text=raw)])
def fixture(source=False,targets=True,additional='A',methods=('A','A')):
 t=document(additional=additional,procedures=('10',)*len(methods))
 for gi,raw in enumerate(methods,1):
  at(t,SHIP+f'/GoodsItem[{gi}]/goodsItemNumber[1]',True)['text']=str(gi)
  if targets:at(t,SHIP+f'/GoodsItem[{gi}]/TransportCharges[1]',True)['children']=charges(raw)['children']
 if source:at(t,SOURCE,True)['children']=charges()['children']
 return t
def find(cc,path,rule):return next(c for c in cc if c['path']==path and c['rules']==[rule])
class TestTransportChargesLevels(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kwargs):
  b=copy.deepcopy(t);ii,cc,cov=validate_conditions(spec,t,**kwargs);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def status(self,t,rule,path):return find(only(self.public(t))[1],path,rule)['status']
 def test_normal_absent_source_optional_no_group_required(self):
  for use in [False,True]:
   ii,cc=only(self.public(fixture(targets=use)));self.assertTrue(all(c['status']=='optional' for c in cc if c['rules']==['R902LT']));self.assertFalse(any(i['rules']==['R902LT'] for i in ii))
 def test_all_four_simplified_types_prohibit_both_levels(self):
  for v in 'BCEF':
   t=fixture(True,additional=v,methods=('A','B'));ii,cc=only(self.public(t));self.assertEqual({i['path'] for i in ii if i['rules']==['R902LT']},{SOURCE,ITEM+'/TransportCharges[1]',SHIP+'/GoodsItem[2]/TransportCharges[1]'});self.assertTrue(all(c['status']=='prohibited' for c in cc if c['rules']==['R902LT']))
 def test_normal_declared_source_prohibits_each_item_only(self):
  t=fixture(True,methods=('A','B'));ii,cc=only(self.public(t));self.assertEqual(find(cc,SOURCE,'R902LT')['status'],'optional');self.assertEqual(len([i for i in ii if i['rules']==['R902LT']]),2)
 def test_absent_prohibited_targets_do_not_raise_usage_errors(self):
  t=fixture(targets=False,additional='B');ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='prohibited' for c in cc if c['rules']==['R902LT']))
 def test_empty_whitespace_source_is_unknown_not_absent(self):
  for raw in ['', ' ', '\t','\u00a0']:
   t=fixture(True);at(t,SOURCE)['children']=charges(raw)['children'];ii,cc=only(self.public(t));self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R902LT']));self.assertFalse(any(i['rules']==['R902LT'] for i in ii))
  t=fixture(True);at(t,SOURCE)['children']=[];self.assertEqual(self.status(t,'R902LT',ITEM+'/TransportCharges[1]'),'pending')
 def test_empty_target_pending_only_when_usage_decides_prohibition(self):
  for typ,source,expected in [('B',False,'pending'),('A',True,'pending'),('A',False,'optional')]:
   t=fixture(source,additional=typ);at(t,ITEM+'/TransportCharges[1]')['children']=[];self.assertEqual(self.status(t,'R902LT',ITEM+'/TransportCharges[1]'),expected)
 def test_invalid_missing_blank_raw_type_no_false_else(self):
  for raw in ['', ' ',' A','A ','?','a','AA']:
   t=fixture(True);at(t,'Declaration/additionalDeclarationType[1]')['text']=raw;ii,cc=only(self.public(t));self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R902LT']));self.assertFalse(any(i['rules']==['R902LT'] for i in ii))
  t=fixture(True);t['children']=[c for c in t['children'] if c['tag']!='additionalDeclarationType'];ii,cc=only(self.public(t));self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R902LT']))
 def test_duplicate_type_pending_direct_public422(self):
  t=fixture(True);t['children'].append(node('additionalDeclarationType',text='B'));ii,cc=self.direct(t);self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R902LT']))
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def test_R903_all_same_complete_single_leaf_and_different_values(self):
  for methods,errors in [(('A','A'),2),(('A','B'),0),(('A','B','A'),0),(('B','B','B'),3)]:
   ii,cc=only(self.public(fixture(methods=methods)));self.assertTrue(all(c['status']=='constraint' for c in cc if c['rules']==['R903LT']));self.assertEqual(len([i for i in ii if i['rules']==['R903LT']]),errors)
 def test_R903_singleton_missing_or_empty_group_semantics_pending(self):
  for t in [fixture(methods=('A',)),fixture(targets=False),fixture()]:
   if len(rows(at(t,SHIP),'GoodsItem'))==2 and rows(at(t,ITEM),'TransportCharges'):at(t,SHIP+'/GoodsItem[2]')['children']=[c for c in at(t,SHIP+'/GoodsItem[2]')['children'] if c['tag']!='TransportCharges']
   ii,cc=only(self.public(t));self.assertFalse(any(i['rules']==['R903LT'] for i in ii));self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R903LT']))
 def test_R903_invalid_codes_and_raw_whitespace_are_not_equal_values(self):
  for raw in ['', ' ',' A','A ','?','a','AA','\u00a0']:
   t=fixture(methods=(raw,raw));ii,cc=only(self.public(t));self.assertFalse(any(i['rules']==['R903LT'] for i in ii));self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R903LT']));self.assertEqual(at(t,ITEM+'/TransportCharges[1]/methodOfPayment[1]')['text'],raw)
 def test_17CMP_unavailable_blocks_only_R902(self):
  t=fixture();values={'463COM':{'A','B'}}
  with patch('app.services.ex_conditional_validation.dated_lists',return_value=(values,['17CMP'])):ii,cc=self.direct(t)
  self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R902LT']));self.assertEqual(len([i for i in ii if i['rules']==['R903LT']]),2)
 def test_463COM_unavailable_does_not_block_R902_presence(self):
  t=fixture(True);values={'17CMP':{'A','B','C','E','F'}}
  with patch('app.services.ex_conditional_validation.dated_lists',return_value=(values,['463COM'])):ii,cc=self.direct(t)
  self.assertEqual(len([i for i in ii if i['rules']==['R902LT']]),2);self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R903LT']))
 def test_unpinned_binding_leaves_both_rules_pending(self):
  s=copy.deepcopy(SPEC);n=s['tree']
  for tag in ['GoodsShipment','GoodsItem','TransportCharges','methodOfPayment']:n=next(c for c in n['children'] if c['tag']==tag)
  n['facets']['length']='2';ii,cc=self.direct(fixture(True),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_duplicate_group_or_method_keeps_actual_indices_pending(self):
  for p,n in [(ITEM+'/TransportCharges[2]',charges('B')),(SOURCE+'/methodOfPayment[2]',node('methodOfPayment',text='B'))]:
   t=fixture(True);at(t,p,True).update(n);ii,cc=self.direct(t)
   self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R903LT']) if p.startswith(ITEM) else True)
   self.assertEqual(find(cc,p if p.endswith('Charges[2]') else ITEM+'/TransportCharges[1]','R902LT')['status'],'pending')
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_missing_consignment_does_not_block_independent_R903(self):
  t=fixture(True);at(t,SHIP)['children']=[c for c in at(t,SHIP)['children'] if c['tag']!='Consignment'];ii,cc=only(self.public(t));self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R902LT']));self.assertEqual(len([i for i in ii if i['rules']==['R903LT']]),2)
  t=fixture(True);t['children'].append(copy.deepcopy(at(t,SHIP)));ii,cc=self.direct(t);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_invalid_method_content_separate_from_group_usage(self):
  t=fixture(True,additional='B',methods=('?','?'));r=self.public(t);ii,cc=only(r);self.assertEqual(len([i for i in ii if i['rules']==['R902LT']]),3);self.assertTrue(all(c['status']=='pending' for c in cc if c['rules']==['R903LT']));self.assertTrue(any(i['path'].endswith('/methodOfPayment[1]') for i in r['issues']))
 def test_preserve_R613_R762_R763_and_two_complete_restores(self):
  t=fixture(True);at(t,CON+'/Consignor[1]',True)['children']=[node('identificationNumber',text='LT1')];at(t,ITEM+'/Consignor[1]',True)['children']=[node('identificationNumber',text='LT1')];r=self.public(t);self.assertTrue(any(c['rules']==['R613LT'] and c['status']=='prohibited' for c in r['field_conditions']));self.assertTrue(any(i['rules']==['R762LT'] for i in r['issues']));self.assertTrue(all(c['status']=='pending' for c in r['field_conditions'] if c['rules']==['R763LT']));b=copy.deepcopy(t);at(t,SOURCE)['children']=[];self.assertNotEqual(self.public(t),r);at(t,SOURCE)['children']=copy.deepcopy(at(b,SOURCE)['children']);self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
