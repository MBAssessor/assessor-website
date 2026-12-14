"""Official R720 applies to EX1 recipients; no local blanket waiver."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from app.services.customs_forms import profile,blank,inspect
from app.services.ex_party_validation import validate_party_conditions
from app.domain.preparation.declaration_proposal import _set_leaf
SPEC=profile('ex-ie515-3.10');ROOT=('GoodsShipment','Consignment','Consignee','Address')
def fixture(kind='EX',procedure='10',role=ROOT,postcode=None,country='UZ'):
 t=blank(SPEC['tree'])
 for path,v in [(('declarationType',),kind),(('GoodsShipment','GoodsItem','Procedure','requestedProcedure'),procedure),((*role,'country'),country),((*role,'streetAndNumber'),'TEST STREET'),((*role,'city'),'TEST CITY')]:_set_leaf(t,SPEC['tree'],path,v)
 if postcode is not None:_set_leaf(t,SPEC['tree'],(*role,'postcode'),postcode)
 return t
def result(t,**kw):return validate_party_conditions(SPEC,t,**kw)
def postal(cs):return [c for c in cs if c['path'].endswith('/postcode[1]') and '/Consignee[' in c['path']]
class Ex1PostcodeTests(unittest.TestCase):
 def test_UZ_recipient_required(self):
  t=fixture();old=deepcopy(t);ii,cc,_=result(t)
  self.assertTrue(any(c['status']=='required' for c in postal(cc)))
  self.assertTrue(any('postcode' in i['path'] and i['rules']==['R720LT'] for i in ii));self.assertEqual(t,old)
  self.assertFalse(any(any(r.startswith('LOCAL_') for r in c['rules']) for c in cc))
 def test_item_recipient_same_rule(self):
  ii,cc,_=result(fixture(role=('GoodsShipment','GoodsItem','Consignee','Address')))
  self.assertTrue(any(c['status']=='required' for c in postal(cc)));self.assertTrue(any('postcode' in i['path'] for i in ii))
 def test_other_procedure_not_waived(self):
  self.assertTrue(any('postcode' in i['path'] for i in result(fixture(procedure='31'))[0]))
 def test_other_declaration_type_not_waived(self):
  self.assertTrue(any('postcode' in i['path'] for i in result(fixture(kind='CO'))[0]))
 def test_exporter_unchanged(self):
  self.assertTrue(any('postcode' in i['path'] for i in result(fixture(role=('Exporter','Address')))[0]))
 def test_existing_value_not_rewritten(self):
  t=fixture(postcode='TEST-123');old=deepcopy(t);ii,_,_=result(t)
  self.assertFalse(any('postcode' in i['path'] for i in ii));self.assertEqual(t,old)
 def test_invalid_filled_format_still_reported(self):
  self.assertTrue(any('postcode' in i['path'] and i.get('kind')!='conditional' for i in inspect(SPEC['id'],fixture(postcode='X'*80))['issues']))
 def test_missing_procedure_does_not_remove_postal_rule(self):
  self.assertTrue(any('postcode' in i['path'] for i in result(fixture(procedure=''))[0]))
 def test_official_exception_optional(self):
  with patch('app.services.ex_party_validation.dated_lists',return_value=({'515COM':{'UZ'}},[])):
   ii,cc,_=result(fixture());self.assertTrue(all(c['status']=='optional' for c in postal(cc)));self.assertFalse(any('postcode' in i['path'] for i in ii))
 def test_unavailable_list_pending(self):
  with patch('app.services.ex_party_validation.dated_lists',return_value=({},['515COM'])):
   ii,cc,_=result(fixture());self.assertTrue(all(c['status']=='pending' for c in postal(cc)));self.assertFalse(any('postcode' in i['path'] for i in ii))
 def test_unknown_country_pending(self):
  ii,cc,_=result(fixture(country=''));self.assertTrue(all(c['status']=='pending' for c in postal(cc)))
 def test_invalid_country_pending(self):
  path='Declaration/GoodsShipment[1]/Consignment[1]/Consignee[1]/Address[1]/country[1]'
  _,cc,_=result(fixture(country='ZZ'),existing_issues=[{'path':path}]);self.assertTrue(all(c['status']=='pending' for c in postal(cc)))
if __name__=='__main__':unittest.main()
