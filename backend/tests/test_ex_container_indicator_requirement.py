"""R752 exact known17CMP branches and this field's original boolean0|1 facet."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,sqlite3,inspect as pyinspect,unittest
from unittest.mock import patch
from pathlib import Path
from lxml import etree
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import remove
from test_ex_transaction_positive_prohibition import fixture as base,SHIP
CON=SHIP+'/Consignment[1]';TARGET=CON+'/containerIndicator[1]';AD='Declaration/additionalDeclarationType[1]'
FORMAT='Konteinerio požymiui schema leidžia tik 0 arba 1.'
def fixture(ad='A',value='0'):
 t=base('A',('10','10'),source=None)
 if ad is None:remove(t,AD)
 else:at(t,AD)['text']=ad
 if value is None:
  if rows(at(t,CON),'containerIndicator'):remove(t,TARGET)
 else:at(t,TARGET,True)['text']=value
 return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R752LT']],[c for c in r['field_conditions'] if c['rules']==['R752LT']]
class TestContainerIndicatorRequirement(unittest.TestCase):
 def public(self,t):
  before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,before);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  r=self.public(t);ii,cc=only(r);self.assertEqual([c['status'] for c in cc],[status]);self.assertEqual(len(ii),errors);self.assertEqual(cc[0]['path'],TARGET);self.assertEqual(cc[0]['source_pages'],[456,457]);return r
 def test_each_simplified_type_prohibits_both_valid_values(self):
  for ad in 'BCEF':
   for value in ['0','1']:self.check(fixture(ad,value),'prohibited',1)
 def test_each_simplified_type_allows_absent_without_requiredness(self):
  for ad in 'BCEF':self.check(fixture(ad,None),'prohibited')
 def test_every_other_known_type_requires_element(self):
  for ad in 'ARXYZ':
   self.check(fixture(ad,None),'required',1)
   for value in ['0','1']:self.check(fixture(ad,value),'required')
 def test_D_is_optional_only_this_rule(self):
  for value in [None,'0','1','true','']:self.check(fixture('D',value),'optional')
 def test_unknown_missing_nonexact_AD_is_never_ELSE(self):
  for ad in [None,'',' ',' A','A ','AA','U','V','?']:
   for value in [None,'0']:self.check(fixture(ad,value),'pending')
 def test_empty_present_and_missing_are_distinct(self):
  for value in ['', ' ', '\t\r\n']:
   self.check(fixture('B',value),'pending')
   r=self.check(fixture('A',value),'required',1);self.assertTrue(any(i['message']==FORMAT for i in r['issues']))
  self.assertFalse(any(i['message']==FORMAT for i in self.check(fixture('A',None),'required',1)['issues']))
 def test_invalid_nonblank_does_not_hide_prohibition_or_membership(self):
  for value in ['true','false','2','01','True','x','\u00a01']:
   for ad,status,errors in [('A','required',0),('B','prohibited',1),('D','optional',0)]:
    r=self.check(fixture(ad,value),status,errors);self.assertTrue(any(i['path']==TARGET and i['message']==FORMAT for i in r['issues']))
 def test_actual_ContainerIndicatorST_native_whitespace_and_lexical_parity(self):
  from app.services.customs_forms import BASE
  # Read the actual XSD file used by the exporter, not a test-invented pattern.
  files=list((BASE.parent/'xsd').rglob('cdmSTypes.xsd'))
  if not files:files=list(BASE.parent.rglob('cdmSTypes.xsd'))
  self.assertEqual(len(files),1);xs='http://www.w3.org/2001/XMLSchema';doc=etree.parse(str(files[0]));typ=doc.xpath('//xs:simpleType[@name="ContainerIndicatorST"]',namespaces={'xs':xs})[0]
  schema=etree.Element('{'+xs+'}schema',nsmap={'xs':xs});schema.append(copy.deepcopy(typ));etree.SubElement(schema,'{'+xs+'}element',name='indicator',type='ContainerIndicatorST');native=etree.XMLSchema(schema)
  for value in ['0','1',' 0 ','\t1\r\n','true','false','',' ','01','2','\u00a01','1\u00a0']:
   element=etree.Element('indicator');element.text=value;valid=native.validate(element);r=self.public(fixture('D',value));self.assertEqual(not any(i['message']==FORMAT for i in r['issues']),valid,value)
 def test_R752_target_presence_is_preserved_alongside_R753_inventory(self):
  for value in [None,'0','1']:
   r=self.check(fixture('A',value),'required',int(value is None));self.assertEqual(r['conditional_checks']['rules'].count('R753LT'),1)
 def test_only_own17CMP_dependency_and_source_read_failure(self):
  for blocked in ['17CMP','snapshot']:self.assertEqual(self.direct(fixture(),unavailable_lists=[blocked])[1][0]['status'],'pending')
  for unrelated in ['465COM','468COM','426COM','446COM']:self.assertEqual(self.direct(fixture(),unavailable_lists=[unrelated])[1][0]['status'],'required')
  def fail_new(ids,day):
   f=pyinspect.currentframe().f_back
   while f:
    if f.f_code.co_name=='container_indicator_requirement':raise sqlite3.OperationalError('synthetic source read failure')
    f=f.f_back
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',side_effect=fail_new):self.assertEqual(self.direct(fixture())[1][0]['status'],'pending')
 def test_combination_diagnostics_do_not_hide_own_valid_AD(self):
  t=fixture('A',None);at(t,SHIP+'/GoodsItem[1]/Procedure[1]/requestedProcedure[1]')['text']='76';r=self.check(t,'required',1);self.assertTrue(any('R971LT' in i['rules'] for i in r['issues']))
 def test_structural_ambiguities_pending_direct_public422(self):
  for mode in ['duplicate-ad','duplicate-target','duplicate-con','duplicate-ship','unknown-child','leaf-child','group-text']:
   t=fixture('B','1');con=at(t,CON)
   if mode=='duplicate-ad':t['children'].append(node('additionalDeclarationType',text='A'))
   elif mode=='duplicate-target':con['children'].append(node('containerIndicator',text='0'))
   elif mode=='duplicate-con':at(t,SHIP)['children'].append(copy.deepcopy(con))
   elif mode=='duplicate-ship':t['children'].append(copy.deepcopy(at(fixture('B',None),SHIP)))
   elif mode=='unknown-child':con['children'].append(node('syntheticUnknown',text='SYN'))
   elif mode=='leaf-child':at(t,TARGET)['children']=[node('syntheticUnknown',text='SYN')]
   else:con['text']='SYN'
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(cc);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_absent_required_parent_does_not_fabricate_usable_group(self):
  t=fixture();remove(t,CON);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_profile_and_formula_binding_guard(self):
  for path,key,value in [('Declaration/additionalDeclarationType','codelist','465COM'),('Declaration/GoodsShipment/Consignment/containerIndicator','facets',{'base':'boolean'}),('Declaration/GoodsShipment/Consignment','max',2)]:
   s=copy.deepcopy(SPEC);n=s['tree']
   for tag in path.split('/')[1:]:n=next(c for c in n['children'] if c['tag']==tag)
   n[key]=value;self.assertEqual(self.direct(fixture(),s)[1][0]['status'],'pending')
  s=copy.deepcopy(SPEC);s['rules']['R752LT']='synthetic alteredformula';self.assertEqual(self.direct(fixture(),s)[1][0]['status'],'pending')
 def test_unrelated_mass_and_transport_diagnostics_preserved(self):
  t=fixture('B','1');at(t,CON+'/grossMass[1]',True)['text']='-1';r=self.check(t,'prohibited',1);self.assertTrue(any(i['path'].endswith('/grossMass[1]') and i['rules']!=['R752LT'] for i in r['issues']))
 def test_required_to_absent_and_two_exact_response_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.check(t,'required');remove(t,TARGET);self.check(t,'required',1);t=copy.deepcopy(b);self.assertEqual(self.public(t),r);remove(t,TARGET);self.check(t,'required',1);t=copy.deepcopy(b);self.assertEqual(self.public(t),r)
