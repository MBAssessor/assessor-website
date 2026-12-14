"""Ten direct original document text bindings; never infer zero/TP/requiredness."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,EXTRA_CHARACTERS,CONTACT_TEXT_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
SHIP='Declaration/GoodsShipment[1]';ITEM=SHIP+'/GoodsItem[1]'
GROUPS=[SHIP+'/PreviousDocument[1]',SHIP+'/SupportingDocument[1]',SHIP+'/AdditionalReference[1]',SHIP+'/Consignment[1]/TransportDocument[1]',ITEM+'/PreviousDocument[1]',ITEM+'/SupportingDocument[1]',ITEM+'/AdditionalReference[1]',ITEM+'/TransportDocument[1]']
FIELDS={g:[('referenceNumber',0 if 'AdditionalReference' in g else 1)]+([('issuingAuthorityName',0)] if 'SupportingDocument' in g else []) for g in GROUPS}
TARGETS=[g+'/'+tag+'[1]' for g,fs in FIELDS.items() for tag,mn in fs]
MIN={g+'/'+tag+'[1]':mn for g,fs in FIELDS.items() for tag,mn in fs}
CANONICAL={re.sub(r'\[\d+\]','',p) for p in TARGETS}
RULES=[['R580LT'],['R596LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES and in_scope(i['path'])],[c for c in r['field_conditions'] if c['rules'] in RULES and in_scope(c['path'])]
def fixture():
 t=document()
 for g,fs in FIELDS.items():
  n=at(t,g,True);n['children']=[node('sequenceNumber',text='1'),node('referenceNumber',text='SYN1'),node('type',text='ZZZZ')]
  if 'SupportingDocument' in g:n['children'].append(node('issuingAuthorityName',text='Synthetic Authority'))
 return t
class TestDocumentText(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(CONTACT_TEXT_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def raw(self,v,a=0,b=0,p=None):
  p=p or TARGETS[0];t=fixture();at(t,p)['text']=v;ii,cc=only(self.public(t));self.assertEqual(len(cc),20);self.assertEqual(sum(i['path']==p and i['rules']==['R580LT'] for i in ii),a);self.assertEqual(sum(i['path']==p and i['rules']==['R596LT'] for i in ii),b);return ii,cc
 def test_ten_exact_bindings20_conditions_pages_and_partial_contract(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual(len(TARGETS),10);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertTrue(all(c['status']=='constraint' and c['source_pages']==([425] if c['rules']==['R580LT'] else [427,428]) for c in cc))
 def test_each_binding_whitespace_charset_independent(self):
  for p in TARGETS:
   for v,r in [(' A','R580LT'),('André','R596LT')]:
    t=fixture();at(t,p)['text']=v;ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,[r])])
 def test_XML4_edges_all_whitespace_and_inner_control(self):
  for v in [' ','\t','\r\n',' A','A ','\tA','A\r','A\n']:self.raw(v,1,int(any(c in '\t\r\n' for c in v)))
  self.raw('A B')
  for v in ['A\tB','A\rB','A\nB']:self.raw(v,0,1)
 def test_NBSP_Zl_Cf_unicode_not_XML4_no_normalisation(self):
  for v in ['\u00a0','\u00a0A','A\u2028','\u200bA','A\u0301','André','地址','Андрей','A😺','A\x00B','A\x7fB']:self.raw(v,0,1)
 def test_full_original_alphabet(self):
  chars=''.join(chr(n) for n in range(32,127))+''.join(sorted(EXTRA_CHARACTERS))
  for j in range(0,len(chars),50):self.raw('X'+chars[j:j+50]+'Y')
 def test_repeat7_8_allowed_only_ASCII_digits_and_two_errors(self):
  for ch in ['A','ą','—','!']:self.raw(ch*7);self.raw(ch*8,0,1)
  self.raw('X'+' '*7+'Y');self.raw('X'+' '*8+'Y',0,1);self.raw('00000000');self.raw('aA'*8);self.raw('١'*8,0,1);self.raw('AAAAAAAAé',0,2)
 def test_optional_rawempty_unused_pending_no_new_requiredness(self):
  for p,mn in MIN.items():
   if mn:continue
   ii,cc=self.raw('',p=p);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==p))
 def test_required_presentempty_R580_and_generic_required_separate(self):
  for p,mn in MIN.items():
   if not mn:continue
   t=fixture();at(t,p)['text']='';r=self.public(t);ii,cc=only(r);self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R580LT'])]);self.assertTrue(any(i['path']==p and i.get('kind')!='conditional' for i in r['issues']));self.assertTrue(any(c['path']==p and c['rules']==['R596LT'] and c['status']=='pending' for c in cc))
 def test_missing_required_or_optional_pending_not_contentpass(self):
  for p in TARGETS:
   t=fixture();g=at(t,p.rsplit('/',1)[0]);g['children']=[c for c in g['children'] if c['tag']!=p.split('/')[-1].split('[')[0]];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==p))
 def test_authority_no_XSDpattern_but_explicit_R580_checks_no_schema_edit(self):
  for g in [GROUPS[1],GROUPS[5]]:
   p=g+'/issuingAuthorityName[1]';self.raw(' A',1,0,p);self.raw('\t',1,1,p)
  n=next(c for c in SPEC['tree']['children'] if c['tag']=='GoodsShipment');d=next(c for c in n['children'] if c['tag']=='SupportingDocument');n=next(c for c in d['children'] if c['tag']=='issuingAuthorityName');self.assertNotIn('pattern',n['facets'])
 def test_duplicate_leaf_actual_index2_pending_direct_public422(self):
  for p in [TARGETS[0],GROUPS[1]+'/issuingAuthorityName[1]']:
   t=fixture();g=at(t,p.rsplit('/',1)[0]);g['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),22);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].rsplit('/',1)[0]==p.rsplit('/',1)[0] and c['path'].split('/')[-1].split('[')[0]==p.split('/')[-1].split('[')[0]));self.assertIn(p.rsplit('[1]',1)[0]+'[2]',{c['path'] for c in cc})
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_duplicate_max1_consignment_pending_direct_public422(self):
  t=fixture();s=at(t,SHIP);s['children'].append(copy.deepcopy(at(t,SHIP+'/Consignment[1]')));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if '/Consignment[' in c['path']))
  with self.assertRaises(HTTPException) as x:self.public(t)
  self.assertEqual(x.exception.status_code,422)
 def test_repeated_document2_original_level_order_indices_preserved(self):
  t=fixture();s=at(t,SHIP);z=copy.deepcopy(at(t,GROUPS[1]));rows(z,'sequenceNumber')[0]['text']='2';s['children'].append(z);p=SHIP+'/SupportingDocument[2]/issuingAuthorityName[1]';at(t,p)['text']='André';ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R596LT'])]);self.assertEqual(len(cc),24)
 def test_actual_GI2_documents_indices_independent(self):
  t=fixture();s=at(t,SHIP);z=copy.deepcopy(at(t,ITEM));rows(z,'goodsItemNumber')[0]['text']='2';s['children'].append(z);p=TARGETS[-1].replace('GoodsItem[1]','GoodsItem[2]');at(t,p)['text']=' A';ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R580LT'])]);self.assertEqual(len(cc),30)
 def test_native70_TPlength_and_zero_semantics_separate(self):
  for p in TARGETS:
   for v in ['0','Ab'*18,'Ab'*35,'Ab'*35+'A']:
    t=fixture();at(t,p)['text']=v;r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertEqual(any(i['path']==p and i.get('kind')!='conditional' for i in r['issues']),len(v)>70);self.assertFalse(any(c['rules']==['R733LT'] and in_scope(c['path']) for c in r['field_conditions']))
 def test_unpinned_definition_catalog_omission_unrelated_lists_not_globalblocker(self):
  self.assertNotIn('R596LT',SPEC['rules'])
  for path in ['IE515.Declaration.GoodsShipment.PreviousDocument.referenceNumber','IE515.Declaration.GoodsShipment.SupportingDocument.issuingAuthorityName']:
   s=copy.deepcopy(SPEC)
   def v(n):
    if n['path']==path:n['facets']['pattern']=['synthetic-unpinned']
    for c in n['children']:v(c)
   v(s['tree']);t=fixture();p=TARGETS[0] if 'PreviousDocument' in path else GROUPS[1]+'/issuingAuthorityName[1]';at(t,p)['text']='André';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==p))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_no_same_name_or_level_inheritance_and_two_full_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[0])['text']='André';self.assertNotEqual(self.public(t),r);at(t,TARGETS[0])['text']='SYN1';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
  for p in ['Declaration/Authorisation[1]/referenceNumber[1]',SHIP+'/Consignment[1]/LocationOfGoods[1]/CustomsOffice[1]/referenceNumber[1]',SHIP+'/TransportDocument[1]/referenceNumber[1]']:self.assertFalse(in_scope(p))
  self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))

