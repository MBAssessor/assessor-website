import copy,unittest
from unittest.mock import patch
from app.services.customs_forms import blank,profile,inspect
from app.services.ex_security_validation import validate_security_conditions as validate
from test_ex_goods_validation import put_at

SPEC=profile('ex-ie515-3.10')
CON='GoodsShipment[1]/Consignment[1]'
ITEM='GoodsShipment[1]/GoodsItem'
def tree(kind='A',security='2'):
 t=blank(SPEC['tree']);put_at(t,'additionalDeclarationType',kind);put_at(t,'security',security)
 put_at(t,CON+'/grossMass','1')
 return t
def pay(t,parent,method):put_at(t,parent+'/TransportCharges[1]/methodOfPayment',method)

class SafetyTests(unittest.TestCase):
 def setUp(self):
  self.mock=patch('app.services.ex_security_validation.dated_lists',return_value=({'428COM':{'0','2'},'463COM':{'A','D'},'419COM':{'LT','TR','UZ'}},[]));self.mock.start();self.addCleanup(self.mock.stop)
 def check(self,t,**kw):
  before=copy.deepcopy(t);out=validate(SPEC,t,on='2026-10-31',**kw);self.assertEqual(before,t);return out
 def test_A_missing_carrier(self):
  issues,conditions,_=self.check(tree());self.assertTrue(any('Carrier' in i['path'] and i['rules']==['R761LT'] for i in issues))
  self.assertTrue(any(c['path'].endswith('/Carrier[1]') and c['status']=='required' for c in conditions))
 def test_A_carrier_ok(self):
  t=tree();put_at(t,CON+'/Carrier[1]/identificationNumber','LTUZ0000000014275')
  self.assertFalse(any('R761LT' in x['rules'] for x in self.check(t)[0]))
 def test_missing_additional_pending(self):
  _,cs,_=self.check(tree(''));self.assertTrue(any(c['rules']==['R761LT'] and c['status']=='pending' for c in cs))
 def test_non_A_carrier_not_forced(self):
  self.assertFalse(any('R761LT' in x['rules'] for x in self.check(tree('D'))[0]))
 def test_unknown_transition_is_pending(self):
  _,cs,_=self.check(tree(),transition_end=None);self.assertTrue(any(c['rules']==['R778LT'] and c['status']=='pending' for c in cs))
 def test_bad_transition_is_pending(self):
  _,cs,_=self.check(tree(),transition_end='bad');self.assertTrue(any(c['rules']==['R778LT'] and c['status']=='pending' for c in cs))
 def test_boundary_not_required(self):
  _,cs,_=self.check(tree(),transition_end='2026-10-31');self.assertTrue(any(c['rules']==['R778LT'] and c['status']=='optional' for c in cs))
 def test_after_boundary_missing_route(self):
  issues,_,_=self.check(tree(),transition_end='2026-10-30');self.assertTrue(any('R778LT' in x['rules'] for x in issues))
 def test_blank_route_does_not_count(self):
  t=tree();put_at(t,CON+'/CountryOfRoutingOfConsignment[1]/country','')
  self.assertTrue(any('R778LT' in x['rules'] for x in self.check(t,transition_end='2026-10-30')[0]))
 def test_route_supplied_meets_required(self):
  t=tree();put_at(t,CON+'/CountryOfRoutingOfConsignment[1]/country','LT')
  self.assertFalse(any('R778LT' in x['rules'] for x in self.check(t,transition_end='2026-10-30')[0]))
 def test_security0_no_forced_route(self):
  _,cs,_=self.check(tree(security='0'));self.assertTrue(any(c['rules']==['R778LT'] and c['status']=='optional' for c in cs))
 def test_unknown_security_pending(self):
  _,cs,_=self.check(tree(security='9'));self.assertTrue(any(c['rules']==['R778LT'] and c['status']=='pending' for c in cs))
 def test_payment_is_not_universally_required(self):
  self.assertFalse(any('R902LT' in i['rules'] for i in self.check(tree())[0]))
 def test_simplified_prohibits_both_levels(self):
  for kind in ('B','C','E','F'):
   t=tree(kind);pay(t,CON,'D');pay(t,ITEM+'[1]','A')
   self.assertEqual(2,sum('R902LT' in i['rules'] for i in self.check(t)[0]))
 def test_header_item_conflict(self):
  t=tree();pay(t,CON,'D');pay(t,ITEM+'[1]','A')
  self.assertTrue(any('R902LT' in x['rules'] and 'GoodsItem' in x['path'] for x in self.check(t)[0]))
 def test_empty_header_not_used(self):
  t=tree();pay(t,CON,'');pay(t,ITEM+'[1]','A')
  self.assertFalse(any('R902LT' in x['rules'] for x in self.check(t)[0]))
 def test_duplicate_all_item_payment(self):
  t=tree();pay(t,ITEM+'[1]','D');pay(t,ITEM+'[2]','D')
  self.assertEqual(2,sum('R903LT' in x['rules'] for x in self.check(t)[0]))
 def test_different_item_payment_allowed(self):
  t=tree();pay(t,ITEM+'[1]','D');pay(t,ITEM+'[2]','A')
  self.assertFalse(any('R903LT' in x['rules'] for x in self.check(t)[0]))
 def test_missing_item_payment_not_copied(self):
  t=tree();pay(t,ITEM+'[1]','D');pay(t,ITEM+'[2]','')
  issues,cs,_=self.check(t);self.assertFalse(any('R903LT' in x['rules'] for x in issues))
  self.assertTrue(any(c['rules']==['R903LT'] and c['status']=='pending' for c in cs))
 def test_runtime_uses_verified_default(self):
  issues,cs,cov=self.check(tree())
  self.assertTrue(cov['transition_end_source_verified'])
  self.assertEqual(cov['transition_end'],'2025-12-14')
  self.assertTrue(any(c['rules']==['R778LT'] and c['status']=='required' for c in cs))
 def test_real_cutover_boundary(self):
  t=tree()
  for day,expected in [('2025-12-13','optional'),('2025-12-14','optional'),('2025-12-15','required')]:
   _,cs,_=validate(SPEC,t,on=day)
   self.assertTrue(any(c['rules']==['R778LT'] and c['status']==expected for c in cs))
 def test_override_is_not_official_source(self):
  _,_,cov=self.check(tree(),transition_end='2020-01-01')
  self.assertFalse(cov['transition_end_source_verified'])
  self.assertIsNone(cov['transition_source'])
 def test_other_profile_ignored(self):
  self.assertEqual([],validate({'id':'other'},tree())[0])
 def test_catalogue_uses_plain_label(self):
  from app.domain.document_register.ex1_collection_catalog import evaluate
  t=tree();report=evaluate(SPEC,t,inspect(SPEC['id'],t))
  self.assertTrue(any(c['label']=='Maršruto šalys' for c in inspect(SPEC['id'],t)['field_conditions']))
 def test_inspect_wiring(self):
  r=inspect(SPEC['id'],tree());self.assertIn('R761LT',r['conditional_checks']['rules'])
  self.assertTrue(any(c['rules']==['R778LT'] and c['status']=='required' for c in r['field_conditions']))
  self.assertFalse(r['ready_for_submission'])

if __name__=='__main__':unittest.main()
