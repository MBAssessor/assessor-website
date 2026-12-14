"""Two explicit original delivery text bindings; existing R746 remains separate."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,EXTRA_CHARACTERS,CONTACT_TEXT_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
GROUPS=['Declaration/GoodsShipment[1]/DeliveryTerms[1]'];GROUP=GROUPS[0]
TARGETS=[GROUP+'/location[1]',GROUP+'/text[1]'];MAXIMA={TARGETS[0]:35,TARGETS[1]:512}
CANONICAL={re.sub(r'\[\d+\]','',p) for p in TARGETS};RULES=[['R580LT'],['R596LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES and in_scope(i['path'])],[c for c in r['field_conditions'] if c['rules'] in RULES and in_scope(c['path'])]
def fixture(code='XXX'):
 t=document();g=at(t,GROUP,True);g['children']=[node('incotermCode',text=code),node('country',text='LT'),node('location',text='Vilnius'),node('text',text='Synthetic terms')];return t
class TestDeliveryText(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(CONTACT_TEXT_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def raw(self,v,a=0,b=0,p=TARGETS[1]):
  t=fixture();at(t,p)['text']=v;ii,cc=only(self.public(t));self.assertEqual(len(cc),4);self.assertEqual(sum(i['path']==p and i['rules']==['R580LT'] for i in ii),a);self.assertEqual(sum(i['path']==p and i['rules']==['R596LT'] for i in ii),b);return ii,cc
 def test_two_exact_bindings4_conditions_and_source_pages(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertEqual(len(cc),4);self.assertTrue(all(c['status']=='constraint' and c['source_pages']==([425] if c['rules']==['R580LT'] else [427,428]) for c in cc))
 def test_each_field_R580_and_R596_independent(self):
  for p in TARGETS:
   for v,rule in [(' A','R580LT'),('André','R596LT')]:
    t=fixture();at(t,p)['text']=v;ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,[rule])])
 def test_XML4_edges_all_whitespace_and_inner_controls(self):
  for p in TARGETS:
   for v in [' ','\t','\r\n',' A','A ','\tA','A\r','A\n']:self.raw(v,1,int(any(c in '\t\r\n' for c in v)),p)
   self.raw('A B',p=p)
   for v in ['A\tB','A\rB','A\nB']:self.raw(v,0,1,p)
 def test_unicode_spaces_format_and_non_normalisation(self):
  for p in TARGETS:
   for v in ['\u00a0','\u00a0A','A\u2028','\u200bA','A\u0301','André','地址','Андрей','A😺','A\x00B','A\x7fB']:self.raw(v,0,1,p)
 def test_original_full_alphabet(self):
  chars=''.join(chr(n) for n in range(32,127))+''.join(sorted(EXTRA_CHARACTERS))
  for p in TARGETS:
   for j in range(0,len(chars),30):self.raw('X'+chars[j:j+30]+'Y',p=p)
 def test_repeat7_8_allowed_only_digits_and_two_errors(self):
  for p in TARGETS:
   for ch in ['A','ą','—','!']:self.raw(ch*7,p=p);self.raw(ch*8,0,1,p)
   self.raw('X'+' '*7+'Y',p=p);self.raw('X'+' '*8+'Y',0,1,p);self.raw('00000000',p=p);self.raw('aA'*8,p=p);self.raw('١'*8,0,1,p);self.raw('AAAAAAAAé',0,2,p)
 def test_optional_empty_and_missing_pending_separate_R746_requiredness(self):
  for p in TARGETS:
   for absent in [False,True]:
    t=fixture()
    if absent:g=at(t,GROUP);g['children']=[c for c in g['children'] if c['tag']!=p.split('/')[-1].split('[')[0]]
    else:at(t,p)['text']=''
    r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==p))
    if p==TARGETS[1]:self.assertTrue(any(c['rules']==['R746LT'] and c['path']==p and c['status']=='required' for c in r['field_conditions']));self.assertTrue(any(i['path']==p and i['rules']==['R746LT'] for i in r['issues']))
 def test_original_absent_whitespace_facets_not_ignored_R580_binding(self):
  n=next(c for c in SPEC['tree']['children'] if c['tag']=='GoodsShipment');n=next(c for c in n['children'] if c['tag']=='DeliveryTerms')
  for tag,mx in [('location','35'),('text','512')]:
   d=next(c for c in n['children'] if c['tag']==tag);self.assertEqual(d['facets'],dict(base='string',maxLength=mx));self.raw(' A',1,0,GROUP+'/'+tag+'[1]')
 def test_duplicate_leaf_index2_pending_direct_and_public422(self):
  for p in TARGETS:
   t=fixture();at(t,GROUP)['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),6);self.assertIn(p.rsplit('[1]',1)[0]+'[2]',{c['path'] for c in cc});self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].split('/')[-1].split('[')[0]==p.split('/')[-1].split('[')[0]))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_duplicate_max1_delivery_and_shipment_ancestors_pending(self):
  for p in [GROUP,'Declaration/GoodsShipment[1]']:
   t=fixture();at(t,p.rsplit('/',1)[0])['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),8);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_native35_512_length_separate_from_characters_and_no_trim(self):
  for p,mx in MAXIMA.items():
   for size in [mx,mx+1]:
    v=('Ab'*257)[:size];t=fixture();at(t,p)['text']=v;r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertEqual(any(i['path']==p and i.get('kind')!='conditional' for i in r['issues']),size>mx);self.assertEqual(at(t,p)['text'],v)
 def test_existing_R746_known_required_prohibited_and_unknown_preserved(self):
  for code,status in [('XXX','required'),('EXW','prohibited'),('ZZZ','pending')]:
   t=fixture(code);r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(c['rules']==['R746LT'] and c['path']==TARGETS[1] and c['status']==status for c in r['field_conditions']));self.assertTrue(any(c['rules']==['R745LT'] and c['path']==GROUP and c['status']=='optional' for c in r['field_conditions']));self.assertFalse(any(i['rules']==['R745LT'] for i in r['issues']))
 def test_unpinned_facets_missing_catalog_and_unrelated_lists_not_globalblocker(self):
  self.assertNotIn('R596LT',SPEC['rules']);s=copy.deepcopy(SPEC)
  def v(n):
   if n['path']=='IE515.Declaration.GoodsShipment.DeliveryTerms.text':n['facets']['pattern']=['synthetic-new-pattern']
   for c in n['children']:v(c)
  v(s['tree']);t=fixture();at(t,TARGETS[1])['text']='André';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==TARGETS[1]))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_group_absence_no_same_name_inheritance_and_two_restores(self):
  self.assertEqual(only(self.public(document())),([],[]));self.assertFalse(in_scope('Declaration/GoodsShipment[1]/GoodsItem[1]/DeliveryTerms[1]/text[1]'));self.assertFalse(in_scope('Declaration/GoodsShipment[1]/AdditionalInformation[1]/text[1]'))
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[1])['text']='André';self.assertNotEqual(self.public(t),r);at(t,TARGETS[1])['text']='Synthetic terms';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))

