"""R1030p500 directly bound at IE515p129; same local dated reference context."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from datetime import date
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions,_r1030_foreign_office,_r1030_export_office_rows
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at
from test_ex_location_identification import node
from test_ex_location_office_r import remove
from test_ex_location_office_presentation import fixture as original_fixture,PRESENTATION,CONTROL,LOC,REF
POS='LTKA1000';NEG='LTKC0100';MISSING='LT00E001';FOREIGN='AT100000';ABSENT='AD000001';GROUPS=[PRESENTATION]
def in_scope(p):return '/CustomsOfficeOfPresentation[' in p and '/referenceNumber[' in p
def fixture(value=POS):return original_fixture(source=value)
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R1030LT']],[c for c in r['field_conditions'] if c['rules']==['R1030LT']]
class TestPresentationOfficeRole(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),1);self.assertEqual(cc[0]['path'],CONTROL);self.assertEqual(cc[0]['status'],status);self.assertEqual(cc[0]['source_pages'],[500]);self.assertEqual(len(ii),errors)
 def test_lt_positive_uses_existing_9pi_relationship(self):
  self.check(fixture(),'constraint');self.check(fixture('LTVR3000'),'constraint')
 def test_lt_other_known_roles_without_9pi_rejected(self):self.check(fixture(NEG),'constraint',1)
 def test_lt_missing_or_inapplicable_is_pending_not_negative(self):
  for c in [MISSING,'LTAM0000']:self.check(fixture(c),'pending')
 def test_foreign_present_520com_allowed(self):self.check(fixture(FOREIGN),'constraint')
 def test_foreign_known_col_absent_520com_rejected(self):
  data=_r1030_export_office_rows();self.assertGreater(len(data['entries']),len({r['code'] for r in data['entries']}));self.assertEqual(_r1030_foreign_office(ABSENT,date.today().isoformat()),'absent');self.check(fixture(ABSENT),'constraint',1)
 def test_unknown_raw_never_selects_else(self):
  for v in ['', ' ',POS.lower(),' '+POS,POS+' ','XXXX0000',POS[:-1]]:
   t=fixture(v);self.check(t,'pending');self.assertEqual(at(t,CONTROL)['text'],v)
 def test_missing_empty_group_and_reference_pending(self):
  for p in [PRESENTATION,CONTROL]:
   t=fixture();remove(t,p);self.check(t,'pending')
 def test_duplicates_preserve_actual_indices_and_public422(self):
  for p,n in [('Declaration',node('CustomsOfficeOfPresentation',children=[node('referenceNumber',text=FOREIGN)])),(PRESENTATION,node('referenceNumber',text=NEG))]:
   t=fixture();at(t,p)['children'].append(n);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(len(cc),2);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertTrue(cc[1]['path'].endswith('CustomsOfficeOfPresentation[2]/referenceNumber[1]' if p=='Declaration' else 'referenceNumber[2]'))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_only_branch_specific_dependencies(self):
  for value,missing,status in [(POS,['520COM','465COM','17CMP'],'constraint'),(FOREIGN,['94LT','56','17CMP','465COM'],'constraint'),(POS,['94LT'],'pending'),(POS,['56'],'pending'),(FOREIGN,['520COM'],'pending'),(FOREIGN,['COL'],'pending'),(POS,['snapshot'],'pending')]:
   ii,cc=self.direct(fixture(value),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)
 def test_prior_dependency_issues_guard_only_presentation(self):
  for p in [CONTROL,PRESENTATION]:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(),existing_issues=[{'path':REF}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
 def test_direct_binding_and_catalog_omission_preserved(self):
  self.assertNotIn('R1030LT',SPEC['rules']);self.assertNotIn('R1030LT',at(SPEC['tree'],CONTROL)['rules']);self.assertIn('R1030LT',at(SPEC['tree'],CONTROL)['description'])
  for p,k,v in [(CONTROL,'description',''),(CONTROL,'source_page',128),(CONTROL,'facets',{'base':'string','maxLength':'8'}),(CONTROL,'codelist','520COM'),(PRESENTATION,'max',2)]:
   s=copy.deepcopy(SPEC);at(s['tree'],p)[k]=v;ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_existing_lt_helper_reused_without_foreign_dependency(self):
  with patch('app.services.ex_conditional_validation._r969_presentation_role',return_value='missing_correlation') as lt,patch('app.services.ex_conditional_validation._r1030_foreign_office',side_effect=AssertionError('LT must not use520')):
   ii,cc=self.direct(fixture());self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending');self.assertIn(((POS,date.today().isoformat(),()),{}),[(c.args,c.kwargs) for c in lt.call_args_list])
 def test_foreign_dates_and_provenance_unknown_remain_pending(self):
  base=_r1030_export_office_rows();self.assertIsNotNone(base)
  for variant in ['future','expired','malformed','count','kind','none','empty']:
   data=copy.deepcopy(base)
   if variant=='none':data=None
   elif variant=='empty':data['entries']=[];data['lists'][0]['count']=0
   elif variant in ['count','kind']:data['lists'][0][variant]=0 if variant=='count' else 'Correlation'
   else:
    row=next(r for r in data['entries'] if r['code']==FOREIGN)
    row['valid_from']='2099-01-01' if variant=='future' else 'bad-date' if variant=='malformed' else '2000-01-01';row['valid_to']='2001-01-01' if variant=='expired' else ''
   with patch('app.services.ex_conditional_validation._r1030_export_office_rows',return_value=data):
    ii,cc=self.direct(fixture(FOREIGN));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  self.assertEqual(_r1030_foreign_office(FOREIGN,'not-a-date'),'ambiguous')
 def test_foreign_positive_witness_and_absence_need_different_evidence(self):
  data=_r1030_export_office_rows();row=next(r for r in data['entries'] if r['code']!=FOREIGN);row['valid_from']='bad-date'
  with patch('app.services.ex_conditional_validation._r1030_export_office_rows',return_value=data):
   ii,cc=self.direct(fixture(FOREIGN));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint');ii,cc=self.direct(fixture(ABSENT));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_r1034_and_other_offices_not_r1030_dependencies(self):
  t=fixture();at(t,REF)['text']=ABSENT;self.check(t,'constraint');r=self.public(t);self.assertTrue(any(c['rules']==['R1034LT'] for c in r['field_conditions']))
  for g in ['CustomsOfficeOfExport','CustomsOfficeOfExit']:at(t,'Declaration/'+g+'[1]/referenceNumber[1]',True)['text']=ABSENT
  self.check(t,'constraint')
 def test_one_condition_two_whole_models_and_reports_restored(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,CONTROL)['text']=NEG;self.check(t,'constraint',1);at(t,CONTROL)['text']=POS;self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
