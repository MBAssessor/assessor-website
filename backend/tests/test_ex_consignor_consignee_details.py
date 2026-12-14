"""R613 explicit four groups; identification syntax is never EORI status."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
SHIP='Declaration/GoodsShipment[1]';CON=SHIP+'/Consignment[1]';ITEM=SHIP+'/GoodsItem[1]'
GROUPS=[CON+'/Consignor[1]',CON+'/Consignee[1]',ITEM+'/Consignor[1]',ITEM+'/Consignee[1]'];TARGETS=[g+'/'+tag+'[1]' for g in GROUPS for tag in ['name','Address']]
CANONICAL={re.sub(r'\[\d+\]','',p) for p in TARGETS}
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('rules')==['R613LT']],[c for c in r['field_conditions'] if c['rules']==['R613LT']]
def address():return node('Address',children=[node(tag,text=val) for tag,val in [('streetAndNumber','SYN-ST'),('city','SYN-CITY'),('country','LT')]])
def fixture(provided=False):
 t=document()
 for g in GROUPS:at(t,g,True)['children']=[node('identificationNumber',text='LT1')] if provided else [node('name',text='SYN-NAME'),address()]
 return t
class TestConsignorConsigneeDetails(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,existing=()):
  b=copy.deepcopy(t);ii,cc,cov=validate_conditions(spec,t,existing);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def test_four_direct_bindings_original430431(self):
  for provided,status in [(False,'required'),(True,'prohibited')]:
   ii,cc=only(self.public(fixture(provided)));self.assertEqual(ii,[]);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertTrue(all(c['status']==status and c['source_pages']==[430,431] for c in cc))
 def test_missing_identifier_requires_both_targets_each_group(self):
  for g in GROUPS:
   t=fixture();at(t,g)['children']=[];ii,cc=only(self.public(t));self.assertEqual({i['path'] for i in ii},{g+'/name[1]',g+'/Address[1]'});self.assertTrue(all(c['status']=='required' for c in cc))
 def test_provided_syntax_prohibits_targets_each_group_without_EORI_claim(self):
  for g in GROUPS:
   t=fixture(True);at(t,g)['children'].extend([node('name',text='SYN-NAME'),address()]);ii,cc=only(self.public(t));self.assertEqual({i['path'] for i in ii},{g+'/name[1]',g+'/Address[1]'});self.assertTrue(all(c['status']=='prohibited' for c in cc));self.assertTrue(all('ne EORI' in c['reason'] for c in cc))
 def test_empty_whitespace_invalid_identifiers_pending_each_group(self):
  for g in GROUPS:
   for raw in ['', ' ','\t',' LT1','LT1 ','lt1','L1','LT','LT'+'1'*16,'LTé']:
    t=fixture(True);at(t,g+'/identificationNumber[1]')['text']=raw;ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']==('pending' if c['path'].startswith(g+'/') else 'prohibited') for c in cc))
 def test_name_required_empty_and_whitespace_content_separate(self):
  for g in GROUPS:
   for raw in ['', ' ','\t']:
    t=fixture();at(t,g+'/name[1]')['text']=raw;r=self.public(t);ii,cc=only(r);self.assertEqual([i['path'] for i in ii],[g+'/name[1]']);self.assertEqual(at(t,g+'/name[1]')['text'],raw)
 def test_empty_Address_canonical_usage_pending_no_XML_claim(self):
  for provided in [False,True]:
   for g in GROUPS:
    t=fixture(provided);at(t,g+'/Address[1]',True)['children']=[];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(next(c['status'] for c in cc if c['path']==g+'/Address[1]'),'pending')
 def test_incomplete_Address_group_presence_not_content_pass(self):
  t=fixture();at(t,GROUPS[0]+'/Address[1]')['children']=[node('city',text='SYN-CITY')];r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['path'].startswith(GROUPS[0]+'/Address[1]') for i in r['issues']))
 def test_duplicate_identifier_pending_public422(self):
  for g in GROUPS:
   t=fixture(True);at(t,g)['children'].append(node('identificationNumber',text='LT2'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].startswith(g+'/')))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_duplicate_name_Address_actual_index2_pending(self):
  for g in GROUPS:
   for tag in ['name','Address']:
    t=fixture();at(t,g)['children'].append(copy.deepcopy(at(t,g+'/'+tag+'[1]')));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertIn(g+'/'+tag+'[2]',{c['path'] for c in cc});self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].rsplit('/',1)[0]==g and c['path'].rsplit('/',1)[1].split('[')[0]==tag))
    with self.assertRaises(HTTPException) as x:self.public(t)
    self.assertEqual(x.exception.status_code,422)
 def test_max1_party_shipment_consignment_ambiguity(self):
  for p in [GROUPS[0],SHIP,CON]:
   t=fixture();at(t,p.rsplit('/',1)[0])['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].startswith(p.rsplit('[',1)[0])))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_repeated_GoodsItem_actual_indices_independent(self):
  t=fixture();g=copy.deepcopy(at(t,ITEM));rows(g,'goodsItemNumber')[0]['text']='2';at(t,SHIP)['children'].append(g);p=SHIP+'/GoodsItem[2]/Consignee[1]';at(t,p)['children'].append(node('identificationNumber',text='LT2'));ii,cc=only(self.public(t));self.assertEqual({i['path'] for i in ii},{p+'/name[1]',p+'/Address[1]'});self.assertEqual(len(cc),12)
 def test_absent_parties_no_inheritance_R645_placeholder_independent(self):
  t=document();self.assertEqual(only(self.public(t)),([],[]));t=fixture(True);at(t,'Declaration/Exporter[1]/identificationNumber[1]',True)['text']='LT999999999999999';at(t,GROUPS[0]+'/identificationNumber[1]')['text']='LT999999999999999';r=self.public(t);self.assertTrue(any(c['rules']==['R645LT'] and c['status']=='required' and c['path'].startswith('Declaration/Exporter') for c in r['field_conditions']));self.assertTrue(all(c['status']=='prohibited' for c in only(r)[1]));self.assertFalse(any(c['rules']==['R613LT'] and c['path'].startswith('Declaration/Exporter') for c in r['field_conditions']))
 def test_unpinned_criterion_facets_invalid_dependency_pending(self):
  t=fixture(True);s=copy.deepcopy(SPEC);s['rules']['R613LT']='unconfirmed';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  ii,cc=self.direct(t,existing=[dict(path=GROUPS[0]+'/identificationNumber[1]')]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].startswith(GROUPS[0]+'/')));self.assertTrue(all(c['status']=='prohibited' for c in cc if not c['path'].startswith(GROUPS[0]+'/')))
  with patch('app.services.ex_conditional_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='prohibited' for c in cc))
 def test_two_full_restores_and_wrong_profile(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,GROUPS[0]+'/identificationNumber[1]',True)['text']='LT1';self.assertNotEqual(self.public(t),r);at(t,GROUPS[0])['children']=[n for n in at(t,GROUPS[0])['children'] if n['tag']!='identificationNumber'];self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
