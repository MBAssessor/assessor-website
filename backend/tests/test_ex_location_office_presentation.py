"""R1034 p501 prefix correspondence only; no group use or R1035 exit policy."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from datetime import date
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import REF,LOC,OFFICE,CON,SHIP,remove
from test_ex_location_office_transport7 import fixture as transport_fixture
PRESENTATION='Declaration/CustomsOfficeOfPresentation[1]';CONTROL=PRESENTATION+'/referenceNumber[1]';GROUPS=[LOC,PRESENTATION]
def in_scope(p):return '/LocationOfGoods[' in p and '/CustomsOffice[' in p and '/referenceNumber[' in p
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R1034LT']],[c for c in r['field_conditions'] if c['rules']==['R1034LT']]
def codes():
 cs,missing=dated_lists({'COL'},date.today().isoformat());assert not missing;s=sorted(cs['COL']);f=next(c for c in s if not c.startswith('LT'))
 return dict(lt='LTKA1000',lt2='LTVR3000',excise=next(c for c in s if c.startswith('LT00')),foreign=f,foreign2=next(c for c in s if not c.startswith('LT') and c[:2]!=f[:2]))
def fixture(source='LTKA1000',target='LTKA1000'):
 t=transport_fixture('1','2',target,'A');at(t,CONTROL)['text']=source;return t
class TestLocationOfficePresentation(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),1);self.assertEqual(cc[0]['path'],REF);self.assertEqual(cc[0]['status'],status);self.assertEqual(cc[0]['source_pages'],[501]);self.assertEqual(len(ii),errors);return ii,cc
 def test_lt_presentation_regular_lt_targets_allowed(self):
  for target in ['LTKA1000','LTVR3000']:self.check(fixture(target=target),'constraint')
 def test_lt_presentation_foreign_target_rejected(self):self.check(fixture(target=codes()['foreign']),'constraint',1)
 def test_lt_presentation_known_lt00_target_rejected(self):self.check(fixture(target=codes()['excise']),'constraint',1)
 def test_foreign_presentation_foreign_target_no_country_equality_policy(self):
  c=codes()
  for target in [c['foreign'],c['foreign2']]:self.check(fixture(c['foreign'],target),'constraint')
 def test_foreign_presentation_regular_lt_and_lt00_rejected(self):
  c=codes()
  for target in [c['lt'],c['excise']]:self.check(fixture(c['foreign'],target),'constraint',1)
 def test_lt00_source_is_lt_branch_without_new_source_prohibition(self):
  c=codes();self.check(fixture(c['excise'],c['lt']),'constraint');self.check(fixture(c['excise'],c['excise']),'constraint',1)
 def test_unknown_source_does_not_choose_foreign_else(self):
  t=fixture();remove(t,CONTROL);self.check(t,'pending')
  for raw in ['',' ','ltka1000',' LTKA1000','LTKA1000 ','XXXX0000','LTKA100']:self.check(fixture(raw,codes()['foreign']),'pending')
 def test_raw_unknown_target_is_pending_not_coerced(self):
  for raw in ['',' ','ltka1000',' LTKA1000','LTKA1000 ','XXXX0000','LTKA100']:
   t=fixture(target=raw);self.check(t,'pending');self.assertEqual(at(t,REF)['text'],raw)
 def test_missing_groups_and_empty_office_no_group_choice(self):
  for p in [PRESENTATION,LOC,OFFICE,REF]:
   t=fixture();remove(t,p);self.check(t,'pending')
  t=fixture();at(t,OFFICE)['children']=[];self.check(t,'pending')
  for p in [SHIP,CON]:
   t=fixture();remove(t,p);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_duplicates_keep_actual_indices_pending_and_public422(self):
  for p,n in [('Declaration',node('CustomsOfficeOfPresentation',children=[node('referenceNumber',text='LTKA1000')])),(PRESENTATION,node('referenceNumber',text='LTVR3000')),(CON,node('LocationOfGoods',children=[node('typeOfLocation',text='A'),node('qualifierOfIdentification',text='V'),node('CustomsOffice',children=[node('referenceNumber',text='LTVR3000')])])),(OFFICE,node('referenceNumber',text='LTVR3000'))]:
   t=fixture();at(t,p)['children'].append(n);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertEqual(len(cc),2 if p in [CON,OFFICE] else 1)
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_only_col_is_classifier_dependency(self):
  for missing,status in [(['COL'],'pending'),(['snapshot'],'pending'),(['17CMP','465COM','94LT','56','447COM','469COM'],'constraint')]:
   ii,cc=self.direct(fixture(),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)
 def test_existing_dependency_issues_guard_not_unrelated_fields(self):
  for p in [CONTROL,PRESENTATION,REF,OFFICE,LOC,CON,SHIP]:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(),existing_issues=[{'path':'Declaration/additionalDeclarationType[1]'}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
 def test_exact_direct_binding_preserves_catalog_omission(self):
  self.assertNotIn('R1034LT',SPEC['rules']);self.assertNotIn('R1034LT',at(SPEC['tree'],REF)['rules']);self.assertIn('R1034LT',at(SPEC['tree'],REF)['description'])
  for p,k,v in [(CONTROL,'source_page',128),(CONTROL,'codelist','OTHER'),(CONTROL,'facets',{'base':'string','maxLength':'8'}),(REF,'description',''),(REF,'source_page',135),(OFFICE,'max',2)]:
   s=copy.deepcopy(SPEC);at(s['tree'],p)[k]=v;ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_export_exit_and_other_countries_not_source_dependencies(self):
  t=fixture();c=codes()
  for group in ['CustomsOfficeOfExport','CustomsOfficeOfExit']:at(t,'Declaration/'+group+'[1]/referenceNumber[1]',True)['text']=c['foreign']
  self.check(t,'constraint')
 def test_r969_r654_r655_are_separate_not_whole_location_pass(self):
  t=fixture(target=codes()['excise']);self.check(t,'constraint',1);r=self.public(t);self.assertTrue(any(c['rules']==['R969LT'] for c in r['field_conditions']))
  t=fixture();at(t,LOC+'/qualifierOfIdentification[1]')['text']='Z';self.check(t,'constraint');self.assertTrue(any(c['rules']==['R654LT'] and c['path']==OFFICE and c['status']=='prohibited' for c in self.public(t)['field_conditions']))
  t=fixture();at(t,LOC+'/authorisationNumber[1]',True)['text']='SYN-AUTH';self.check(t,'constraint');self.assertTrue(any(c['rules']==['R655LT'] and c['status']=='pending' for c in self.public(t)['field_conditions']))
 def test_one_condition_two_full_models_and_reports_restored(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,REF)['text']=codes()['foreign'];self.check(t,'constraint',1);at(t,REF)['text']='LTKA1000';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
