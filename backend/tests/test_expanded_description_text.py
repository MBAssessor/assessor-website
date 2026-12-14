import unittest
from copy import deepcopy
from lxml import etree
from app.services.ex_free_text import text_issues,require_description_text
from app.services.ie515_export import _xml_text
from app.domain.document_register.controlled_wording import build_facts,render
class ExpandedDescriptionTests(unittest.TestCase):
 def test_expanded_chicken_preserves_original_facts(self):
  original='700500 Chicken MDM fat 18.40% 1x12kg frozen'
  facts=build_facts(original,[])['facts'];before=deepcopy(facts)
  for template in ('compact_v1','clauses_v1'):
   value=render(facts,template)
   self.assertIn('Mechaniškai atskirta vištienos mėsa',value)
   self.assertIn('18,40 %',value);self.assertIn('1 x 12 kg',value)
   self.assertNotIn('be kaulo',value);self.assertEqual(text_issues(value),[])
   self.assertEqual(facts,before);self.assertEqual(facts['kind'],'MDM')
 def test_other_species_does_not_become_chicken(self):
  text=render(build_facts('Turkey MDM frozen',[])['facts'],'compact_v1')
  self.assertIn('kalakutienos',text);self.assertNotIn('vištienos',text)
 def test_percent_and_quotes_are_allowed_and_xml_escaped(self):
  raw="Prekė \"A\" & <B> 20,9 %; 'C' „D”"
  self.assertEqual(text_issues(raw),[])
  escaped=_xml_text(raw);self.assertIn('&quot;',escaped);self.assertIn('&amp;',escaped)
  self.assertEqual(etree.fromstring(('<v>'+escaped+'</v>').encode()).text,raw)
 def test_not_all_unicode_quotation_and_multiplier_variants_are_allowed(self):
  for char in ('×','“','–','\u00a0','🙂','\n','\t'):
   self.assertIn('R596LT_alphabet',text_issues('A'+char+'B'))
   with self.assertRaises(ValueError):require_description_text('A'+char+'B')
 def test_official_alphabet_and_run_limits(self):
  from app.services.ex_free_text import EXTRA
  for char in list(map(chr,range(32,127)))+list(EXTRA):self.assertEqual(text_issues('A'+char+'B'),[])
  self.assertEqual(text_issues('X'+'A'*7+'Y'),[])
  self.assertIn('R596LT_repetition',text_issues('X'+'A'*8+'Y'))
  self.assertEqual(text_issues('1'*30),[])
 def test_length_is_literal_not_xml_entity_length_and_never_truncated(self):
  raw='A"'*140;self.assertEqual(len(raw),280);self.assertGreater(len(_xml_text(raw)),280)
  self.assertEqual(require_description_text(raw),raw)
  with self.assertRaises(ValueError):require_description_text(raw+'B')
  self.assertEqual(raw,'A"'*140)
 def test_whitespace_edges_not_silently_cleaned(self):
  for raw in ('',' A','A ',' '):self.assertIn('R580LT',text_issues(raw))

 def test_real_goods_binding_reports_customs_rule_without_mutation(self):
  from app.services.customs_forms import profile
  from app.services.ex_information_validation import validate_information_conditions
  def tree(raw):return {'tag':'Declaration','children':[{'tag':'GoodsShipment','children':[{'tag':'GoodsItem','children':[{'tag':'descriptionOfGoods','text':raw,'children':[]}]}]}]}
  for raw,expected in [('Prekė "A" 20,9 %',False),('Pakuotė 1 × 15 kg',True),('Prekė “A”',True)]:
   t=tree(raw);before=deepcopy(t)
   issues,conditions,_=validate_information_conditions(profile('ex-ie515-3.10'),t)
   target=[i for i in issues if i['rules']==['R596LT']]
   self.assertEqual(bool(target),expected);self.assertEqual(t,before)
   if target:self.assertEqual(target[0]['path'],'Declaration/GoodsShipment[1]/GoodsItem[1]/descriptionOfGoods[1]')
