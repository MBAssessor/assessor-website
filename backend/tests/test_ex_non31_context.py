import unittest,copy
from datetime import date
from app.services import ex_office_context_validation as office
from test_ex_office_context_conditions import fixture,SPEC
from app.services.customs_forms import inspect
from app.services.ex_goods_validation import rows

class DatedNon31Tests(unittest.TestCase):
 def ref(self):return {'list_id':'446COM','on':date.today().isoformat(),'codes':['10','21','31'],'snapshot_sha256':'a'*64,'verified':True}
 def check(self,t,ref=None,**kw):
  old=copy.deepcopy(t);out=office.validate_office_context_conditions(SPEC,t,procedure_reference=ref,**kw);self.assertEqual(t,old);return out[1]
 def special(self,cs):return [c for c in cs if c['rules']==['R1236LT']]
 def test_valid_non31_resolves_only_special_rule(self):
  cs=self.check(fixture(procedure='10'),self.ref());self.assertTrue(all(c['status']=='constraint' for c in self.special(cs)))
  self.assertTrue(all(c['status']=='pending' for c in cs if c['rules']==['R731LT']))
 def test_no_reference_pending(self):self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure='10')))))
 def test_stale_reference_pending(self):
  r=self.ref();r['on']='2000-01-01';self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure='10'),r))))
 def test_31_remains_unresolved(self):self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure='31'),self.ref()))))
 def test_unknown_code_not_exempted(self):self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure='99'),self.ref()))))
 def test_missing_or_duplicate_not_exempted(self):
  for value in ('',None):self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure=value),self.ref()))))
 def test_bad_reference_not_exempted(self):
  for key,val in [('snapshot_sha256','bad'),('verified',False),('list_id','wrong'),('codes',['bad'])]:
   r=self.ref();r[key]=val;self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure='10'),r))))
 def test_missing_reference_list_pending(self):
  self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure='10'),self.ref(),unavailable_lists=['446COM']))))
 def test_mixed_31_not_exempted(self):
  t=fixture(procedure='10');s=rows(t,'GoodsShipment')[0];g=copy.deepcopy(rows(s,'GoodsItem')[0]);rows(rows(g,'Procedure')[0],'requestedProcedure')[0]['text']='31';s['children'].append(g)
  self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(t,self.ref()))))
 def test_existing_error_not_exempted(self):
  path='Declaration/GoodsShipment[1]/GoodsItem[1]/Procedure[1]/requestedProcedure[1]'
  self.assertTrue(all(c['status']=='pending' for c in self.special(self.check(fixture(procedure='10'),self.ref(),existing_issues=[{'path':path}]))))
 def test_schema_drift_pending(self):
  s=copy.deepcopy(SPEC);s['rules']['R1236LT']+=' drift'
  cs=office.validate_office_context_conditions(s,fixture(procedure='10'),procedure_reference=self.ref())[1]
  self.assertTrue(all(c['status']=='pending' for c in self.special(cs)))
 def test_runtime_dated_reference(self):
  ref=office.requested_procedure_reference();self.assertIsNotNone(ref);self.assertIn('10',ref['codes'])
  result=inspect(SPEC['id'],fixture(procedure='10'))
  self.assertTrue(all(c['status']=='constraint' for c in result['field_conditions'] if c['rules']==['R1236LT']))
if __name__=='__main__':unittest.main()
