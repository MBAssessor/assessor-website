"""R747 known17CMP positive branch only; no Warehouse ELSE/empty-use policy."""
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
from test_ex_transaction_positive_prohibition import fixture as base,AD,proc,SHIP
DT='Declaration/declarationType[1]';TARGET=SHIP+'/Warehouse[1]'
def in_scope(p):return '/Warehouse[' in p
def fixture(ad='A',dt='EX',requested=('10','10'),warehouse=True):
 t=base(ad,requested,source=None)
 if dt is None:remove(t,DT)
 else:at(t,DT,True)['text']=dt
 if warehouse:at(t,TARGET,True)['children']=[node('type',text='R'),node('identifier',text='SYN-WH-001')]
 elif rows(at(t,SHIP),'Warehouse'):remove(t,TARGET)
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R747LT']],[c for c in r['field_conditions'] if c['rules']==['R747LT']]
class TestWarehouseProhibition(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status='prohibited',errors=1):
  r=self.public(t);ii,cc=only(r);self.assertEqual([c['status'] for c in cc],[status]);self.assertEqual([c['path'] for c in cc],[TARGET]);self.assertEqual(len(ii),errors);self.assertEqual(cc[0]['source_pages'],[455]);return r
 def test_all_five_known_positive_additional_types(self):
  for ad in ['B','C','E','F','R']:self.check(fixture(ad))
 def test_other_five_known_types_do_not_activate_ELSE(self):
  for ad in ['A','D','X','Y','Z']:self.check(fixture(ad),'optional',0)
 def test_raw_missing_empty_unknown_nonexact_not_known_false(self):
  for raw in [None,'',' ','\t',' B','B ','b','BB','U','V','?']:self.check(fixture(raw),'pending',0)
 def test_positive_independent_declaration_or_procedure_unknown(self):
  for dt in [None,'','XX',' CO']:self.check(fixture('R',dt,('XX',None)))
 def test_CO_and_requested_previous_do_not_activate_requiredness(self):
  for requested in [('76','10'),('10','77')]:self.check(fixture('A','CO',requested),'required',0)
  t=fixture('A',warehouse=False);at(t,proc(1,'previousProcedure'))['text']='71';self.check(t,'required',1)
 def test_optional_absent_group_no_issue_or_requiredness(self):
  self.check(fixture('B',warehouse=False),'prohibited',0);self.check(fixture(warehouse=False),'optional',0)
 def test_empty_and_whitespace_only_usage_pending(self):
  for fields in [[],[node('type',text='')],[node('identifier',text=' \t')],[node('type',text=''),node('identifier',text='')]]:
   t=fixture('B');at(t,TARGET)['children']=fields;self.check(t,'pending',0)
 def test_either_existing_nonblank_leaf_used_independent_content_validity(self):
  for fields in [[node('type',text='?')],[node('identifier',text='SYN-only')],[node('identifier',text='X'*36)]]:
   t=fixture('B');at(t,TARGET)['children']=fields;r=self.check(t);self.assertTrue(any(i.get('kind')!='conditional' and '/Warehouse[' in i['path'] for i in r['issues']))
 def test_existing_generic_codelist_and_length_diagnostics_preserved(self):
  t=fixture('B');at(t,TARGET+'/type[1]')['text']='?';r=self.check(t);self.assertTrue(any('475COM' in i['message'] for i in r['issues'] if i.get('rules')!=['R747LT']))
  at(t,TARGET+'/identifier[1]')['text']='X'*36;r=self.check(t);self.assertTrue(any('35' in i['message'] for i in r['issues'] if '/identifier' in i['path']))
 def test_source_combination_diagnostics_do_not_hide_own_membership(self):
  t=fixture('B');diags=[dict(path=AD,rules=['R971LT'],message='Procedūra nesuderinama su deklaracijos tipu ir papildomu tipu (30LT).')];b=copy.deepcopy(diags);ii,cc=self.direct(t,existing_issues=diags);self.assertEqual(diags,b);self.assertEqual(cc[0]['status'],'prohibited');self.assertEqual(len(ii),1)
 def test_duplicate_source_direct_pending_public422(self):
  t=fixture();t['children'].append(node('additionalDeclarationType',text='B'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  with self.assertRaises(HTTPException) as ex:self.public(t)
  self.assertEqual(ex.exception.status_code,422)
 def test_duplicate_or_ambiguous_group_pending(self):
  for mode in ['group','leaf','child','unknown','text']:
   t=fixture('B');g=at(t,TARGET)
   if mode=='group':at(t,SHIP)['children'].append(copy.deepcopy(g))
   elif mode=='leaf':g['children'].append(node('type',text='S'))
   elif mode=='child':g['children'][0]['children']=[node('unknown',text='x')]
   elif mode=='unknown':g['children'].append(node('unknown',text='x'))
   else:g['text']='x'
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_only_17CMP_or_snapshot_unavailability_blocks_source(self):
  for unavailable in ['17CMP','snapshot']:self.assertEqual(self.direct(fixture('B'),unavailable_lists=[unavailable])[1][0]['status'],'pending')
  for unrelated in ['475COM','426COM','446COM','445COM']:self.assertEqual(self.direct(fixture('B'),unavailable_lists=[unrelated])[1][0]['status'],'prohibited')
 def test_new_source_read_failure_pending_without_changing_older_calls(self):
  def fail_new(ids,day):
   frame=pyinspect.currentframe().f_back
   while frame:
    if frame.f_code.co_name=='warehouse_positive_prohibition':raise sqlite3.OperationalError('synthetic new source unavailable')
    frame=frame.f_back
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',side_effect=fail_new):self.assertEqual(self.direct(fixture('B'))[1][0]['status'],'pending')
 def test_exact_profile_and_original_catalog_binding_guards(self):
  for path,key,val in [('Declaration/GoodsShipment/Warehouse','max',2),('Declaration/additionalDeclarationType','codelist','426COM'),('Declaration/GoodsShipment/Warehouse/type','source_page',131)]:
   spec=copy.deepcopy(SPEC);n=spec['tree']
   for tag in path.split('/')[1:]:n=next(c for c in n['children'] if c['tag']==tag)
   n[key]=val;ii,cc=self.direct(fixture('B'),spec);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  spec=copy.deepcopy(SPEC);spec['rules']['R747LT']='synthetic incompatible formula';self.assertEqual(self.direct(fixture('B'),spec)[1][0]['status'],'pending')
 def test_one_source_mutation_and_two_exact_full_response_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.check(t,'optional',0);at(t,AD)['text']='R';self.check(t);t=copy.deepcopy(b);self.assertEqual(self.public(t),r);at(t,AD)['text']='R';self.check(t);t=copy.deepcopy(b);self.assertEqual(self.public(t),r)

 def test_required_warehouse_unknown_previous_and_missing_code_list_are_not_false(self):
  t=fixture('A',warehouse=False);at(t,proc(1,'previousProcedure'))['text']='71';self.check(t,'required',1)
  t=fixture('A',warehouse=False);at(t,proc(1,'previousProcedure'))['text']='';self.check(t,'pending',0)
  t=fixture('A',warehouse=False);ii,cc=self.direct(t,unavailable_lists=['445COM']);self.assertEqual(cc[0]['status'],'pending')
  t=fixture('B',warehouse=False);ii,cc=self.direct(t,unavailable_lists=['445COM']);self.assertEqual(cc[0]['status'],'prohibited')
