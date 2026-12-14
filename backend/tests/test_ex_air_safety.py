import copy,unittest
from unittest.mock import patch
from app.services.customs_forms import blank,profile
from app.services.ex_security_validation import validate_security_conditions
from test_ex_goods_validation import put_at

SPEC=profile('ex-ie515-3.10');CON='GoodsShipment[1]/Consignment[1]'
def sample(countries=(),carrier=False):
 t=blank(SPEC['tree'])
 for path,value in [('additionalDeclarationType','A'),('security','2'),(CON+'/modeOfTransportAtBorder','4'),(CON+'/inlandModeOfTransport','4')]:put_at(t,path,value)
 if carrier:put_at(t,CON+'/Carrier[1]/identificationNumber','LTTESTAIR123')
 for i,country in enumerate(countries,1):
  put_at(t,CON+f'/CountryOfRoutingOfConsignment[{i}]/sequenceNumber',str(i))
  put_at(t,CON+f'/CountryOfRoutingOfConsignment[{i}]/country',country)
 return t
class AirSafetyTests(unittest.TestCase):
 def check(self,t):
  old=copy.deepcopy(t)
  with patch('app.services.ex_security_validation.dated_lists',return_value=({'428COM':{'0','2'},'463COM':{'D'},'419COM':{'LT','UZ','FR'}},[])):
   result=validate_security_conditions(SPEC,t,on='2026-10-31')
  self.assertEqual(old,t);return result
 def test_air_does_not_waive_carrier(self):
  issues,_,_=self.check(sample(['LT','UZ']))
  self.assertTrue(any('R761LT' in i['rules'] for i in issues))
 def test_air_does_not_waive_route(self):
  issues,_,_=self.check(sample(carrier=True))
  self.assertTrue(any('R778LT' in i['rules'] for i in issues))
 def test_LT_and_destination_preserved_no_overflight_guess(self):
  t=sample(['LT','UZ'],True);issues,_,_=self.check(t)
  self.assertFalse(any(set(i['rules'])&{'R761LT','R778LT'} for i in issues))
  routes=[n for s in t['children'] if s['tag']=='GoodsShipment' for c in s['children'] if c['tag']=='Consignment' for n in c['children'] if n['tag']=='CountryOfRoutingOfConsignment']
  self.assertEqual([next(c['text'] for c in n['children'] if c['tag']=='country') for n in routes],['LT','UZ'])
 def test_non_LT_source_not_replaced_by_LT(self):
  t=sample(['FR','UZ'],True);self.check(t)
  self.assertNotIn('LT',str([c['text'] for s in t['children'] if s['tag']=='GoodsShipment' for con in s['children'] if con['tag']=='Consignment' for n in con['children'] if n['tag']=='CountryOfRoutingOfConsignment' for c in n['children'] if c['tag']=='country']))
if __name__=='__main__':unittest.main()
