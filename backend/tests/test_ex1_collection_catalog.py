from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from pathlib import Path
from app.services.customs_forms import profile,inspect,blank
from app.domain.document_register import ex1_collection_catalog as c

SPEC=profile(c.PROFILE)
def setv(tree,path,value):
 c._put(tree,SPEC['tree'],path.split('/'),value)
 return tree
def case():
 # Portable tests use the real supported profile, not case22 private documents.
 tree=blank(SPEC['tree']);setv(tree,'declarationType','EX');setv(tree,'additionalDeclarationType','A')
 setv(tree,'invoiceCurrency','EUR');setv(tree,'totalAmountInvoiced','100')
 return tree
def report(tree):return c.evaluate(SPEC,tree,inspect(c.PROFILE,tree))
def field(result,suffix):return next(r for r in result['rows'] if r['schema_path'].endswith(suffix))
class Ex1CatalogueTests(unittest.TestCase):
 def test_catalog_all_nodes_and_source_pins(self):
  catalog=c.build_catalog(SPEC);self.assertTrue(catalog['source']['verified']);self.assertEqual(catalog['entry_count'],303);self.assertEqual(catalog['field_count'],235)
 def test_plan_coverage_is_not_legal_coverage(self):
  catalog=c.build_catalog(SPEC);self.assertFalse(catalog['all_official_rules_implemented']);self.assertEqual(catalog['mapped_source_field_count'],catalog['non_system_field_count']);self.assertFalse(catalog['ready_for_submission'])
 def test_rule_continuations_not_lost(self):
  e=next(e for e in c.build_catalog(SPEC)['entries'] if e['schema_path'].endswith('/regionOfDispatch'));self.assertIn('R970LT',e['rule_ids'])
 def test_missing_security_required_EX(self):
  row=field(report(case()),'/security');self.assertEqual((row['requirement'],row['state']),('required','missing'))
 def test_CO_security_prohibited(self):
  t=case();next(n for n in t['children'] if n['tag']=='declarationType')['text']='CO';r=field(report(t),'/security');self.assertEqual(r['requirement'],'prohibited')
 def test_absent_optional_group_children_not_global_required(self):
  rows=report(case())['rows'];sub=[r for r in rows if '/AdditionalSupplyChainActor/' in r['schema_path']];self.assertTrue(sub);self.assertTrue(all(r['requirement']=='not_applicable' for r in sub))
 def test_statistical_value_requires_inputs_not_client_output(self):
  r=field(report(case()),'/statisticalValue');self.assertEqual(r['requirement'],'required');self.assertEqual(r['action'],'collect_calculation_inputs')
 def test_simplified_statistical_value_prohibited(self):
  t=case();next(n for n in t['children'] if n['tag']=='additionalDeclarationType')['text']='B';self.assertEqual(field(report(t),'/statisticalValue')['requirement'],'prohibited')
 def test_XML_exchange_rate_not_mandatory_daily_rate(self):
  r=field(report(case()),'/exchangeRate');self.assertEqual(r['requirement'],'optional');self.assertIn('contract_fixed_exchange_rate',r['source_kinds'])
 def test_no_number_or_origin_defaults(self):
  t=case();old=deepcopy(t);report(t);self.assertEqual(t,old)
 def test_present_is_not_verified_source(self):
  r=field(report(case()),'/invoiceCurrency');self.assertFalse(r['source_verified']);self.assertEqual(r['state'],'present')
 def test_source_pin_mismatch_blocks_transfer(self):
  t=case()
  with patch.object(c,'MANIFEST',Path('/nonexistent-ex1-catalog-source')):
   result=c.project_fields(SPEC,t,{'total_amount':{'value':'100','logical_document_id':'x','page':1}},inspect_fn=inspect,binding={})
   self.assertEqual(result[2]['status'],'blocked');self.assertEqual(result[0],t)
 def test_valid_reviewed_choice_projects_without_original_mutation(self):
  t=blank(SPEC['tree']);old=deepcopy(t)
  result=c.project_fields(SPEC,t,{'total_amount':{'value':'100','logical_document_id':'reviewed','page':1},'currency':{'value':'EUR','logical_document_id':'reviewed','page':1}},inspect_fn=inspect,binding={})
  self.assertEqual(result[2]['status'],'proposed');self.assertEqual(len(result[1]),2);self.assertEqual(t,old)
 def test_existing_value_conflict_preserved(self):
  t=case();old=deepcopy(t);result=c.project_fields(SPEC,t,{'total_amount':{'value':'200','logical_document_id':'reviewed','page':1}},inspect_fn=inspect,binding={})
  self.assertEqual(result[2]['status'],'blocked');self.assertEqual(result[0],old)
 def test_invalid_code_not_transferred(self):
  t=blank(SPEC['tree']);result=c.project_fields(SPEC,t,{'total_amount':{'value':'100','logical_document_id':'r','page':1},'currency':{'value':'ZZZ','logical_document_id':'r','page':1}},inspect_fn=inspect,binding={})
  self.assertEqual(result[2]['status'],'blocked');self.assertEqual(result[0],t)
 def test_deterministic_tasks_not_sent(self):
  a=report(case());b=report(case());self.assertEqual(a['tasks'],b['tasks']);self.assertTrue(all(t['sent'] is False for t in a['tasks']));self.assertFalse(a['ready_for_submission'])
 def test_other_profile_no_catalogue(self):
  self.assertIsNone(c.build_catalog({'id':'im-ie415'}))
 def test_unresolved_instruction_condition_not_optional(self):
  spec=deepcopy(SPEC)
  target=next(n for n in spec['tree']['children'] if n['tag']=='exchangeRate');target['status']='C'
  result=c.evaluate(spec,case(),{'field_conditions':[],'issues':[]})
  self.assertEqual(field(result,'/exchangeRate')['requirement'],'pending')
 def test_local_calculation_inputs_do_not_invent_zero(self):
  result=report(case());costs=[r for r in result['local_input_checks'] if r['id'] in ('01EK','02EK')]
  self.assertTrue(all(r['state']=='unknown' and r['value'] is None for r in costs))
  self.assertEqual(next(t for t in result['tasks'] if t['action']=='collect_calculation_inputs')['input_requirements'],result['local_input_checks'])
if __name__=='__main__':unittest.main()
