"""R969 bounded terminal ELSE: explicit active LT code1 -> code2=9PI only."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,json,unittest
from datetime import date
from unittest.mock import patch
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions,_r969_presentation_role,_r969_role_rows
from app.services.ex_goods_validation import SNAPSHOT
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import REF,AD,LOC,OFFICE,CON,only,other_codes
from test_ex_location_office_transport7 import fixture as transport_fixture,BORDER,INLAND
GROUPS=[LOC];DAY=date.today().isoformat()
def in_scope(p):return '/LocationOfGoods[' in p and '/CustomsOffice[' in p and '/referenceNumber[' in p
def fixture(code='LTKA1000',border='1',inland='2',add='A'):return transport_fixture(border,inland,code,add)
def actual_codes():
 data=_r969_role_rows();codes={json.loads(r['attributes'])['code1'] for r in data['entries'] if r['list_id']=='94LT'}
 from app.services.ex_goods_validation import dated_lists
 col,_=dated_lists({'COL'},DAY)
 return sorted(c for c in codes&col['COL'] if c.startswith('LT') and _r969_presentation_role(c,DAY)=='present'),sorted(c for c in codes&col['COL'] if c.startswith('LT') and _r969_presentation_role(c,DAY)=='absent'),sorted(c for c in col['COL'] if c.startswith('LT') and _r969_presentation_role(c,DAY) in {'missing_correlation','inapplicable'})
def data(role='9PI'):
 def row(list_id,code,attrs=None):return dict(list_id=list_id,code=code,valid_from='2020-06-01',valid_to='4712-12-31',attributes=json.dumps(attrs or {}))
 return dict(lists=[dict(id='94LT',kind='Correlation',count=1),dict(id='56',kind='SimpleItem',count=2)],entries=[row('56','9PI'),row('56','9AP'),row('94LT','DISPLAY_IS_NOT_PARSED',dict(code1='LTKA1000',code2=role,validFrom='2020-06-01',validTo='4712-12-31'))])
def recount(d):
 for m in d['lists']:m['count']=sum(r['list_id']==m['id'] for r in d['entries'])
 return d
class TestLocationOfficeRole(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(SPEC,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),1);self.assertEqual(cc[0]['path'],REF);self.assertEqual(cc[0]['status'],status);self.assertEqual(cc[0]['source_pages'],[482]);self.assertEqual(len(ii),errors);return ii,cc
 def predicate(self,d,expected):
  b=copy.deepcopy(d)
  with patch('app.services.ex_conditional_validation._r969_role_rows',return_value=d):self.assertEqual(_r969_presentation_role('LTKA1000',DAY),expected)
  self.assertEqual(d,b)
 def test_actual_positive_lt_correlation(self):
  yes,_,_=actual_codes();self.assertTrue(yes)
  for code in yes[:2]:self.check(fixture(code),'constraint')
 def test_actual_current_other_roles_prove_9pi_absence(self):
  _,no,_=actual_codes();self.assertTrue(no)
  for code in no[:2]:self.check(fixture(code),'constraint',1)
 def test_both_known_non_seven_codes_reach_else(self):
  for b,i in [('1','2'),('2','1'),('3','4'),('5','8')]:self.check(fixture(border=b,inland=i),'constraint')
 def test_unknown_absent_blank_or_duplicate_mode_is_not_false(self):
  from test_ex_location_office_r import remove
  for p in [BORDER,INLAND]:
   t=fixture();remove(t,p);self.check(t,'pending')
   for raw in ['',' ','Q',' 1','11']:
    t=fixture();at(t,p)['text']=raw;self.check(t,'pending')
  t=fixture();at(t,CON)['children'].append(node('inlandModeOfTransport',text='2'));ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_unknown_additional_type_cannot_reach_else(self):
  for raw in ['',' ','Q','U','V',' A']:self.check(fixture(add=raw),'pending')
 def test_r_and_transport_seven_precede_location_role_lookup(self):
  calls=[]
  def role(reference,day,unavailable=()):
   calls.append(reference)
   if reference=='LTPR2000':raise AssertionError('R969 early branches must not consult this location role')
   return _r969_presentation_role(reference,day,unavailable)
  with patch('app.services.ex_conditional_validation._r969_presentation_role',side_effect=role):
   self.check(fixture('LTPR2000','7','7','R'),'constraint');self.check(fixture('LTPR2000','7','1'),'constraint',1)
  self.assertTrue(calls)  # The separate R1030 presentation-office rule still consults role data.
  self.assertNotIn('LTPR2000',calls)
 def test_known_foreign_office_stays_outside_bounded_lt_else(self):self.check(fixture(other_codes()[1]),'pending')
 def test_unavailable_role_snapshot_not_proven_absence(self):
  with patch('app.services.ex_conditional_validation._r969_role_rows',return_value=None):self.check(fixture(),'pending')
  self.assertEqual(_r969_presentation_role('LTKA1000',DAY,['94LT']),'unavailable')
 def test_role_definition_missing_or_future_is_not_false(self):
  d=data();d['entries']=[r for r in d['entries'] if not(r['list_id']=='56' and r['code']=='9PI')];self.predicate(recount(d),'missing_role')
  d=data();d['entries'][0]['valid_from']='4712-01-01';self.predicate(d,'inapplicable')
 def test_missing_or_inactive_office_correlation_pending(self):
  d=data();a=json.loads(d['entries'][-1]['attributes']);a['code1']='LTKC0100';d['entries'][-1]['attributes']=json.dumps(a);self.predicate(d,'missing_correlation')
  d=data();d['entries'][-1]['valid_from']='4712-01-01';a=json.loads(d['entries'][-1]['attributes']);a['validFrom']='4712-01-01';d['entries'][-1]['attributes']=json.dumps(a);self.predicate(d,'inapplicable')
  _,_,unknown=actual_codes();self.assertTrue(unknown);self.check(fixture(unknown[0]),'pending')
 def test_known_other_role_absence_vs_ambiguous_or_incomplete_data(self):
  self.predicate(data('9AP'),'absent')
  for kind in ['malformed','bad-date','count','attrs-date']:
   d=data('9AP')
   if kind=='malformed':d['entries'][-1]['attributes']='{bad'
   elif kind=='bad-date':d['entries'][-1]['valid_from']='2026-99-99'
   elif kind=='count':d['lists'][0]['count']=2
   else:
    a=json.loads(d['entries'][-1]['attributes']);a['validFrom']='2021-01-01';d['entries'][-1]['attributes']=json.dumps(a)
   self.predicate(d,'ambiguous')
 def test_known_pair_witness_survives_unknown_neighbour(self):
  d=data();d['entries'].append(dict(list_id='94LT',code='unknown',attributes='{bad',valid_from='',valid_to=''));self.predicate(recount(d),'present')
 def test_true_attribute_mapping_no_composite_code_guess_or_trim(self):
  self.predicate(data(),'present')
  for first in [' LTKA1000','ltka1000','9PI']:
   d=data();d['entries'][-1]['code']='LTKA1000 / 9PI';a=json.loads(d['entries'][-1]['attributes']);a['code1']=first;d['entries'][-1]['attributes']=json.dumps(a);self.predicate(d,'missing_correlation')
 def test_only_active_else_dependencies_are_required(self):
  for missing,status in [(['94LT'],'pending'),(['56'],'pending'),(['17CMP'],'pending'),(['COL'],'pending'),(['465COM'],'pending'),(['snapshot'],'pending'),(['447COM','469COM'],'constraint')]:
   ii,cc=self.direct(fixture(),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)
 def test_qualifier_r654_r655_and_whole_validity_remain_separate(self):
  t=fixture();at(t,LOC+'/qualifierOfIdentification[1]')['text']='Z';self.check(t,'constraint');self.assertTrue(any(c['rules']==['R654LT'] and c['path']==OFFICE and c['status']=='prohibited' for c in self.public(t)['field_conditions']))
  t=fixture();at(t,LOC+'/authorisationNumber[1]',True)['text']='SYN-AUTH';self.check(t,'constraint');self.assertTrue(any(c['rules']==['R655LT'] and c['status']=='pending' for c in self.public(t)['field_conditions']))
 def test_one_condition_two_full_model_and_report_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,REF)['text']='LTKC0100';self.check(t,'constraint',1);at(t,REF)['text']='LTKA1000';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
