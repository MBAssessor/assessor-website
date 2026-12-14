from copy import deepcopy
import unittest
from app.services.export_security_policy import evaluate

FID='ex-ie515-3.10';REF={'list_id':'428COM','code':'2'}
def tree(kind='EX',security=''):
 return {'tag':'Declaration','children':[{'tag':'declarationType','text':kind,'children':[]},{'tag':'security','text':security,'children':[]}]}
class SecurityPolicyTests(unittest.TestCase):
 def test_export_empty_proposes2_not_readiness(self):
  r=evaluate(FID,tree(),REF);self.assertEqual(r['value'],'2');self.assertEqual(r['status'],'proposed');self.assertFalse(r['ready_for_submission']);self.assertFalse(r['external_coverage_verified'])
 def test_no_source_text_is_not_an_exemption(self):
  self.assertFalse(evaluate(FID,tree(),REF)['policy']['automatic_zero'])
 def test_existing_zero_preserved_requires_basis(self):
  r=evaluate(FID,tree(security='0'),REF);self.assertEqual(r['value'],'0');self.assertEqual(r['status'],'preserved');self.assertEqual(r['fields'],[]);self.assertFalse(r['external_coverage_verified'])
 def test_existing_two_preserved(self):
  self.assertEqual(evaluate(FID,tree(security='2'),REF)['fields'],[])
 def test_CO_not_autofilled_or_cleared(self):
  t=tree('CO','2');old=deepcopy(t);self.assertEqual(evaluate(FID,t,REF)['status'],'not_applicable');self.assertEqual(t,old)
 def test_other_profiles_not_changed(self):
  self.assertEqual(evaluate('im-ie415',tree(),REF)['status'],'not_applicable')
 def test_unknown_type_todo_except_explicit_new_proposal_default(self):
  self.assertEqual(evaluate(FID,tree(''),REF)['status'],'todo');self.assertEqual(evaluate(FID,tree(''),REF,proposal_mode=True)['value'],'2')
 def test_other_type_is_not_export(self):
  self.assertEqual(evaluate(FID,tree('IM'),REF)['status'],'todo')
 def test_classifier_unavailable_no_default(self):
  self.assertEqual(evaluate(FID,tree(),None)['status'],'todo')
 def test_invalid_existing_code_not_replaced(self):
  self.assertEqual(evaluate(FID,tree(security='9'),REF)['status'],'todo')
 def test_duplicate_group_not_collapsed(self):
  t=tree();t['children'].append(t['children'][1]);self.assertEqual(evaluate(FID,t,REF)['status'],'todo')
 def test_input_is_immutable(self):
  t=tree();old=deepcopy(t);evaluate(FID,t,REF);self.assertEqual(t,old)
if __name__=='__main__':unittest.main()
