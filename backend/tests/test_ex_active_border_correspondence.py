"""R900 same Consignment known own465/468 correspondence; no group requiredness."""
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
from test_ex_transaction_positive_prohibition import fixture as base,SHIP
CON=SHIP+'/Consignment[1]';MODE=CON+'/modeOfTransportAtBorder[1]';ACTIVE=CON+'/ActiveBorderTransportMeans[1]';TARGET=ACTIVE+'/typeOfIdentification[1]';INLAND=CON+'/inlandModeOfTransport[1]'
def in_scope(p):return '/ActiveBorderTransportMeans[' in p and p.endswith('/typeOfIdentification[1]')
def fixture(mode='1',kind='10',active=True):
 t=base('A',('10','10'),source=None)
 if mode is None:
  if rows(at(t,CON),'modeOfTransportAtBorder'):remove(t,MODE)
 else:at(t,MODE,True)['text']=mode
 if active:
  at(t,ACTIVE,True)['children']=[node('typeOfIdentification',text=kind or ''),node('identificationNumber',text='SYN-ACTIVE-01'),node('nationality',text='LT')]
  if kind is None:remove(t,TARGET)
 elif rows(at(t,CON),'ActiveBorderTransportMeans'):remove(t,ACTIVE)
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R900LT']],[c for c in r['field_conditions'] if c['rules']==['R900LT']]
class TestActiveBorderCorrespondence(unittest.TestCase):
 def public(self,t):
  before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,before);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status='constraint',errors=0):
  r=self.public(t);ii,cc=only(r);self.assertEqual([c['status'] for c in cc],[status]);self.assertEqual([c['path'] for c in cc],[TARGET]);self.assertEqual(len(ii),errors);self.assertEqual(cc[0]['source_pages'],[466]);return r
 def test_all_included_modes_and_active_matching_types(self):
  for mode,types in [('1',['10','11']),('2',['21']),('3',['30']),('4',['40','41']),('8',['80','81'])]:
   for kind in types:self.check(fixture(mode,kind))
 def test_valid_first_character_mismatches_each_included_mode(self):
  for mode,kind in [('1','21'),('2','10'),('3','40'),('4','80'),('8','30')]:self.check(fixture(mode,kind),errors=1)
 def test_known_excluded_modes_do_not_require_target_or_call_it_valid(self):
  for mode in ['5','7','9']:
   for kind in ['21','?',None]:self.check(fixture(mode,kind),'optional')
 def test_missing_empty_unknown_nonexact_mode_remains_pending(self):
  for raw in [None,'',' ','\t','01',' 1','1 ','6','0','?']:self.check(fixture(raw),'pending')
 def test_missing_empty_unknown_nonexact_and_inactive_target_pending(self):
  for raw in [None,'',' ','010',' 10','10 ','20','?','99']:self.check(fixture(kind=raw),'pending')
 def test_absent_optional_active_group_never_new_requiredness(self):
  for mode in ['1','5',None]:self.assertEqual(only(self.public(fixture(mode,active=False))),([],[]))
 def test_inland_and_departure_are_independent_not_R774_substitute(self):
  t=fixture();at(t,INLAND,True)['text']='2';at(t,CON+'/DepartureTransportMeans[1]',True)['children']=[node('typeOfIdentification',text='30'),node('identificationNumber',text='SYN-DEPARTURE'),node('nationality',text='LT')];self.check(t)
  at(t,TARGET)['text']='21';self.check(t,errors=1)
 def test_other_active_fields_content_errors_do_not_hide_type_relation(self):
  t=fixture(kind='21');at(t,ACTIVE+'/identificationNumber[1]')['text']='X'*36;at(t,ACTIVE+'/nationality[1]')['text']='XX';r=self.check(t,errors=1);self.assertTrue(any(i['rules']!=['R900LT'] and '/ActiveBorderTransportMeans[' in i['path'] for i in r['issues']))
 def test_source_list_dependencies_only_each_applicable_branch(self):
  for unavailable in ['465COM','468COM','snapshot']:self.assertEqual(self.direct(fixture(),unavailable_lists=[unavailable])[1][0]['status'],'pending')
  self.assertEqual(self.direct(fixture('5'),unavailable_lists=['468COM'])[1][0]['status'],'optional')
  for unrelated in ['17CMP','COL','475COM','446COM']:self.assertEqual(self.direct(fixture(),unavailable_lists=[unrelated])[1][0]['status'],'constraint')
 def test_new_source_read_failure_pending_without_old_helper_failure(self):
  def fail_new(ids,day):
   f=pyinspect.currentframe().f_back
   while f:
    if f.f_code.co_name=='active_border_correspondence':raise sqlite3.OperationalError('synthetic source read failure')
    f=f.f_back
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',side_effect=fail_new):self.assertEqual(self.direct(fixture())[1][0]['status'],'pending')
 def test_duplicate_mode_pending_direct_and_public422(self):
  t=fixture();at(t,CON)['children'].append(node('modeOfTransportAtBorder',text='2'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_ambiguous_target_shapes_pending_and_never_repaired(self):
  for mode in ['duplicate-type','duplicate-group','unknown-child','leaf-child','group-text']:
   t=fixture(kind='21');g=at(t,ACTIVE)
   if mode=='duplicate-type':g['children'].append(node('typeOfIdentification',text='10'))
   elif mode=='duplicate-group':at(t,CON)['children'].append(copy.deepcopy(g))
   elif mode=='unknown-child':g['children'].append(node('unknown',text='SYN'))
   elif mode=='leaf-child':g['children'][0]['children']=[node('unknown',text='SYN')]
   else:g['text']='SYN'
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(cc);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_duplicate_shipments_never_cross_mix_known_source_or_target(self):
  t=fixture('1','21');other=copy.deepcopy(at(fixture('2','21'),SHIP));t['children'].append(other);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending','pending']);self.assertEqual([c['path'] for c in cc],[TARGET,TARGET.replace('GoodsShipment[1]','GoodsShipment[2]')])
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_consignments_do_not_borrow_neighbour_mode(self):
  t=fixture('1','21');at(t,SHIP)['children'].append(copy.deepcopy(at(fixture('2','21'),CON)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending','pending']);self.assertEqual(cc[1]['path'],TARGET.replace('Consignment[1]','Consignment[2]'))
 def test_exact_profile_and_rule_formula_binding_guard(self):
  for path,key,val in [('Declaration/GoodsShipment/Consignment/ActiveBorderTransportMeans','max',2),('Declaration/GoodsShipment/Consignment/modeOfTransportAtBorder','codelist','468COM'),('Declaration/GoodsShipment/Consignment/modeOfTransportAtBorder','source_page',134)]:
   spec=copy.deepcopy(SPEC);s=spec['tree']
   for tag in path.split('/')[1:]:s=next(c for c in s['children'] if c['tag']==tag)
   s[key]=val;ii,cc=self.direct(fixture(),spec);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  spec=copy.deepcopy(SPEC);spec['rules']['R900LT']='synthetic wrongformula';self.assertEqual(self.direct(fixture(),spec)[1][0]['status'],'pending')
 def test_1_10_to_1_21_and_two_exact_full_response_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.check(t);at(t,TARGET)['text']='21';self.check(t,errors=1);t=copy.deepcopy(b);self.assertEqual(self.public(t),r);at(t,TARGET)['text']='21';self.check(t,errors=1);t=copy.deepcopy(b);self.assertEqual(self.public(t),r)
