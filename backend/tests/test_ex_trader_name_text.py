"""Six original trader-name bindings; content is independent of requiredness/TP."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,EXTRA_CHARACTERS,CONTACT_TEXT_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
GROUPS=['Declaration/Exporter[1]','Declaration/Declarant[1]','Declaration/GoodsShipment[1]/Consignment[1]/Consignor[1]','Declaration/GoodsShipment[1]/Consignment[1]/Consignee[1]','Declaration/GoodsShipment[1]/GoodsItem[1]/Consignor[1]','Declaration/GoodsShipment[1]/GoodsItem[1]/Consignee[1]']
TARGETS=[g+'/name[1]' for g in GROUPS]
CANONICAL={re.sub(r'\[\d+\]','',p) for p in TARGETS}
RULES=[['R580LT'],['R596LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES and in_scope(i['path'])],[c for c in r['field_conditions'] if c['rules'] in RULES and in_scope(c['path'])]
def fixture():
 t=document()
 for g in GROUPS:
  n=at(t,g,True)
  if rows(n,'name'):rows(n,'name')[0]['text']='Synthetic Trader'
  else:n['children'].insert(0,node('name',text='Synthetic Trader'))
 return t
class TestTraderNameText(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(CONTACT_TEXT_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def raw(self,v,a=0,b=0):
  t=fixture();at(t,TARGETS[0])['text']=v;ii,cc=only(self.public(t));self.assertEqual(len(cc),12);self.assertEqual(sum(i['path']==TARGETS[0] and i['rules']==['R580LT'] for i in ii),a);self.assertEqual(sum(i['path']==TARGETS[0] and i['rules']==['R596LT'] for i in ii),b);return ii,cc
 def test_six_exact_bindings12_conditions_source_pages_and_partial_contract(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual(len(cc),12);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertTrue(all(c['status']=='constraint' and c['source_pages']==([425] if c['rules']==['R580LT'] else [427,428]) for c in cc))
 def test_each_binding_separate_whitespace_and_charset(self):
  for p in TARGETS:
   for v,rule in [(' A','R580LT'),('André','R596LT')]:
    t=fixture();at(t,p)['text']=v;ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,[rule])])
 def test_XML4_edges_all_whitespace_and_inner_controls(self):
  for v in [' ','\t','\r\n',' A','A ','\tA','A\r','A\n']:self.raw(v,1,int(any(c in '\t\r\n' for c in v)))
  self.raw('A B')
  for v in ['A\tB','A\rB','A\nB']:self.raw(v,0,1)
 def test_unicode_space_format_not_XML4_and_raw_no_normalisation(self):
  for v in ['\u00a0','\u00a0A','A\u2028','\u200bA','A\u0301','André','地址','Андрей','A😺','A\x00B','A\x7fB']:self.raw(v,0,1)
 def test_full_original_alphabet(self):
  chars=''.join(chr(n) for n in range(32,127))+''.join(sorted(EXTRA_CHARACTERS))
  for j in range(0,len(chars),50):self.raw('X'+chars[j:j+50]+'Y')
 def test_repeat7_8_allowed_only_ASCII_digits_exception_and_two_errors(self):
  for ch in ['A','ą','—','!']:self.raw(ch*7);self.raw(ch*8,0,1)
  self.raw('X'+' '*7+'Y');self.raw('X'+' '*8+'Y',0,1);self.raw('00000000');self.raw('aA'*8);self.raw('١'*8,0,1);self.raw('AAAAAAAAé',0,2)
 def test_optional_empty_and_missing_pending_no_new_requiredness(self):
  for p in TARGETS:
   for absent in [False,True]:
    t=fixture();g=at(t,p.rsplit('/',1)[0]);g['children']=[c for c in g['children'] if c['tag']!='name'] if absent else g['children'];
    if not absent:at(t,p)['text']=''
    ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==p))
 def test_duplicate_leaf_index2_pending_direct_public422(self):
  t=fixture();g=at(t,GROUPS[0]);g['children'].insert(1,node('name',text='André'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),14);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].startswith(GROUPS[0]+'/')));self.assertIn(GROUPS[0]+'/name[2]',{c['path'] for c in cc})
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def test_duplicate_max1_party_and_parent_pending_direct_public422(self):
  for p in [GROUPS[0],'Declaration/GoodsShipment[1]/Consignment[1]']:
   t=fixture();at(t,p.rsplit('/',1)[0])['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[])
   selected='Exporter' if p==GROUPS[0] else 'Consignment';self.assertTrue(all(c['status']=='pending' for c in cc if selected in c['path']))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_actual_second_goods_item_two_traders_independent_indices(self):
  t=fixture();z=copy.deepcopy(at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]'));rows(z,'goodsItemNumber')[0]['text']='2';at(t,'Declaration/GoodsShipment[1]')['children'].append(z);p=TARGETS[-1].replace('GoodsItem[1]','GoodsItem[2]');at(t,p)['text']='André';ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R596LT'])]);self.assertEqual(len(cc),16)
 def test_native70_separate_from_repeat_and_TP35_not_activated(self):
  for v in [('Ab'*35),('Ab'*35+'A'),('Ab'*18)]:
   t=fixture();at(t,TARGETS[0])['text']=v;r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertEqual(any(i['path']==TARGETS[0] and i.get('kind')!='conditional' for i in r['issues']),len(v)>70);self.assertFalse(any(c['rules']==['R733LT'] and in_scope(c['path']) for c in r['field_conditions']))
 def test_R645_placeholder_requiredness_preserved_and_R613_not_activated(self):
  t=fixture();at(t,GROUPS[0]+'/identificationNumber[1]',True)['text']='LT999999999999999';at(t,TARGETS[0])['text']='';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(c['path']==TARGETS[0] and c['rules']==['R645LT'] and c['status']=='required' for c in r['field_conditions']));self.assertTrue(any(i['path']==TARGETS[0] and i['rules']==['R645LT'] for i in r['issues']));self.assertFalse(any(c['rules']==['R613LT'] and c['path'].startswith(GROUPS[0]+'/') for c in r['field_conditions']))
 def test_unpinned_catalog_missing_and_unrelated_lists_not_global_blocker(self):
  self.assertNotIn('R596LT',SPEC['rules']);s=copy.deepcopy(SPEC)
  def v(n):
   if n['path']=='IE515.Declaration.Exporter.name':n['facets']['maxLength']='35'
   for c in n['children']:v(c)
  v(s['tree']);t=fixture();at(t,TARGETS[0])['text']='André';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==TARGETS[0]))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_no_unbound_name_inheritance_and_two_full_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[0])['text']='André';self.assertNotEqual(self.public(t),r);at(t,TARGETS[0])['text']='Synthetic Trader';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
  self.assertFalse(in_scope('Declaration/Declarant[1]/ContactPerson[1]/name[1]'));self.assertFalse(in_scope('Declaration/GoodsShipment[1]/GoodsItem[1]/SupportingDocument[1]/issuingAuthorityName[1]'));self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))
