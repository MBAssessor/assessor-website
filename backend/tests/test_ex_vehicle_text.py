"""Five direct Vehicle text bindings; optional empties and max1 ambiguity distinct."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,re,unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_information_validation import validate_information_conditions,EXTRA_CHARACTERS,CONTACT_TEXT_COVERAGE_NOTE
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ITEM='Declaration/GoodsShipment[1]/GoodsItem[1]';GROUP=ITEM+'/Vehicle[1]'
FIELDS=[('model',35,1),('colour',35,1),('vinNumber',35,1),('engineNumber',35,0),('description',512,0)]
GROUPS=[GROUP];TARGETS=[GROUP+'/'+tag+'[1]' for tag,_,_ in FIELDS];CANONICAL={re.sub(r'\[\d+\]','',p) for p in TARGETS};RULES=[['R580LT'],['R596LT']]
def in_scope(p):return re.sub(r'\[\d+\]','',p) in CANONICAL
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES and in_scope(i['path'])],[c for c in r['field_conditions'] if c['rules'] in RULES and in_scope(c['path'])]
def fixture():
 t=document();at(t,ITEM,True);at(t,GROUP,True)['children']=[node(tag,text=val) for tag,val in [('brand','000'),('model','SYN-M'),('colour','SYN-C'),('yearOfProduction','2020'),('vinNumber','SYN-V'),('engineNumber','SYN-E'),('powerOfEngine','1'),('capacityOfEngine','1'),('typeOfFuel','01'),('description','SYN-D')]];return t
class TestVehicleText(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);assert_ex_rule_coverage(self, r);self.assertIn(CONTACT_TEXT_COVERAGE_NOTE,r['conditional_checks']['notes']);return r
 def direct(self,t,spec=SPEC):
  b=copy.deepcopy(t);ii,cc,cov=validate_information_conditions(spec,t);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def raw(self,p,v,a=0,b=0):
  t=fixture();at(t,p)['text']=v;ii,cc=only(self.public(t));self.assertEqual(len(cc),10);self.assertEqual(sum(i['rules']==['R580LT'] for i in ii),a);self.assertEqual(sum(i['rules']==['R596LT'] for i in ii),b);self.assertTrue(all(i['path']==p for i in ii));return ii,cc
 def test_five_exact_bindings_original_pages(self):
  ii,cc=only(self.public(fixture()));self.assertEqual(ii,[]);self.assertEqual(len(cc),10);self.assertEqual({c['path'] for c in cc},set(TARGETS));self.assertTrue(all(c['status']=='constraint' and c['source_pages']==([425] if c['rules']==['R580LT'] else [427,428]) for c in cc))
 def test_XML4_edges_and_inner_controls_each_field(self):
  for p in TARGETS:
   for v in [' ','\t','\r\n',' A','A ','\tA','A\r','A\n']:self.raw(p,v,1,int(any(c in '\t\r\n' for c in v)))
   self.raw(p,'A B')
   for v in ['A\tB','A\rB','A\nB']:self.raw(p,v,0,1)
 def test_unicode_format_no_normalisation_each_field(self):
  for p in TARGETS:
   for v in ['\u00a0','\u00a0A','A\u2028','\u200bA','A\u0301','André','地址','Андрей','A😺','A\x00B','A\x7fB']:self.raw(p,v,0,1)
 def test_original_full_alphabet_each_field(self):
  chars=''.join(chr(n) for n in range(32,127))+''.join(sorted(EXTRA_CHARACTERS))
  for p in TARGETS:
   for j in range(0,len(chars),33):self.raw(p,'X'+chars[j:j+33]+'Y')
 def test_repeat7_8_and_ASCII_digits_each_field(self):
  for p in TARGETS:
   for ch in ['A','ą','—']:self.raw(p,ch*7);self.raw(p,ch*8,0,1)
   self.raw(p,'X'+' '*7+'Y');self.raw(p,'X'+' '*8+'Y',0,1);self.raw(p,'00000000');self.raw(p,'aA'*8);self.raw(p,'١'*8,0,1);self.raw(p,'AAAAAAAAé',0,2)
 def test_empty_required_optional_and_missing_each_field(self):
  for p,(tag,limit,minimum) in zip(TARGETS,FIELDS):
   ii,cc=self.raw(p,'',minimum,0);self.assertTrue(all(c['status']==('constraint' if c['rules']==['R580LT'] and minimum else 'pending') for c in cc if c['path']==p))
   t=fixture();at(t,GROUP)['children']=[c for c in at(t,GROUP)['children'] if c['tag']!=tag];ii,cc=only(self.public(t));self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==p))
 def test_original_native_length_each_field(self):
  for p,(tag,limit,minimum) in zip(TARGETS,FIELDS):
   for length in [limit,limit+1]:
    t=fixture();v=('Ab'*257)[:length];at(t,p)['text']=v;r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertEqual(any(i['path']==p and i.get('kind')!='conditional' for i in r['issues']),length>limit);self.assertEqual(at(t,p)['text'],v)
 def test_duplicate_each_leaf_actual_index2_pending_public422(self):
  for p,(tag,_,_) in zip(TARGETS,FIELDS):
   t=fixture();at(t,GROUP)['children'].append(node(tag,text='André'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),12);self.assertTrue(all(c['status']=='pending' for c in cc if c['path'].rsplit('/',1)[0]==GROUP and c['path'].rsplit('/',1)[1].split('[')[0]==tag));self.assertIn(GROUP+'/'+tag+'[2]',{c['path'] for c in cc})
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_Vehicle_and_shipment_max1_ambiguity(self):
  for p in [GROUP,'Declaration/GoodsShipment[1]']:
   t=fixture();at(t,p.rsplit('/',1)[0])['children'].append(copy.deepcopy(at(t,p)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),20);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def repeated(self):
  t=fixture();item=copy.deepcopy(at(t,ITEM));rows(item,'goodsItemNumber')[0]['text']='2';at(t,'Declaration/GoodsShipment[1]')['children'].append(item);return t
 def test_independent_GoodsItem_indices_each_field(self):
  for gi in [1,2]:
   for p in TARGETS:
    t=self.repeated();p=p.replace('GoodsItem[1]',f'GoodsItem[{gi}]');at(t,p)['text']='André';ii,cc=only(self.public(t));self.assertEqual([(i['path'],i['rules']) for i in ii],[(p,['R596LT'])]);self.assertEqual(len(cc),20);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_VIN_content_not_algorithm_or_uniqueness(self):
  for raw in ['A','IOQ','123','abc']:
   t=self.repeated()
   for gi in [1,2]:at(t,GROUP.replace('GoodsItem[1]',f'GoodsItem[{gi}]')+'/vinNumber[1]')['text']=raw
   self.assertEqual(only(self.public(t))[0],[])
 def test_existing_R923_R921_R922_R963_separate(self):
  t=fixture();at(t,GROUP+'/description[1]')['text']='';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['rules']==['R923LT'] and i['path']==GROUP+'/description[1]' for i in r['issues']))
  at(t,GROUP+'/yearOfProduction[1]')['text']='20';at(t,GROUP+'/capacityOfEngine[1]')['text']='';r=self.public(t);self.assertEqual(only(r)[0],[]);self.assertTrue(any(i['rules']==['R921LT'] for i in r['issues']));self.assertTrue(any('R922LT' in i.get('rules',[]) and 'R963LT' in i.get('rules',[]) for i in r['issues']))
 def test_unpinned_facets_not_global_lists_block(self):
  self.assertNotIn('R596LT',SPEC['rules']);s=copy.deepcopy(SPEC)
  def v(n):
   if n['path']=='IE515.Declaration.GoodsShipment.GoodsItem.Vehicle.model':n['facets']['pattern']=['synthetic-unpinned']
   for c in n['children']:v(c)
  v(s['tree']);t=fixture();at(t,TARGETS[0])['text']='André';ii,cc=self.direct(t,s);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if c['path']==TARGETS[0]));self.assertTrue(all(c['status']=='constraint' for c in cc if c['path']!=TARGETS[0]))
  with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP','snapshot'])):ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_absent_Vehicle_no_inheritance_and_two_full_restores(self):
  absent=document()
  for g in rows(at(absent,'Declaration/GoodsShipment[1]'),'GoodsItem'):g['children']=[c for c in g['children'] if c['tag']!='Vehicle']
  self.assertEqual(only(self.public(absent)),([],[]));self.assertFalse(in_scope('Declaration/GoodsShipment[1]/GoodsItem[1]/Gun[1]/model[1]'))
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,TARGETS[0])['text']='André';self.assertNotEqual(self.public(t),r);at(t,TARGETS[0])['text']='SYN-M';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_information_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'notes':[]}))

