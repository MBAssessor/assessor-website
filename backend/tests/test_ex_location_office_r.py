"""R969 existing COL comparison, R branch only; no group usage policy."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from datetime import date
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC,document
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
ROOT='Declaration';SHIP=ROOT+'/GoodsShipment[1]';CON=SHIP+'/Consignment[1]';LOC=CON+'/LocationOfGoods[1]';OFFICE=LOC+'/CustomsOffice[1]';REF=OFFICE+'/referenceNumber[1]';AD=ROOT+'/additionalDeclarationType[1]';GROUPS=[LOC]
ALLOWED={'LTVR3000','LTPR2000','LTSR1000'}
def in_scope(p):return '/LocationOfGoods[' in p and '/CustomsOffice[' in p and '/referenceNumber[' in p
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R969LT']],[c for c in r['field_conditions'] if c['rules']==['R969LT']]
def location(code='LTVR3000',qualifier='V'):return node('LocationOfGoods',children=[node('typeOfLocation',text='A'),node('qualifierOfIdentification',text=qualifier),node('CustomsOffice',children=[node('referenceNumber',text=code)])])
def fixture(add='R',code='LTVR3000',qualifier='V'):
 t=document(procedures=('10','10'));at(t,AD)['text']=add;at(t,LOC,True).update(location(code,qualifier));return t
def remove(t,p):
 parent,last=p.rsplit('/',1);tag,num=last[:-1].split('[');par=at(t,parent);par['children'].remove(rows(par,tag)[int(num)-1])
def other_codes():
 codes,missing=dated_lists({'COL'},date.today().isoformat());assert not missing
 return next(c for c in sorted(codes['COL']) if c.startswith('LT') and c not in ALLOWED),next(c for c in sorted(codes['COL']) if not c.startswith('LT'))
class TestLocationOfficeR(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors=0):
  ii,cc=only(self.public(t));self.assertEqual(len(cc),1);self.assertEqual(cc[0]['path'],REF);self.assertEqual(cc[0]['status'],status);self.assertEqual(cc[0]['source_pages'],[482]);self.assertEqual(len(ii),errors);return ii,cc
 def test_three_original_r_codes_allowed(self):
  for raw in sorted(ALLOWED):self.check(fixture(code=raw),'constraint')
 def test_other_known_lt_and_foreign_col_rejected(self):
  for raw in other_codes():self.check(fixture(code=raw),'constraint',1)
 def test_r_precedence_over_border_and_inland_seven(self):
  for border,inland in [('7','1'),('1','7'),('7','7'),('Q','Q'),(None,None)]:
   t=fixture(code='LTPR2000')
   for tag,raw in [('modeOfTransportAtBorder',border),('inlandModeOfTransport',inland)]:
    p=CON+'/'+tag+'[1]'
    if raw is None:
     if rows(at(t,CON),tag):remove(t,p)
    else:at(t,p,True)['text']=raw
   self.check(t,'constraint')
 def test_non_r_transport_seven_and_deferred_terminal_else(self):
  for add in ['A','B','C','D','E','F','X','Y','Z']:
   for raw in ['1','7']:
    t=fixture(add);at(t,CON+'/inlandModeOfTransport[1]',True)['text']=raw;self.check(t,'constraint' if raw=='7' else 'pending')
 def test_missing_or_unknown_trigger_including_u_v_pending(self):
  t=fixture();remove(t,AD);self.check(t,'pending')
  for raw in ['', ' ', 'r',' R','RR','Q','U','V']:self.check(fixture(raw),'pending')
 def test_absent_or_empty_target_does_not_choose_group_policy(self):
  for p in [LOC,OFFICE,REF]:
   t=fixture();remove(t,p);self.check(t,'pending')
  t=fixture();at(t,OFFICE)['children']=[];self.check(t,'pending');self.assertEqual(next(c['status'] for c in self.public(t)['field_conditions'] if c['path']==OFFICE and c['rules']==['R654LT']),'required')
 def test_r654_qualifier_diagnostics_remain_separate(self):
  for qualifier in ['Z','Q','']:
   t=fixture(qualifier=qualifier);self.check(t,'constraint');r=self.public(t)
   cc=[c for c in r['field_conditions'] if c['rules']==['R654LT'] and c['path']==OFFICE];self.assertEqual(cc[0]['status'],'prohibited' if qualifier=='Z' else 'pending')
  t=fixture();at(t,LOC+'/typeOfLocation[1]')['text']='Q';self.check(t,'constraint')
 def test_r655_single_source_pending_is_not_reinterpreted(self):
  t=fixture();at(t,LOC+'/authorisationNumber[1]',True)['text']='SYN-AUTH';self.check(t,'constraint');r=self.public(t);cc=[c for c in r['field_conditions'] if c['rules']==['R655LT']];self.assertEqual(cc[0]['status'],'pending')
 def test_raw_invalid_case_space_and_length_pending(self):
  for raw in ['', ' ', 'ltvr3000',' LTVR3000','LTVR3000 ','XXXX0000','LTVR300']:
   t=fixture(code=raw);self.check(t,'pending');self.assertEqual(at(t,REF)['text'],raw)
 def test_other_customs_offices_are_not_this_target(self):
  t=fixture();remove(t,LOC)
  for group in ['CustomsOfficeOfExport','CustomsOfficeOfPresentation']:at(t,ROOT+'/'+group+'[1]/referenceNumber[1]',True)['text']='LTVR3000'
  self.check(t,'pending')
 def test_only_r_branch_classifier_dependencies(self):
  for missing,status in [(['17CMP'],'pending'),(['COL'],'pending'),(['snapshot'],'pending'),(['465COM','94LT','56','447COM','469COM'],'constraint')]:
   ii,cc=self.direct(fixture(code='LTPR2000'),unavailable_lists=missing);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)
 def test_target_and_ancestor_issues_guard_only_dependencies(self):
  for p in [AD,REF,OFFICE,LOC,CON,SHIP]:
   ii,cc=self.direct(fixture(),existing_issues=[{'path':p}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
  ii,cc=self.direct(fixture(),existing_issues=[{'path':LOC+'/qualifierOfIdentification[1]'}]);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
 def test_duplicate_actual_paths_pending_and_public_rejection(self):
  for p,tag,n in [(ROOT,'additionalDeclarationType',node('additionalDeclarationType',text='R')),(CON,'LocationOfGoods',location()),(LOC,'CustomsOffice',node('CustomsOffice',children=[node('referenceNumber',text='LTPR2000')])),(OFFICE,'referenceNumber',node('referenceNumber',text='LTSR1000'))]:
   t=fixture();at(t,p)['children'].append(n);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc));self.assertEqual(len(cc),1 if p==ROOT else 2)
   if p!=ROOT:self.assertTrue(any('[2]' in c['path'] for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_changed_profile_binding_pending(self):
  for p,k,v in [(REF,'source_page',135),(REF,'codelist','OTHER'),(REF,'rules',[]),(REF,'facets',{'base':'string','maxLength':'8'}),(OFFICE,'max',2),(LOC,'min',1),(AD,'source_page',123)]:
   s=copy.deepcopy(SPEC);at(s['tree'],p)[k]=v;ii,cc=self.direct(fixture(),s);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
 def test_missing_required_ancestors_are_pending_without_mutation(self):
  for p in [CON,SHIP]:
   t=fixture();remove(t,p);ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending');self.assertEqual(cc[0]['path'],REF)
 def test_one_condition_two_full_model_and_report_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.public(t);at(t,REF)['text']=other_codes()[0];self.check(t,'constraint',1);at(t,REF)['text']='LTVR3000';self.assertEqual(t,b);self.assertEqual(self.public(t),r);self.assertEqual(self.public(copy.deepcopy(t)),r)
