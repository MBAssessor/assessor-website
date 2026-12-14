"""Two explicit raw GNSS formats; native endpoint ambiguity stays pending."""
import copy,unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,document
from test_ex_location_identification import node
from test_ex_address_postcode_conditions import at,rows
G='Declaration/GoodsShipment[1]/Consignment[1]/LocationOfGoods[1]/GNSS[1]'
RULES=[['R598LT'],['R599LT']]
def fixture():
 t=document();n=at(t,G,True);n['children']=[node('latitude',text='54.123456'),node('longitude',text='25.123456')];return t
def only(r):
 return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules'] in RULES],[c for c in r['field_conditions'] if c['rules'] in RULES]
class TestGNSSFormat(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,cov=validate_conditions(spec,t,**kw);self.assertEqual(t,b);self.assertFalse(cov['complete']);return only(dict(issues=ii,field_conditions=cc))
 def checkraw(self,tag,raw,status='constraint',error=False):
  t=fixture();at(t,G+'/'+tag+'[1]')['text']=raw;ii,cc=only(self.public(t));target=G+'/'+tag+'[1]';d={c['path']:c for c in cc};self.assertEqual(set(d),{G+'/latitude[1]',G+'/longitude[1]'});self.assertEqual(d[target]['status'],status);self.assertEqual(d[target]['source_pages'],[428]);self.assertEqual([i['path'] for i in ii],[target] if error else []);self.assertEqual(d[G+('/longitude[1]' if tag=='latitude' else '/latitude[1]')]['status'],'constraint')
 def test_raw_signs_zero_and_five_through_seven_fraction_digits(self):
  for tag in ['latitude','longitude']:
   for raw in ['0.00000','+0.000000','-0.0000000','09.12345','9.123456','+54.1234567','-54.12345']:self.checkraw(tag,raw)
 def test_latitude_ordinary_upper_bound_and_both_signed_endpoints(self):
  for raw in ['89.9999999','90.00000','+90.000000','-90.0000000']:self.checkraw('latitude',raw)
 def test_longitude_original_leading_zeros_and_both_signed_endpoints(self):
  for raw in ['009.12345','099.1234567','179.9999999','180.00000','+180.000000','-180.0000000']:self.checkraw('longitude',raw)
 def test_out_of_range_not_clamped_or_rounded(self):
  for tag,raws in [('latitude',['90.00001','91.00000','-91.00000','090.00000']),('longitude',['180.00001','181.00000','-181.00000','0180.00000'])]:
   for raw in raws:self.checkraw(tag,raw,error=True)
 def test_fraction_short_long_integer_exponent_and_decimal_comma_rejected(self):
  for tag in ['latitude','longitude']:
   for raw in ['54','54.1234','54.12345678','5.4e1','54,123456','54..123456','++54.123456']:self.checkraw(tag,raw,error=True)
 def test_unicode_digits_sign_and_surrounding_whitespace_not_normalized(self):
  for tag in ['latitude','longitude']:
   for raw in ['５４.123456','54.１２３４５６','−54.123456',' 54.123456','54.123456 ','54.123456\n','\t54.123456']:self.checkraw(tag,raw,error=True)
 def test_source_unescaped_endpoint_letter_comma_space_tab_emoji_pending(self):
  for tag,edge in [('latitude','90'),('longitude','180')]:
   for sep in ['X',',',' ','\t','😀']:self.checkraw(tag,edge+sep+'00000',status='pending')
 def test_endpoint_cr_and_lf_are_not_schema_dot_and_are_rejected(self):
  for tag,edge in [('latitude','90'),('longitude','180')]:
   for sep in ['\r','\n']:self.checkraw(tag,edge+sep+'00000',error=True)
 def test_missing_blank_whitespace_pending_preserves_required_diagnostic(self):
  for tag in ['latitude','longitude']:
   for raw in [None,'',' \t\r\n']:
    t=fixture();n=at(t,G)
    if raw is None:n['children']=[v for v in n['children'] if v['tag']!=tag]
    else:at(t,G+'/'+tag+'[1]')['text']=raw
    r=self.public(t);ii,cc=only(r);self.assertEqual(ii,[]);self.assertEqual(next(c for c in cc if c['path']==G+'/'+tag+'[1]')['status'],'pending');self.assertTrue(any(i['path']==G+'/'+tag+('' if raw is None else '[1]') and i.get('kind')!='conditional' for i in r['issues']))
 def test_absent_gnss_group_does_not_create_fields_or_inherit_elsewhere(self):
  t=document();self.assertEqual(only(self.public(t)),([],[]));t=fixture();at(t,'Declaration/GoodsShipment[1]/Consignment[1]/LocationOfGoods[1]')['children']=[];self.assertEqual(only(self.public(t)),([],[]))
 def test_duplicate_target_group_and_ancestors_pending_direct_public422(self):
  for path in [G+'/latitude[1]',G,'Declaration/GoodsShipment[1]/Consignment[1]/LocationOfGoods[1]','Declaration/GoodsShipment[1]/Consignment[1]']:
   t=fixture();pp='/'.join(path.split('/')[:-1]);at(t,pp)['children'].append(copy.deepcopy(at(t,path)));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc if path!=G+'/latitude[1]' or c['rules']==['R598LT']))
   with self.assertRaises(HTTPException) as x:self.public(t)
   self.assertEqual(x.exception.status_code,422)
 def test_pinned_facet_guard_and_unavailable_unrelated_lists_independent(self):
  s=copy.deepcopy(SPEC)
  def change(n):
   if n['path'].endswith('.GNSS.latitude'):n['facets']['pattern']=['synthetic-different']
   for c in n['children']:change(c)
  change(s['tree']);ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(next(c for c in cc if c['rules']==['R598LT'])['status'],'pending');ii,cc=self.direct(fixture(),unavailable_lists=['snapshot','447COM']);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_existing_target_diagnostic_retained_and_length_separate(self):
  t=fixture();at(t,G+'/latitude[1]')['text']='X'*80;r=self.public(t);ii,cc=only(r);self.assertEqual(len(ii),1);self.assertTrue(any(i['path']==G+'/latitude[1]' and i.get('kind')!='conditional' for i in r['issues']));ii,cc=self.direct(fixture(),existing_issues=[{'path':G+'/latitude[1]'}]);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='constraint' for c in cc))
 def test_two_full_restores_and_non_ex_unchanged(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,G+'/latitude[1]')['text']='91.00000';self.assertNotEqual(self.public(t),r);at(t,G+'/latitude[1]')['text']='54.123456';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r);self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))

