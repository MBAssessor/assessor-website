"""Original address TP rules: report unresolved date context, never assume activation."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,ADDRESS_TP_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows,fixture as broader_fixture
from test_ex_location_identification import node
GROUPS=['Declaration/Exporter[1]/Address[1]','Declaration/Declarant[1]/Address[1]','Declaration/GoodsShipment[1]/Consignment[1]/Consignee[1]/Address[1]','Declaration/GoodsShipment[1]/GoodsItem[1]/Consignee[1]/Address[1]']
TARGETS=[g+'/'+t+'[1]' for g in GROUPS for t in ['streetAndNumber','postcode']]
RULES=[['R733LT'],['R735LT']]
def fixture():
 t=document()
 for g in GROUPS:
  a=at(t,g,True);a['children']=[node('streetAndNumber',text='Sintetine1'),node('postcode',text='SYN1'),node('city',text='Vilnius'),node('country',text='LT')]
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES],[c for c in r['field_conditions'] if c['rules'] in RULES]
class TestAddressContentPending(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(ADDRESS_TP_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(SPEC,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def test_eight_direct_bindings_pending_with_full_original_pages(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertEqual(len(cc),8);self.assertTrue(all(c['status']=='pending' and 'validavimo data <= TPendDate' in c['reason'] and c['source_pages']==([449,450] if c['rules']==['R733LT'] else [450]) for c in cc))
 def test_each_field_over_conditional_limit_not_false_active_error(self):
  for p in TARGETS:
   t=fixture();at(t,p)['text']='Ab'*18 if 'streetAndNumber' in p else '1234567890';ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_conditional_boundary_lengths_under_equal_over_not_inactive_pass(self):
  for tag,ns in [('streetAndNumber',[34,35,36]),('postcode',[8,9,10])]:
   for n in ns:
    t=fixture();rows(at(t,GROUPS[0]),tag)[0]['text']=('Ab'*40)[:n];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_native_max70_and17_errors_remain_separate(self):
  for tag,n in [('streetAndNumber',71),('postcode',18)]:
   t=fixture();rows(at(t,GROUPS[0]),tag)[0]['text']=('Ab'*40)[:n];r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['path']==GROUPS[0]+'/'+tag+'[1]' and i.get('kind')!='conditional' for i in r['issues']))
 def test_missing_blank_controls_unicode_and_raw_edges_preserved(self):
  for raw in [None,'',' \t\r\n',' André ','LT-001','地址','A\u0301','A\x00B']:
   for tag in ['streetAndNumber','postcode']:
    t=fixture();a=at(t,GROUPS[0])
    if raw is None:a['children']=[c for c in a['children'] if c['tag']!=tag]
    else:rows(a,tag)[0]['text']=raw
    ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_absent_address_no_synthetic_field_empty_present_group_pending(self):
  self.assertEqual(only(self.public(document())),([],[]))
  t=fixture();at(t,GROUPS[0])['children']=[];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(len(cc),8)
 def test_duplicate_raw_fields_indexed_pending_direct_public422(self):
  for tag in ['streetAndNumber','postcode']:
   t=fixture();a=at(t,GROUPS[0]);a['children'].insert(1,copy.deepcopy(rows(a,tag)[0]));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),9);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertIn(GROUPS[0]+'/'+tag+'[2]',{c['path'] for c in cc})
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_duplicate_max1_ancestor_pending_public422_and_both_rows(self):
  for p in [GROUPS[0],'Declaration/Declarant[1]']:
   t=fixture();parent='/'.join(p.split('/')[:-1]);at(t,parent)['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),10)
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_actual_second_goods_item_separate_index_preserves_first(self):
  t=fixture();s=at(t,'Declaration/GoodsShipment[1]');second=copy.deepcopy(at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]'));rows(second,'goodsItemNumber')[0]['text']='2';s['children'].append(second);at(t,GROUPS[3].replace('GoodsItem[1]','GoodsItem[2]')+'/postcode[1]')['text']='1234567890';ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(len(cc),10);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_no_inheritance_to_consignor_location_names_reference_numbers(self):
  t=broader_fixture(True);ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertTrue(all(c['status']=='pending' for c in cc))
  t=fixture();rows(at(t,'Declaration/Declarant[1]'),'name')[0]['text']='Ab'*18;ii,cc=only(self.public(t));self.assertTrue(all('/name[' not in c['path'] for c in cc))
 def test_country_codelists_today_not_validated_TPendDate(self):
  for raw in ['LT','HR','ZZ','']:
   t=fixture();rows(at(t,GROUPS[0]),'country')[0]['text']=raw;self.assertTrue(all(c['status']=='pending' for c in only(self.public(t))[1]))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_R720_requiredness_and_two_whole_restores_remain_independent(self):
  t=fixture();a=at(t,GROUPS[0]);a['children']=[c for c in a['children'] if c['tag']!='postcode'];r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['rules']==['R720LT'] and i['path']==TARGETS[1] for i in r['issues']))
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[0])['text']='Ab'*36;r2=self.public(t);self.assertNotEqual(r2,r);at(t,TARGETS[0])['text']='Sintetine1';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))

