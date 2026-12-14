"""One explicit Seal.identifier binding; independent nested repeated parents."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,EXTRA_CHARACTERS,CONTACT_TEXT_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
CON='Declaration/GoodsShipment[1]/Consignment[1]';EQ=CON+'/TransportEquipment[1]';GROUP=EQ+'/Seal[1]'
GROUPS=[GROUP];TARGETS=[GROUP+'/identifier[1]'];CANONICAL={re.sub(r'\[\d+\]','',p) for p in TARGETS};RULES=[['R580LT'],['R596LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES and in_scope(i['path'])],[c for c in r['field_conditions'] if c['rules'] in RULES and in_scope(c['path'])]
def fixture():
 t=document();e=at(t,EQ,True);e['children']=[node('sequenceNumber',text='1'),node('numberOfSeals',text='1'),node('Seal',children=[node('sequenceNumber',text='1'),node('identifier',text='SYN1')])];return t
class TestSealText(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(CONTACT_TEXT_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def raw(self,v,a=0,b=0):
  t=fixture();at(t,TARGETS[0])['text']=v;ii,cc=only(self.public(t));self.assertEqual(len(cc),2);self.assertEqual(sum(i['rules']==['R580LT'] for i in ii),a);self.assertEqual(sum(i['rules']==['R596LT'] for i in ii),b);return ii,cc
 def test_one_exact_binding2_conditions_original_pages(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual(len(cc),2);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertTrue(all(c['status']=='constraint' and c['source_pages']==([425] if c['rules']==['R580LT'] else [427,428]) for c in cc))
 def test_XML4_edges_all_whitespace_and_inner_controls(self):
  for v in [' ','\t','\r\n',' A','A ','\tA','A\r','A\n']:self.raw(v,1,int(any(c in '\t\r\n' for c in v)))
  self.raw('A B')
  for v in ['A\tB','A\rB','A\nB']:self.raw(v,0,1)
 def test_unicode_spaces_format_and_no_normalisation(self):
  for v in ['\u00a0','\u00a0A','A\u2028','\u200bA','A\u0301','André','地址','Андрей','A😺','A\x00B','A\x7fB']:self.raw(v,0,1)
 def test_original_full_alphabet_within_native20(self):
  chars=''.join(chr(n) for n in range(32,127))+''.join(sorted(EXTRA_CHARACTERS))
  for j in range(0,len(chars),18):self.raw('X'+chars[j:j+18]+'Y')
 def test_repeat7_8_permitted_only_ASCII_digit_exception_and_mixed(self):
  for ch in ['A','ą','—','!']:self.raw(ch*7);self.raw(ch*8,0,1)
  self.raw('X'+' '*7+'Y');self.raw('X'+' '*8+'Y',0,1);self.raw('00000000');self.raw('aA'*8);self.raw('١'*8,0,1);self.raw('AAAAAAAAé',0,2)
 def test_presentempty_R580_genericrequired_vs_missingpending(self):
  t=fixture();at(t,TARGETS[0])['text']='';r=self.public(t);ii,cc=only(r);self.assertEqual([i['rules'] for i in ii],[['R580LT']]);self.assertTrue(any(i['path']==TARGETS[0] and i.get('kind')!='conditional' for i in r['issues']));self.assertTrue(any(c['rules']==['R596LT'] and c['status']=='pending' for c in cc))
  t=fixture();g=at(t,GROUP);g['children']=[c for c in g['children'] if c['tag']!='identifier'];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
 def test_native20_21_separate_from_characters_and_repeat(self):
  for v in ['Ab'*10,'Ab'*10+'A']:
   t=fixture();at(t,TARGETS[0])['text']=v;r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertEqual(any(i['path']==TARGETS[0] and i.get('kind')!='conditional' for i in r['issues']),len(v)>20);self.assertEqual(at(t,TARGETS[0])['text'],v)
 def test_duplicate_leaf_index2_pending_direct_public422(self):
  t=fixture();at(t,GROUP)['children'].append(node('identifier',text='André'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertIn(GROUP+'/identifier[2]',{c['path'] for c in cc})
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def test_duplicate_max1_ancestors_pending_direct_public422(self):
  for p in [CON,'Declaration/GoodsShipment[1]']:
   t=fixture();at(t,p.rsplit('/',1)[0])['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def repeated(self):
  t=fixture();e=at(t,EQ);s=copy.deepcopy(at(t,GROUP));rows(s,'sequenceNumber')[0]['text']='2';rows(s,'identifier')[0]['text']='SYN2';e['children'].append(s);rows(e,'numberOfSeals')[0]['text']='2';e2=copy.deepcopy(e);rows(e2,'sequenceNumber')[0]['text']='2';at(t,CON)['children'].append(e2);return t
 def test_independent_two_equipment_two_seals_true_indices(self):
  for ei in [1,2]:
   for si in [1,2]:
    t=self.repeated();p=CON+f'/TransportEquipment[{ei}]/Seal[{si}]/identifier[1]';at(t,p)['text']='André';ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R596LT'])]);self.assertEqual(len(cc),8);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_repeated_identifiers_do_not_create_uniqueness_policy(self):
  t=self.repeated()
  for e in rows(at(t,CON),'TransportEquipment'):
   for s in rows(e,'Seal'):rows(s,'identifier')[0]['text']='SYN1'
  ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertEqual(len(cc),8)
 def test_existing_R766_R767_R589_results_remain_independent(self):
  t=fixture();rows(at(t,EQ),'numberOfSeals')[0]['text']='0';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['rules']==['R766LT'] for i in r['issues']));self.assertTrue(any(i['rules']==['R767LT'] for i in r['issues']))
  t=fixture();rows(at(t,GROUP),'sequenceNumber')[0]['text']='2';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any('R589LT' in i.get('rules',[]) for i in r['issues']))
 def test_unpinned_facets_catalog_omission_and_lists_not_globalblocker(self):
  self.assertNotIn('R596LT',SPEC['rules']);s=copy.deepcopy(SPEC)
  def v(n):
   if n['path']=='IE515.Declaration.GoodsShipment.Consignment.TransportEquipment.Seal.identifier':n['facets']['pattern']=['synthetic-unpinned']
   for c in n['children']:v(c)
  v(s['tree']);t=fixture();at(t,TARGETS[0])['text']='André';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_no_group_no_Warehouse_inheritance_and_two_full_restores(self):
  self.assertEqual(only(self.public(document())),([],[]));self.assertFalse(in_scope('Declaration/GoodsShipment[1]/Warehouse[1]/identifier[1]'));self.assertFalse(in_scope(EQ+'/identifier[1]'))
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[0])['text']='André';self.assertNotEqual(self.public(t),r);at(t,TARGETS[0])['text']='SYN1';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))

