"""One explicit optional shippingMarks binding; independent GoodsItem/Packaging indexes."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,EXTRA_CHARACTERS,CONTACT_TEXT_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ITEM='Declaration/GoodsShipment[1]/GoodsItem[1]';GROUP=ITEM+'/Packaging[1]'
GROUPS=[GROUP];TARGETS=[GROUP+'/shippingMarks[1]'];CANONICAL={re.sub(r'\[\d+\]','',p) for p in TARGETS};RULES=[['R580LT'],['R596LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES and in_scope(i['path'])],[c for c in r['field_conditions'] if c['rules'] in RULES and in_scope(c['path'])]
def fixture():
 t=document();at(t,ITEM,True)['children']=[node('goodsItemNumber',text='1'),node('Packaging',children=[node('sequenceNumber',text='1'),node('typeOfPackages',text='BX'),node('numberOfPackages',text='1'),node('shippingMarks',text='SYN1')])];return t
class TestShippingMarksText(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(CONTACT_TEXT_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def raw(self,v,a=0,b=0):
  t=fixture();at(t,TARGETS[0])['text']=v;ii,cc=only(self.public(t));self.assertEqual(len(cc),2);self.assertEqual(sum(i['rules']==['R580LT'] for i in ii),a);self.assertEqual(sum(i['rules']==['R596LT'] for i in ii),b);return ii,cc
 def test_one_exact_binding_original_pages(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual(len(cc),2);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertTrue(all(c['status']=='constraint' and c['source_pages']==([425] if c['rules']==['R580LT'] else [427,428]) for c in cc))
 def test_XML4_edges_only_and_inner_controls(self):
  for v in [' ','\t','\r\n',' A','A ','\tA','A\r','A\n']:self.raw(v,1,int(any(c in '\t\r\n' for c in v)))
  self.raw('A B')
  for v in ['A\tB','A\rB','A\nB']:self.raw(v,0,1)
 def test_unicode_spaces_format_and_no_normalisation(self):
  for v in ['\u00a0','\u00a0A','A\u2028','\u200bA','A\u0301','André','地址','Андрей','A😺','A\x00B','A\x7fB']:self.raw(v,0,1)
 def test_original_full_alphabet(self):
  chars=''.join(chr(n) for n in range(32,127))+''.join(sorted(EXTRA_CHARACTERS));self.raw('X'+chars+'Y')
 def test_repeat7_8_permitted_only_digit_exception_and_mixed(self):
  for ch in ['A','ą','—','!']:self.raw(ch*7);self.raw(ch*8,0,1)
  self.raw('X'+' '*7+'Y');self.raw('X'+' '*8+'Y',0,1);self.raw('00000000');self.raw('aA'*8);self.raw('١'*8,0,1);self.raw('AAAAAAAAé',0,2)
 def test_optionalempty_missing_pending_and_existing_R927_required(self):
  t=fixture();at(t,TARGETS[0])['text']='';r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertTrue(any(i['rules']==['R927LT'] and i['path']==TARGETS[0] for i in r['issues']))
  t=fixture();g=at(t,GROUP);g['children']=[c for c in g['children'] if c['tag']!='shippingMarks'];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_native512_513_and42_43_not_new_TP_activation(self):
  for length in [42,43,512,513]:
   t=fixture();v=('Ab'*257)[:length];at(t,TARGETS[0])['text']=v;r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertEqual(any(i['path']==TARGETS[0] and i.get('kind')!='conditional' for i in r['issues']),length>512);self.assertEqual(at(t,TARGETS[0])['text'],v);self.assertFalse(any(i.get('kind')=='conditional' and i['rules']==['R925LT'] for i in r['issues']))
 def test_duplicate_leaf_actual2_pending_direct_public422(self):
  t=fixture();at(t,GROUP)['children'].append(node('shippingMarks',text='André'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertIn(GROUP+'/shippingMarks[2]',{c['path'] for c in cc})
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def test_duplicate_max1_shipment_pending_direct_public422(self):
  t=fixture();at(t,'Declaration')['children'].append(copy.deepcopy(at(t,'Declaration/GoodsShipment[1]')));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='pending' for c in cc))
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def repeated(self):
  t=fixture();item=at(t,ITEM);p=copy.deepcopy(at(t,GROUP));rows(p,'sequenceNumber')[0]['text']='2';rows(p,'shippingMarks')[0]['text']='SYN2';item['children'].append(p);item2=copy.deepcopy(item);rows(item2,'goodsItemNumber')[0]['text']='2';at(t,'Declaration/GoodsShipment[1]')['children'].append(item2);return t
 def test_two_items_two_packages_true_indices(self):
  for gi in [1,2]:
   for pi in [1,2]:
    t=self.repeated();p=f'Declaration/GoodsShipment[1]/GoodsItem[{gi}]/Packaging[{pi}]/shippingMarks[1]';at(t,p)['text']='André';ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R596LT'])]);self.assertEqual(len(cc),8);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_same_marks_do_not_add_uniqueness_policy(self):
  t=self.repeated()
  for g in rows(at(t,'Declaration/GoodsShipment[1]'),'GoodsItem'):
   for p in rows(g,'Packaging'):rows(p,'shippingMarks')[0]['text']='SYN1'
  ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(len(cc),8)
 def test_existing_R926_crossitem_and_R589_independent(self):
  t=self.repeated();rows(at(t,GROUP),'numberOfPackages')[0]['text']='0';r=self.public(t);self.assertFalse(any(i['rules']==['R926LT'] for i in r['issues']));at(t,TARGETS[0])['text']='NOMATCH';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['rules']==['R926LT'] for i in r['issues']))
  t=fixture();rows(at(t,GROUP),'sequenceNumber')[0]['text']='2';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any('R589LT' in i.get('rules',[]) for i in r['issues']))
 def test_unpinned_facets_catalog_omission_and_lists_not_global_block(self):
  self.assertNotIn('R596LT',SPEC['rules']);s=copy.deepcopy(SPEC)
  def v(n):
   if n['path']=='IE515.Declaration.GoodsShipment.GoodsItem.Packaging.shippingMarks':n['facets']['pattern']=['synthetic-unpinned']
   for c in n['children']:v(c)
  v(s['tree']);t=fixture();at(t,TARGETS[0])['text']='André';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_absent_package_no_content_and_two_full_restores(self):
  absent=document()
  for g in rows(at(absent,'Declaration/GoodsShipment[1]'),'GoodsItem'):g['children']=[c for c in g['children'] if c['tag']!='Packaging']
  self.assertEqual(only(self.public(absent)),([],[]));self.assertFalse(in_scope('Declaration/GoodsShipment[1]/shippingMarks[1]'))
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[0])['text']='André';self.assertNotEqual(self.public(t),r);at(t,TARGETS[0])['text']='SYN1';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))

