"""Original R744p454 selector;426COM and selected503/504 only, no policy."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,sqlite3,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions,_r744_destination_binding
from app.services.customs_code_validation import validate_codes
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC
from test_ex_transaction_positive_prohibition import fixture as base,SHIP
from test_ex_address_postcode_conditions import at
from test_ex_location_office_r import remove
from test_ex_location_identification import node
TYPE='Declaration/declarationType[1]';SOURCE=SHIP+'/countryOfDestination[1]'
def target(i=0):return SOURCE if i==0 else SHIP+f'/GoodsItem[{i}]/countryOfDestination[1]'
def in_scope(path):return '/countryOfDestination[' in path and '/GoodsShipment[' in path
def fixture(dt='CO',values=('LT','DE','US')):
 t=base(source=None)
 for p,v in [(TYPE,dt)]+[(target(i),v) for i,v in enumerate(values)]:
  if v is None:
   try:remove(t,p)
   except IndexError:pass
  else:at(t,p,True)['text']=v
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R744LT']],[c for c in r['field_conditions'] if c['rules']==['R744LT']]
class TestDestinationCodelistSelection(unittest.TestCase):
 def public(self,t):
  old=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,old);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  old=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,old);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,statuses,errors=(),selected=None):
  ii,cc=only(self.public(t));self.assertEqual([c['status'] for c in cc],statuses);self.assertEqual([i['path'] for i in ii],[target(i) for i in errors]);self.assertEqual([c['path'] for c in cc],[target(i) for i in range(len(statuses))]);self.assertTrue(all(c['source_pages']==[454] for c in cc))
  if selected:self.assertTrue(all(selected in c['reason'] for c in cc if c['status']=='constraint'))
  return ii,cc
 def test_co_selects504_at_shipment_and_all_item_levels(self):self.check(fixture(),['constraint']*3,(2,), '504COM')
 def test_known_ex_selects503_without_assuming_unknown_not_co(self):self.check(fixture('EX'),['constraint']*3,(0,), '503COM')
 def test_missing_empty_unknown_or_nonexact_source_pending(self):
  for raw in [None,'',' ','co',' CO','CO ','IM','EU','ZZ','EXXX','XXXXXX']:self.check(fixture(raw),['pending']*3)
 def test_all_selected_members_use_exact_lists_including_specials(self):
  cs,missing=dated_lists({'503COM','504COM'},__import__('datetime').date.today().isoformat());self.assertEqual(missing,[]);self.assertEqual(len(cs['503COM']),222);self.assertEqual(len(cs['504COM']),31)
  for dt,ident in [('CO','504COM'),('EX','503COM')]:
   for raw in sorted(cs[ident]):self.check(fixture(dt,(raw,'DE','IT')),['constraint']*3,(),ident)
 def test_shared_de_it_and_co_country_name_are_not_source_types(self):
  for dt in ['CO','EX']:self.check(fixture(dt,('DE','IT','DE')),['constraint']*3,(), '504COM' if dt=='CO' else '503COM')
  self.check(fixture('EX',('CO','US','DE')),['constraint']*3,(),'503COM');self.check(fixture('CO',('CO','US','DE')),['constraint']*3,(0,1),'504COM')
 def test_neither_list_eu_is_negative_even_static419_member(self):
  for dt in ['CO','EX']:self.check(fixture(dt,('EU','EU','EU')),['constraint']*3,(0,1,2))
 def test_rs_member_of503_is_not_rejected_against_static419(self):
  t=fixture('EX',('RS','RS','US'));self.check(t,['constraint']*3,(),'503COM');r=self.public(t);self.assertFalse(any('419COM' in i['message'] and in_scope(i['path']) for i in r['issues']))
  self.check(fixture('CO',('RS','RS','US')),['constraint']*3,(0,1,2),'504COM')
 def test_absent_optional_targets_not_required_even_unknown_type(self):
  for dt in ['CO','EX',None]:self.check(fixture(dt,(None,None,None)),['optional']*3)
 def test_present_empty_or_ambiguous_usage_pending(self):
  for raw in ['',' ','\t','\u00a0','  ']:self.check(fixture('CO',(raw,raw,raw)),['pending']*3)
 def test_raw_country_not_trimmed_casefolded_or_rewritten(self):
  for raw in ['lt','ZZ','00','+1']:self.check(fixture('CO',(raw,'DE','IT')),['constraint']*3,(0,),'504COM')
  for raw in [' LT','LT ','L','LTT']:self.check(fixture('CO',(raw,'DE','IT')),['pending','constraint','constraint'])
 def test_only_source_and_selected_list_dependencies_required(self):
  for dt,missing in [('CO',['503COM','419COM','13CMP']),('EX',['504COM','419COM','13CMP'])]:
   ii,cc=self.direct(fixture(dt),unavailable_lists=missing);self.assertTrue(all(c['status']=='constraint' for c in cc));self.assertEqual(len(ii),1)
  for dt,missing in [('CO',['504COM']),('EX',['503COM']),('CO',['426COM']),('EX',['snapshot'])]:
   ii,cc=self.direct(fixture(dt),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_selected_list_sqlite_failure_pending_without_fallback(self):
  def lookup(ids,day):
   if ids=={'504COM'}:raise sqlite3.OperationalError('synthetic504unavailable')
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',lookup):
   ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_source_or_target_duplicate_structure_is_not_known(self):
  for parent,tag,raw in [('Declaration','declarationType','EX'),(SHIP,'countryOfDestination','US')]:
   t=fixture();at(t,parent)['children'].append(node(tag,text=raw));ii,cc=self.direct(t)
   if parent=='Declaration':self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
   else:self.assertEqual([c['status'] for c in cc],['pending','pending','constraint','constraint']);self.assertEqual([i['path'] for i in ii],[target(2)])
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_exact_binding_and_formula_required_and_generic_fallback_retained(self):
  for path,key,value in [(TYPE,'codelist','13CMP'),(SOURCE,'source_page',130),(target(1),'rules',[]),(SHIP,'max',2)]:
   s=copy.deepcopy(SPEC);at(s['tree'],path)[key]=value;self.assertFalse(_r744_destination_binding(s));ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  s=copy.deepcopy(SPEC);s['rules']['R744LT']='unrelated';self.assertFalse(_r744_destination_binding(s));ii,cc=self.direct(fixture(),s);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertEqual(ii,[])
  ii,_=validate_codes(s,fixture('EX',('RS','DE','IT')));self.assertTrue(any(i['path']==SOURCE and '419COM' in i['message'] for i in ii))
 def test_r740_r743_independent_and_items_by_actual_indices(self):
  t=fixture('CO',('LT','DE','DE'));before=self.public(t);at(t,TYPE)['text']='EX';at(t,SHIP+'/GoodsItem[2]/goodsItemNumber[1]')['text']='20';after=self.public(t)
  for key in ['issues','field_conditions']:self.assertEqual([i for i in before[key] if i.get('rules') in [['R740LT'],['R743LT']]],[i for i in after[key] if i.get('rules') in [['R740LT'],['R743LT']]])
  self.check(t,['constraint']*3,(0,),'503COM')
 def test_one_type_change_restores_full_model_and_report_twice(self):
  t=fixture();old=copy.deepcopy(t);r=self.public(t);at(t,TYPE)['text']='EX';self.check(t,['constraint']*3,(0,),'503COM');at(t,TYPE)['text']='CO';self.assertEqual(t,old);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
