"""One IE515 payableTaxAmount lexical diagnostic; no global number policy."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from unittest.mock import patch
from lxml import etree
from fastapi import HTTPException
from app.services.customs_forms import inspect,BASE
from test_ex_conditional_validation import SPEC
from test_ex_tax_payment_prohibition import fixture,at,tax,item,only,taxrow
from test_ex_location_identification import node
FORMAT='Reikia skaičiaus; trupmenai naudokite tašką.'
AMOUNT=tax()+'/payableTaxAmount[1]'
def native_valid(raw):
 xs='http://www.w3.org/2001/XMLSchema';p=BASE.parent/'xsd/ex-ie515-3.10/cdmSTypes.xsd';doc=etree.parse(str(p));typ=copy.deepcopy(doc.xpath('//xs:simpleType[@name="DutiesAndTaxesPayableTaxAmountST"]',namespaces={'xs':xs})[0]);typ.set('name','OriginalAmount');root=etree.Element('{'+xs+'}schema',nsmap={'xs':xs});root.append(typ);etree.SubElement(root,'{'+xs+'}element',name='amount',type='OriginalAmount');schema=etree.XMLSchema(root);n=etree.Element('amount')
 try:n.text=raw;return schema.validate(n)
 except ValueError:return False
def amountissues(r,path=AMOUNT):return [i for i in r['issues'] if i['path']==path and i.get('kind')!='conditional']
class TestPayableTaxLexical(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def check(self,raw,valid,procedure='10'):
  t=fixture(raw,procedure);r=self.public(t);self.assertEqual(native_valid(raw),valid,repr(raw));self.assertEqual(any(i['message']==FORMAT for i in amountissues(r)),not valid,repr(raw));self.assertEqual(at(t,AMOUNT)['text'],raw);return r
 def test_reproduced_NBSP0_now_has_format_diagnostic_and_known76_still_witness(self):
  r=self.check('\u00a00',False,'76');self.assertEqual(only(r)[1][0]['status'],'prohibited');self.assertEqual(len(only(r)[0]),1)
 def test_each_XML_whitespace_edge_remains_valid_and_raw_untouched(self):
  for c in [' ','\t','\r','\n']:self.check(c+'0'+c,True)
  self.check(' \t\r\n+0.00\n\t ',True)
 def test_nonXML_Unicode_separators_and_controls_rejected_on_both_edges(self):
  for c in ['\u00a0','\u202f','\u2003','\u2009','\u3000','\u0085','\v','\f','\x1c','\x1f','\u200b','\ufeff']:
   for raw in [c+'0','0'+c]:self.check(raw,False)
 def test_Unicode_decimal_digits_and_invalid_lexical_forms_rejected(self):
  for raw in ['\u0660','\u06f0','\uff10','+\u0660.0','.', '+','--0','1e0','NaN','INF','0,00','0.0.0','\u22120','0\x00']:self.check(raw,False)
 def test_native_signs_optional_decimal_sides_and_leading_zero_forms_allowed(self):
  for raw in ['0','+0','-0','.0','0.','+.0','-0.0','0000.00','1.','+1.25']:self.check(raw,True)
 def test_internal_XML_whitespace_is_not_removed_to_join_digits(self):
  for c in [' ','\t','\r','\n']:self.check('0'+c+'0',False)
 def test_missing_empty_XML_only_keep_original_required_diagnostic(self):
  for raw in ['', ' ', '\t\r\n']:
   r=self.public(fixture(raw));self.assertFalse(any(i['message']==FORMAT for i in amountissues(r)));self.assertTrue(any('Privaloma užpildyti' in i['message'] for i in amountissues(r)))
  t=fixture();at(t,tax())['children']=[c for c in at(t,tax())['children'] if c['tag']!='payableTaxAmount'];r=self.public(t);self.assertTrue(any(i['path']==tax()+'/payableTaxAmount' and 'Trūksta' in i['message'] for i in r['issues']))
 def test_separator_only_adds_format_without_removing_existing_required_issue(self):
  for raw in ['\u00a0','\u202f','\v']:
   r=self.public(fixture(raw));self.assertTrue(any(i['message']==FORMAT for i in amountissues(r)));self.assertTrue(any('Privaloma užpildyti' in i['message'] for i in amountissues(r)))
 def test_native_zero_witness_and_invalid_zero_are_distinct_with_same10(self):
  for raw in ['.0','0.',' \t0\r\n']:
   r=self.check(raw,True);self.assertEqual(only(r)[1][0]['status'],'prohibited')
  r=self.check('\u00a00',False);self.assertEqual(only(r)[1][0]['status'],'pending');self.assertEqual(only(r)[0],[])
 def test_foreign100_exemption_and_known76_keep_independent_format_error(self):
  t=fixture('\u00a00','76',foreign=True);r=self.public(t);self.assertTrue(any(i['message']==FORMAT for i in amountissues(r)));self.assertEqual(only(r)[1][0]['status'],'optional');self.assertEqual(only(r)[0],[])
 def test_repeated_taxes_and_items_do_not_share_lexical_state(self):
  t=fixture('0');at(t,item())['children'].append(taxrow('\u00a00',seq='2'));r=self.public(t);self.assertFalse(any(i['message']==FORMAT for i in amountissues(r)));self.assertTrue(any(i['message']==FORMAT for i in amountissues(r,tax(1,2)+'/payableTaxAmount[1]')));self.assertFalse(any(i['message']==FORMAT for i in amountissues(r,tax(2)+'/payableTaxAmount[1]')))
 def test_neighbouring_decimal_field_retains_existing_behaviour(self):
  t=fixture('1');path=tax()+'/TaxBase[1]/amount[1]';at(t,path)['text']='\u00a00';r=self.public(t);self.assertFalse(any(i['message']==FORMAT for i in amountissues(r,path)));self.assertEqual(at(t,path)['text'],'\u00a00')
 def test_existing_numeric_bound_and_fraction_diagnostics_unchanged(self):
  r=self.public(fixture('-1'));self.assertTrue(any('minInclusive 0' in i['message'] for i in amountissues(r)));self.assertFalse(any(i['message']==FORMAT for i in amountissues(r)))
  r=self.public(fixture('1.001'));self.assertTrue(any(i['message']=='Per daug skaitmenų po kablelio.' for i in amountissues(r)));self.assertFalse(any(i['message']==FORMAT for i in amountissues(r)))
  # The separately authorized value-facet regression now accepts this zero.
  self.assertTrue(native_valid('0.000'));r=self.public(fixture('0.000'));self.assertEqual(amountissues(r),[])
 def test_exact_profile_binding_guard_preserves_other_numeric_semantics(self):
  for kind in ['page','facets','rules']:
   s=copy.deepcopy(SPEC);n=s['tree']
   for tag in ['GoodsShipment','GoodsItem','DutiesAndTaxes','payableTaxAmount']:n=next(c for c in n['children'] if c['tag']==tag)
   if kind=='page':n['source_page']=149
   elif kind=='facets':n['facets']['fractionDigits']='3'
   else:n['rules']=[]
   with patch('app.services.customs_forms.profile',return_value=s):r=self.public(fixture('\u00a00'))
   self.assertFalse(any(i['message']==FORMAT for i in amountissues(r)))
 def test_structural_ambiguity_still422_no_coercion(self):
  for kind in ['duplicate','children','unknown']:
   t=fixture('\u00a00')
   if kind=='duplicate':at(t,tax())['children'].append(node('payableTaxAmount',text='0'))
   elif kind=='children':at(t,AMOUNT)['children']=[node('x',text='SYN')]
   else:at(t,tax())['children'].append(node('ccQualifier',text='PL'))
   b=copy.deepcopy(t)
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422);self.assertEqual(t,b)
 def test_one_condition_and_two_full_model_and_response_restores(self):
  t=fixture('0','76');b=copy.deepcopy(t);r=self.public(t);at(t,AMOUNT)['text']='\u00a00';changed=self.public(t);self.assertTrue(any(i['message']==FORMAT for i in amountissues(changed)));t=copy.deepcopy(b);self.assertEqual(self.public(t),r);t=copy.deepcopy(b);self.assertEqual(t,b);self.assertEqual(self.public(t),r)
