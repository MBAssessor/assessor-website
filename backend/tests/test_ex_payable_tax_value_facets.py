"""Exact value facets for one existing payableTaxAmount, without rounding."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from decimal import localcontext
from unittest.mock import patch
from lxml import etree
from app.services.customs_forms import inspect,BASE
from test_ex_conditional_validation import SPEC
from test_ex_tax_payment_prohibition import fixture,at,tax,item,only,taxrow
from test_ex_payable_tax_lexical import native_valid,amountissues,FORMAT,AMOUNT
FRACTION='Per daug skaitmenų po kablelio.'
TOTAL='Per daug skaitmenų; iš viso leidžiama 16.'
class TestPayableTaxValueFacets(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);return r
 def check(self,raw,valid,procedure='10'):
  t=fixture(raw,procedure);r=self.public(t);self.assertEqual(native_valid(raw),valid,repr(raw));self.assertEqual(not bool(amountissues(r)),valid,repr(raw));self.assertEqual(at(t,AMOUNT)['text'],raw);return r
 def test_zero_trailing_zeros_sign_and_XML_whitespace_are_same_value(self):
  for raw in ['0.000','-0.00000','+0000.0000','.0000','0.'+'0'*18,' \t000.0000\r\n']:self.check(raw,True)
 def test_nonzero_fraction_trailing_and_leading_zeros_do_not_add_precision(self):
  for raw in ['1.2300','000123.45000','0.0100','+0000.120000','10.0000','99999999999999.9900']:self.check(raw,True)
 def test_true_two_fraction_digits_and_three_significant_places_boundaries(self):
  for raw in ['0.01','0.10','0.99','1.23']:self.check(raw,True)
  for raw in ['0.001','0.0101','1.234','1.2340']:
   r=self.check(raw,False);self.assertTrue(any(i['message']==FRACTION for i in amountissues(r)));self.assertFalse(any(i['message']==TOTAL for i in amountissues(r)))
 def test_total16_integer_boundary_and_integer_trailing_zeros(self):
  for raw in ['9999999999999999','1000000000000000','1000000000000000.0000','0009999999999999999.00']:self.check(raw,True)
  for raw in ['10000000000000000','12345678901234567','10000000000000000.00']:
   r=self.check(raw,False);self.assertTrue(any(i['message']==TOTAL for i in amountissues(r)));self.assertFalse(any(i['message']==FRACTION for i in amountissues(r)))
 def test_total16_across_integer_and_fraction_parts(self):
  for raw in ['99999999999999.99','12345678901234.5600','999999999999999.9']:self.check(raw,True)
  for raw in ['123456789012345.67','999999999999999.99']:self.check(raw,False)
 def test_leading_fractional_positions_count_for_total_even_few_nonzero_digits(self):
  raw='0.'+'0'*16+'1';r=self.check(raw,False);self.assertTrue(any(i['message']==TOTAL for i in amountissues(r)));self.assertTrue(any(i['message']==FRACTION for i in amountissues(r)))
 def test_negative_nonzero_keeps_R582_bound_without_false_fraction_error(self):
  for raw in ['-1.2300','-0001.00']:
   r=self.check(raw,False);self.assertTrue(any('minInclusive 0' in i['message'] for i in amountissues(r)));self.assertFalse(any(i['message']==FRACTION for i in amountissues(r)))
 def test_negative_zero_is_not_negative_and_is_native_R686_zero_witness(self):
  r=self.check('-0.000',True);self.assertEqual(only(r)[1][0]['status'],'prohibited');self.assertEqual(len(only(r)[0]),1)
 def test_original_lexical_rejections_not_changed_to_number(self):
  for raw in ['\u00a00','\u0660','1e0','NaN','0,00']:
   r=self.public(fixture(raw,'76'));self.assertTrue(any(i['message']==FORMAT for i in amountissues(r)));self.assertFalse(any(i['message'] in [FRACTION,TOTAL] for i in amountissues(r)));self.assertEqual(only(r)[1][0]['status'],'prohibited')
 def test_R686_zero_positive_procedure_and_foreign100_exception_preserved(self):
  r=self.check('0.000',True);self.assertEqual(only(r)[1][0]['status'],'prohibited')
  r=self.check('10000000000000000',False,'76');self.assertEqual(only(r)[1][0]['status'],'prohibited')
  r=self.public(fixture('0.000','76',foreign=True));self.assertEqual(amountissues(r),[]);self.assertEqual(only(r)[1][0]['status'],'optional')
 def test_repeated_tax_and_item_precision_checks_isolated(self):
  t=fixture('0.000');at(t,item())['children'].append(taxrow('10000000000000000',seq='2'));at(t,tax(2)+'/payableTaxAmount[1]')['text']='1.2340';r=self.public(t);self.assertEqual(amountissues(r),[]);self.assertTrue(any(i['message']==TOTAL for i in amountissues(r,tax(1,2)+'/payableTaxAmount[1]')));self.assertTrue(any(i['message']==FRACTION for i in amountissues(r,tax(2)+'/payableTaxAmount[1]')))
 def test_other_decimal_field_and_existing_blank_diagnostics_unchanged(self):
  t=fixture('0.000');p=tax()+'/TaxBase[1]/amount[1]';at(t,p)['text']='1.2300';r=self.public(t);self.assertEqual(amountissues(r),[]);self.assertTrue(any(i['message']==FRACTION for i in amountissues(r,p)))
  for raw in ['', ' \t\r\n']:
   r=self.public(fixture(raw));self.assertTrue(any('Privaloma užpildyti' in i['message'] for i in amountissues(r)));self.assertFalse(any(i['message'] in [FRACTION,TOTAL] for i in amountissues(r)))
 def test_exact_profile_guard_keeps_unsupported_field_facet_semantics(self):
  s=copy.deepcopy(SPEC);n=s['tree']
  for tag in ['GoodsShipment','GoodsItem','DutiesAndTaxes','payableTaxAmount']:n=next(c for c in n['children'] if c['tag']==tag)
  n['source_page']=149
  with patch('app.services.customs_forms.profile',return_value=s):r=self.public(fixture('0.000'))
  self.assertTrue(any(i['message']==FRACTION for i in amountissues(r)))
 def test_decimal_context_precision_cannot_round_a_limit_value(self):
  with localcontext() as context:
   context.prec=2
   for raw,valid in [('99999999999999.99',True),('123456789012345.67',False),('0.000',True)]:self.check(raw,valid,'76')
 def test_very_long_exact_coefficient_rejected_without_normalize_or_rounding(self):
  raw='1234567890123456789012345678901234567890.00';r=self.public(fixture(raw,'76'));self.assertTrue(any(i['message']==TOTAL for i in amountissues(r)));self.assertFalse(any(i['message']==FRACTION for i in amountissues(r)));self.assertEqual(at(fixture(raw),AMOUNT)['text'],raw)
 def test_one_precision_condition_and_two_full_model_response_restores(self):
  t=fixture('0.000','76');b=copy.deepcopy(t);r=self.public(t);at(t,AMOUNT)['text']='0.001';self.assertTrue(any(i['message']==FRACTION for i in amountissues(self.public(t))));t=copy.deepcopy(b);self.assertEqual(self.public(t),r);t=copy.deepcopy(b);self.assertEqual(t,b);self.assertEqual(self.public(t),r)
