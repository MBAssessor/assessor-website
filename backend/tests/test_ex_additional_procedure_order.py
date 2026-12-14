"""R1162 active8CMP firstchar partitions and ownitem physical collection order."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,sqlite3,inspect as pyinspect,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import remove
from test_ex_container_indicator_requirement import fixture as base,SHIP
def item(i=1):return SHIP+f'/GoodsItem[{i}]'
def target(i=1,j=1):return item(i)+f'/AdditionalProcedure[{j}]/additionalProcedure[1]'
def procedure(code='A51',sequence='1'):
 children=[node('sequenceNumber',text=sequence)]
 if code is not None:children.append(node('additionalProcedure',text=code))
 return node('AdditionalProcedure',children=children)
def fixture(first=('A51','0I9'),second=('B51','0N9')):
 t=base('A','0')
 for i,values in enumerate([first,second],1):
  n=at(t,item(i));n['children']=[c for c in n['children'] if c['tag']!='AdditionalProcedure'];n['children'] += [procedure(v,str(j)) for j,v in enumerate(values,1)]
 return t
def in_scope(p):return '/AdditionalProcedure[' in p and p.endswith('/additionalProcedure[1]')
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R1162LT']],[c for c in r['field_conditions'] if c['rules']==['R1162LT']]
class TestAdditionalProcedureOrder(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,first,statuses,errors=(),second=()):
  r=self.public(fixture(first,second));ii,cc=only(r);self.assertEqual([c['status'] for c in cc],statuses);self.assertEqual([i['path'] for i in ii],[target(1,i) for i in errors]);self.assertTrue(all(c['source_pages']==[507,508] for c in cc));return r
 def test_all26_actual_active_codes_classified_first_character_only(self):
  codes,missing=dated_lists({'8CMP'},__import__('datetime').date.today().isoformat());self.assertFalse(missing);self.assertEqual(len(codes['8CMP']),26)
  for code in sorted(codes['8CMP']):self.check((code,),['constraint' if code[0].isdigit() else 'optional'])
 def test_each_national_code_before_EU_reports_its_row(self):
  for code in ['0I9','0N9','0T9']:self.check((code,'A51'),['constraint','optional'],(1,))
 def test_multiple_national_rows_before_later_EU_each_diagnosed(self):self.check(('0I9','0N9','B51'),['constraint','constraint','optional'],(1,2))
 def test_EU_then_national_and_national_only_are_ordered(self):
  self.check(('B51','A51','0T9','0I9'),['optional','optional','constraint','constraint']);self.check(('0T9','0I9','0N9'),['constraint']*3)
 def test_empty_optional_collection_has_no_new_requiredness(self):self.assertEqual(only(self.public(fixture((),()))),([],[]))
 def test_unknown_missing_nonexact_code_pending_and_own_code_diagnostics(self):
  for code in [None,'',' ',' A51','A51 ','ZZZ','000','A\x00B']:
   r=self.check((code,),['pending']);self.assertTrue(any(i['rules']!=['R1162LT'] for i in r['issues']))
 def test_unknown_later_row_not_confirmed_national_end(self):self.check(('0I9','ZZZ'),['pending','pending'])
 def test_known_violation_survives_intermediate_unknown_without_false_pass(self):self.check(('0I9','ZZZ','A51'),['constraint','pending','optional'],(1,))
 def test_unknown_before_valid_tail_does_not_invent_tail_violation(self):self.check(('ZZZ','0I9'),['pending','constraint'])
 def test_two_items_are_separate_no_cross_item_witness(self):
  r=self.public(fixture(('0I9',),('A51',)));self.assertEqual([c['status'] for c in only(r)[1]],['constraint','optional']);self.assertEqual(only(r)[0],[])
  r=self.public(fixture(('A51','0I9'),('0T9','B51')));self.assertEqual([i['path'] for i in only(r)[0]],[target(2,1)])
 def test_R1163_combinations_and_R589_numbers_remain_independent(self):
  t=fixture(('0I9','A51'),());at(t,item(1)+'/AdditionalProcedure[2]/sequenceNumber[1]')['text']='1';r=self.public(t);self.assertEqual([i['path'] for i in only(r)[0]],[target(1,1)]);self.assertTrue(any('R1163LT' in i['rules'] for i in r['issues']));self.assertTrue(any('R589LT' in i['rules'] for i in r['issues']))
 def test_only8CMP_dependency_and_new_source_failure_pending(self):
  for blocked in ['8CMP','snapshot']:self.assertTrue(all(c['status']=='pending' for c in self.direct(fixture(),unavailable_lists=[blocked])[1]))
  for unrelated in ['17CMP','446COM','465COM']:self.assertEqual(self.direct(fixture(),unavailable_lists=[unrelated])[1][1]['status'],'constraint')
  def fail_new(ids,day):
   f=pyinspect.currentframe().f_back
   while f:
    if f.f_code.co_name=='additional_procedure_order':raise sqlite3.OperationalError('synthetic own8CMP source failure')
    f=f.f_back
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',side_effect=fail_new):self.assertTrue(all(c['status']=='pending' for c in self.direct(fixture())[1]))
 def test_duplicate_field_wrong_shapes_pending_and_public422(self):
  for kind in ['code','sequence','unknown','leaf','group','shipment']:
   t=fixture(('0I9','A51'),());ap=at(t,item(1)+'/AdditionalProcedure[1]')
   if kind=='code':ap['children'].append(node('additionalProcedure',text='B51'))
   elif kind=='sequence':ap['children'].append(node('sequenceNumber',text='1'))
   elif kind=='unknown':ap['children'].append(node('syntheticUnknown',text='SYN'))
   elif kind=='leaf':at(t,target())['children']=[node('syntheticUnknown',text='SYN')]
   elif kind=='group':ap['text']='SYN'
   else:t['children'].append(copy.deepcopy(at(t,SHIP)))
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(cc[0]['status']=='pending')
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_collection99_valid_100_ambiguous_no_automatic_change(self):
  t=fixture(tuple('0I9' for _ in range(99)),());self.assertEqual(len(only(self.public(t))[1]),99);at(t,item(1))['children'].append(procedure('A51','100'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_exact_profile_and_formula_guards(self):
  for path,key,v in [('Declaration/GoodsShipment/GoodsItem/AdditionalProcedure','max',100),('Declaration/GoodsShipment/GoodsItem/AdditionalProcedure/additionalProcedure','codelist','17CMP'),('Declaration/GoodsShipment/GoodsItem/AdditionalProcedure/additionalProcedure','source_page',143)]:
   s=copy.deepcopy(SPEC);n=s['tree']
   for tag in path.split('/')[1:]:n=next(c for c in n['children'] if c['tag']==tag)
   n[key]=v;self.assertTrue(all(c['status']=='pending' for c in self.direct(fixture(),s)[1]))
  s=copy.deepcopy(SPEC);s['rules']['R1162LT']='synthetic wrongformula';self.assertTrue(all(c['status']=='pending' for c in self.direct(fixture(),s)[1]))
 def test_single_code_change_and_two_full_response_restores(self):
  t=fixture(('A51','0I9'),());b=copy.deepcopy(t);r=self.public(t);at(t,target(1,1))['text']='0N9';at(t,target(1,2))['text']='B51';self.assertEqual(len(only(self.public(t))[0]),1);t=copy.deepcopy(b);self.assertEqual(self.public(t),r);at(t,target(1,2))['text']='B51';self.assertEqual(only(self.public(t))[0],[]);t=copy.deepcopy(b);self.assertEqual(self.public(t),r)
