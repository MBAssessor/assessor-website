"""R686 positive OR with the original CCI gate; no ELSE selection or tax edits."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,inspect as pyinspect,sqlite3,unittest
from datetime import date
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from app.services.ex_goods_validation import dated_lists
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import remove
from test_ex_container_indicator_requirement import fixture as base,SHIP
OFFICE='Declaration/CustomsOfficeOfPresentation[1]'
def item(i=1):return SHIP+f'/GoodsItem[{i}]'
def tax(i=1,j=1):return item(i)+f'/DutiesAndTaxes[{j}]'
def target(i=1,j=1):return tax(i,j)+'/methodOfPayment[1]'
def offices():
 c,_=dated_lists({'COL'},date.today().isoformat());return sorted(c['COL'])
def taxrow(amount='1',method='D',seq='1',kind='100'):
 return node('DutiesAndTaxes',children=[node('sequenceNumber',text=seq),node('taxType',text=kind)]+([] if method is None else [node('methodOfPayment',text=method)])+[node('payableTaxAmount',text=amount),node('TaxBase',children=[node('sequenceNumber',text='1'),node('taxRate',text='0'),node('taxAmount',text='0'),node('amount',text='1')])])
def fixture(amount='1',procedure='10',method='D',foreign=False):
 t=base('A','0');at(t,OFFICE+'/referenceNumber[1]')['text']=next(c for c in offices() if (not c.startswith('LT') if foreign else c.startswith('LT')))
 for i in [1,2]:
  n=at(t,item(i));n['children']=[c for c in n['children'] if c['tag']!='DutiesAndTaxes'];n['children'] += [taxrow(amount if i==1 else '1',method if i==1 else 'D')];at(t,item(i)+'/Procedure[1]/requestedProcedure[1]')['text']=procedure if i==1 else '10'
 return t
def in_scope(p):return '/DutiesAndTaxes[' in p and p.endswith('/methodOfPayment[1]')
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R686LT']],[c for c in r['field_conditions'] if c['rules']==['R686LT']]
class TestTaxPaymentProhibition(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,status,errors):
  r=self.public(t);ii,cc=only(r);self.assertEqual(cc[0]['status'],status);self.assertEqual(len([i for i in ii if i['path']==target()]),errors);self.assertTrue(all(c['source_pages']==[441,442,443] for c in cc));return r
 def test_native_zero_lexemes_prohibit_only_own_tax(self):
  for amount in ['0','0.00','-0','+0','.0','0.','0.000',' \t0\r\n']:
   r=self.check(fixture(amount),'prohibited',1);self.assertEqual(only(r)[1][1]['status'],'pending')
 def test_actual_active76_77_are_positive_procedure_witnesses(self):
  c,_=dated_lists({'446COM'},date.today().isoformat());self.assertEqual(c['446COM'],{'10','11','21','22','23','31','76','77'})
  for code in ['76','77']:self.check(fixture('1',code),'prohibited',1)
 def test_zero_witness_survives_unknown_or_bad_procedure(self):
  for code in ['','ZZ','48','50','70',' 76','76 ',None]:
   t=fixture('0',code or '10')
   if code is None:remove(t,item()+'/Procedure[1]/requestedProcedure[1]')
   elif code=='':at(t,item()+'/Procedure[1]/requestedProcedure[1]')['text']=''
   self.check(t,'prohibited',1)
 def test_known_procedure_witness_survives_invalid_amount_with_separate_diagnostic(self):
  for amount in ['','NaN','-1','1e0','0,00','1.001','1\x00','\u00a00']:
   r=self.check(fixture(amount,'76'),'prohibited',1)
   # Existing generic strip() accepts NBSP; preserve that separate limitation.
   # R686 still requires its native XSD amount witness, or this known procedure.
   if amount!='\u00a00':self.assertTrue(any(i['path'].startswith(tax()+'/payableTaxAmount') for i in r['issues']),repr(amount))
 def test_invalid_amount_is_never_zero_without_other_witness(self):
  for amount in ['','NaN','-1','1e0','0,00','1.001','10000000000000000','\u00a00','0\x00']:
   self.check(fixture(amount),'pending',0)
 def test_ordinary_positive_amount_else_not_implemented(self):
  for code in ['10','11','21','22','23','31']:self.check(fixture('1',code),'pending',0)
 def test_LT_office_proves_exception_false_even_unknown_tax_type(self):
  for code in ['B00','ZZZ','',None]:
   t=fixture('0')
   if code is None:remove(t,tax()+'/taxType[1]')
   else:at(t,tax()+'/taxType[1]')['text']=code
   self.check(t,'prohibited',1)
 def test_foreign_known_excise_exempts_even_positive_witnesses(self):
  for amount,proc in [('0','10'),('1','76'),('NaN','77')]:self.check(fixture(amount,proc,foreign=True),'optional',0)
 def test_foreign_unknown_B00_or_other_tax_never_confirms_nonexemption(self):
  for code in ['B00','A35','A45','ZZZ','']:
   t=fixture('0','76',foreign=True);at(t,tax()+'/taxType[1]')['text']=code;self.check(t,'pending',0)
 def test_missing_unknown_blank_or_nonexact_office_never_LT(self):
  for code in [None,'','LTZZ9999',' '+next(c for c in offices() if c.startswith('LT'))]:
   t=fixture('0','76')
   if code is None:remove(t,OFFICE)
   else:at(t,OFFICE+'/referenceNumber[1]')['text']=code
   self.check(t,'pending',0)
 def test_target_absent_nonblank_invalid_and_blank_usage_separate(self):
  self.check(fixture('0',method=None),'prohibited',0)
  for code in ['D','Z','DD',' D','D\x00']:self.check(fixture('0',method=code),'prohibited',1)
  for code in ['',' ','\u00a0']:self.check(fixture('0',method=code),'pending',0)
 def test_tax_and_item_isolation_with_independent_R916_R918_R1130(self):
  t=fixture('0');at(t,item())['children'].append(taxrow('1',seq='2'));r=self.public(t);self.assertEqual([c['status'] for c in only(r)[1]],['prohibited','pending','pending'])
  b=at(t,tax()+'/TaxBase[1]');b['children'] += [node('quantity',text='9'),node('measurementUnitAndQualifier',text='NAR')];at(t,item()+'/supplementaryUnits[1]',True)['text']='5';r=self.public(t);self.assertEqual(len(only(r)[0]),1)
  for rule in ['R916LT','R918LT','R1130LT']:self.assertTrue(any(rule in i['rules'] for i in r['issues']),rule)
 def test_only_relevant_dependency_per_branch_and_source_failure(self):
  t=fixture('0')
  for ident in ['439COM','9CMP','446COM','17CMP','8CMP']:self.assertEqual(self.direct(t,unavailable_lists=[ident])[1][0]['status'],'prohibited')
  for ident in ['COL','snapshot']:self.assertEqual(self.direct(t,unavailable_lists=[ident])[1][0]['status'],'pending')
  self.assertEqual(self.direct(fixture('1','76'),unavailable_lists=['446COM'])[1][0]['status'],'pending')
  self.assertEqual(self.direct(fixture('0',foreign=True),unavailable_lists=['9CMP'])[1][0]['status'],'pending')
  def fail_new(ids,day):
   f=pyinspect.currentframe().f_back
   while f:
    if f.f_code.co_name=='tax_payment_prohibition':raise sqlite3.OperationalError('synthetic own source failure')
    f=f.f_back
   return dated_lists(ids,day)
  with patch('app.services.ex_conditional_validation.dated_lists',side_effect=fail_new):self.assertEqual(self.direct(t)[1][0]['status'],'pending')
 def test_duplicate_unknown_and_100th_tax_shapes_pending_422(self):
  for kind in ['method','amount','office','taxtext','unknown','leaf','max100']:
   t=fixture('0');n=at(t,tax())
   if kind=='method':n['children'].append(node('methodOfPayment',text='D'))
   elif kind=='amount':n['children'].append(node('payableTaxAmount',text='0'))
   elif kind=='office':t['children'].append(copy.deepcopy(at(t,OFFICE)))
   elif kind=='taxtext':n['text']='SYN'
   elif kind=='unknown':n['children'].append(node('ccQualifier',text='PL'))
   elif kind=='leaf':at(t,tax()+'/payableTaxAmount[1]')['children']=[node('x',text='SYN')]
   else:at(t,item())['children'] += [taxrow('0',seq=str(j)) for j in range(2,101)]
   self.assertEqual(self.direct(t)[1][0]['status'],'pending')
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_exact_positive_exception_and_profile_guard(self):
  for variant in ['positive','exception','profile']:
   s=copy.deepcopy(SPEC)
   if variant=='positive':s['rules']['R686LT']=s['rules']['R686LT'].replace('starts with "5", "7"','starts with "6"')
   elif variant=='exception':s['rules']['R686LT']=s['rules']['R686LT'].split('Remarks')[0]
   else:
    n=s['tree']
    for tag in 'GoodsShipment/GoodsItem/DutiesAndTaxes/payableTaxAmount'.split('/'):n=next(c for c in n['children'] if c['tag']==tag)
    n['facets']['fractionDigits']='3'
   self.assertEqual(self.direct(fixture('0'),s)[1][0]['status'],'pending')
 def test_single_amount_change_two_exact_model_and_report_restores(self):
  t=fixture('1');b=copy.deepcopy(t);r=self.public(t);at(t,tax()+'/payableTaxAmount[1]')['text']='0';self.check(t,'prohibited',1);t=copy.deepcopy(b);self.assertEqual(t,b);self.assertEqual(self.public(t),r);t=copy.deepcopy(b);self.assertEqual(self.public(t),r)
