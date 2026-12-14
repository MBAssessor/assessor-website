"""23 original Address/PostcodeAddress text fields, raw preserved and TP independent."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,EXTRA_CHARACTERS,ADDRESS_TP_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import GROUPS,at,rows
from test_ex_location_identification import node
FIELDS={g:[('postcode','17',1),('houseNumber','35',0)] if 'PostcodeAddress' in g else [('streetAndNumber','70',1),('postcode','17',0),('city','35',1)] for g in GROUPS}
TARGETS=[g+'/'+tag+'[1]' for g,fs in FIELDS.items() for tag,mx,mn in fs]
RULES=[['R580LT'],['R596LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in {re.sub(r'\[\d+\]','',p) for p in TARGETS}
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES and in_scope(i['path'])],[c for c in r['field_conditions'] if c['rules'] in RULES and in_scope(c['path'])]
def fixture():
 t=document()
 for g,fs in FIELDS.items():
  n=at(t,g,True);n['children']=[node(tag,text='Gatve1' if tag=='streetAndNumber' else 'Vilnius' if tag=='city' else 'SYN1' if tag=='postcode' else '1') for tag,mx,mn in fs]+[node('country',text='NL' if 'PostcodeAddress' in g else 'LT')]
 return t
class TestAddressText(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(ADDRESS_TP_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def raw(self,raw,a=0,b=0):
  t=fixture();at(t,TARGETS[0])['text']=raw;ii,cc=only(self.public(t));self.assertEqual(len(cc),46);self.assertEqual(sum(i['path']==TARGETS[0] and i['rules']==['R580LT'] for i in ii),a);self.assertEqual(sum(i['path']==TARGETS[0] and i['rules']==['R596LT'] for i in ii),b);return ii,cc
 def test_23_exact_original_bindings46_conditions_pages_and_partial_contract(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertEqual(len(TARGETS),23);self.assertEqual(len(cc),46);self.assertTrue(all(c['status']=='constraint' and c['source_pages']==([425] if c['rules']==['R580LT'] else [427,428]) for c in cc))
 def test_each23_field_R580_and_R596_independently(self):
  for p in TARGETS:
   for raw,rule in [(' A','R580LT'),('André','R596LT')]:
    t=fixture();at(t,p)['text']=raw;ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,[rule])])
 def test_original_XML_whitespace_edges_controls_and_inner_space(self):
  for raw in ['',' ','\t','\r\n',' A','A ','\tA','A\n']:self.raw(raw,1,int(any(ch in '\t\r\n' for ch in raw)))
  self.raw('A B')
  for raw in ['A\tB','A\rB','A\nB']:self.raw(raw,0,1)
 def test_NBSP_Zl_Cf_not_Python_R580_whitespace_policy(self):
  for raw in ['\u00a0','\u00a0A','A\u2028','\u200bA']:self.raw(raw,0,1)
 def test_original_full_graphic_alphabet_and_no_unicode_normalisation(self):
  chars=''.join(chr(n) for n in range(32,127))+''.join(sorted(EXTRA_CHARACTERS))
  for j in range(0,len(chars),50):self.raw('X'+chars[j:j+50]+'Y')
  for raw in ['André','A\u0301','地址','Андрей','Gatve😺','A\x00B','A\x7fB']:self.raw(raw,0,1)
 def test_repeat7_8_permitted_only_digit_exception_and_mixed_two_errors(self):
  for ch in ['A','ą','—','!']:self.raw(ch*7);self.raw(ch*8,0,1)
  self.raw('X'+' '*7+'Y');self.raw('X'+' '*8+'Y',0,1);self.raw('00000000');self.raw('aA'*8);self.raw('١'*8,0,1);self.raw('AAAAAAAAé',0,2)
 def test_optional_empty_unused_pending_does_not_create_requiredness(self):
  for g,fs in FIELDS.items():
   for tag,mx,mn in fs:
    if mn:continue
    t=fixture();at(t,g+'/'+tag+'[1]')['text']='';ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==g+'/'+tag+'[1]'))
  t=fixture();a=at(t,GROUPS[0]);rows(a,'country')[0]['text']='HR';rows(a,'postcode')[0]['text']='';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(c['rules']==['R720LT'] and c['status']=='optional' for c in r['field_conditions']))
 def test_missing_required_pending_vs_presentempty_error_separate_required(self):
  t=fixture();a=at(t,GROUPS[0]);a['children']=[c for c in a['children'] if c['tag']!='streetAndNumber'];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==TARGETS[0]))
  t=fixture();at(t,TARGETS[0])['text']='';r=self.public(t);self.assertEqual(sum(i['rules']==['R580LT'] for i in only(r)[0]),1);self.assertTrue(any(i['path']==TARGETS[0] and i.get('kind')!='conditional' for i in r['issues']))
 def test_duplicate_raw_fields_index2_pending_direct_public422(self):
  for p in [TARGETS[0],TARGETS[1],GROUPS[5]+'/houseNumber[1]']:
   t=fixture();a=at(t,'/'.join(p.split('/')[:-1]));a['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),48);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].rsplit('/',1)[0]==p.rsplit('/',1)[0] and c['path'].split('/')[-1].split('[')[0]==p.split('/')[-1].split('[')[0]))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_duplicate_max1_ancestors_pending_direct_public422(self):
  for p in [GROUPS[0],'Declaration/Declarant[1]']:
   t=fixture();at(t,'/'.join(p.split('/')[:-1]))['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),52)
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_actual_second_goods_item_two_addresses_independent_index(self):
  t=fixture();s=at(t,'Declaration/GoodsShipment[1]');z=copy.deepcopy(at(t,'Declaration/GoodsShipment[1]/GoodsItem[1]'));rows(z,'goodsItemNumber')[0]['text']='2';s['children'].append(z);p=GROUPS[-1].replace('GoodsItem[1]','GoodsItem[2]')+'/city[1]';at(t,p)['text']='André';ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R596LT'])]);self.assertEqual(len(cc),58)
 def test_native_lengths_and_R720_R721_R733_R735_remain_independent(self):
  t=fixture();at(t,TARGETS[0])['text']='Ab'*18;at(t,TARGETS[1])['text']='1234567890';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(all(c['status']=='pending' for c in r['field_conditions'] if c['rules'] in [['R733LT'],['R735LT']]))
  for tag,mx in [('streetAndNumber',70),('postcode',17),('city',35)]:
   t=fixture();p=GROUPS[0]+'/'+tag+'[1]';at(t,p)['text']=('Ab'*40)[:mx+1];r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['path']==p and i.get('kind')!='conditional' for i in r['issues']))
 def test_catalog_omission_guard_and_unrelated_lists_not_global_blocker(self):
  self.assertNotIn('R596LT',SPEC['rules']);s=copy.deepcopy(SPEC)
  def v(n):
   if n['path']=='IE515.Declaration.Exporter.Address.streetAndNumber':n['facets']['pattern']=['synthetic-other']
   for c in n['children']:v(c)
  v(s['tree']);t=fixture();at(t,TARGETS[0])['text']='André';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==TARGETS[0]))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_no_group_no_country_or_tradername_inheritance_and_two_full_restores(self):
  self.assertEqual(only(self.public(document())),([],[]))
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[0])['text']='André';self.assertNotEqual(self.public(t),r);at(t,TARGETS[0])['text']='Gatve1';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
  self.assertTrue(all(not p.endswith(('/name[1]','/country[1]')) for p in TARGETS));self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))

