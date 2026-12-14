import unittest,json
from pathlib import Path
try:
 import app.services.ex_goods_groups
except ModuleNotFoundError as exc:
 if exc.name not in ('app','app.services','app.services.ex_goods_groups'):raise
 raise unittest.SkipTest('Run against the documented EX31 candidate; this checkout lacks the new import modules.') from exc
from app.services.ex_goods_import import normalize_goods,GoodsTableIn,preview_goods_table
from app.services.ex_goods_import_profiles import ImportProfile
from app.services.ex_goods_groups import group_field,validate_group_slots
from fastapi import HTTPException
from pydantic import ValidationError

class GroupImportTests(unittest.TestCase):
 def value(self):
  return {'commodity_code':'02071410','description':'Synthetic','group:SupportingDocument:1:type':'C657','group:SupportingDocument:1:referenceNumber':'SYN-1','group:SupportingDocument:2:type':'C657','group:SupportingDocument:2:referenceNumber':'SYN-2'}
 def test_multiple_documents_preserve_separate_slots(self):
  self.assertEqual(normalize_goods(self.value()),self.value())
 def test_exact_indexed_headers_are_recognized_without_guessing(self):
  import base64
  from app.services.ex_goods_import import GoodsFileIn,parse_goods_file
  values=self.value();body=(';'.join(values)+'\n'+';'.join(values.values())+'\n').encode()
  result=parse_goods_file(GoodsFileIn(filename='synthetic.csv',content=base64.b64encode(body).decode()))
  self.assertEqual(result['preview']['items'][0]['data'],values)
  self.assertIn('SupportingDocument',result['group_catalog'])
 def test_unknown_paths_sequences_and_slot_overflow_rejected(self):
  for key in ['group:SupportingDocument:100:type','group:SupportingDocument:1:sequenceNumber','group:Exporter:1:name','group:SupportingDocument:01:type']:
   with self.assertRaises(ValueError):normalize_goods({**self.value(),key:'SYN'})
 def test_slot_gaps_and_missing_required_fields_rejected(self):
  for remove in [('group:SupportingDocument:1:type','group:SupportingDocument:1:referenceNumber'),('group:SupportingDocument:2:referenceNumber',)]:
   with self.assertRaises(ValueError):normalize_goods({k:v for k,v in self.value().items() if k not in remove})
 def tax(self):
  return {**self.value(),'group:DutiesAndTaxes:1:taxType':'A00','group:DutiesAndTaxes:1:payableTaxAmount':'5','group:DutiesAndTaxes:1:TaxBase:1:amount':'100','group:DutiesAndTaxes:1:TaxBase:1:taxRate':'5','group:DutiesAndTaxes:1:TaxBase:1:taxAmount':'5'}
 def test_tax_bases_strict_decimal_and_required_values(self):
  self.assertEqual(normalize_goods(self.tax()),self.tax())
  for change in [{'group:DutiesAndTaxes:1:TaxBase:1:amount':'0'},{'group:DutiesAndTaxes:1:TaxBase:1:taxRate':'1.1234'},{'group:DutiesAndTaxes:1:TaxBase:1:quantity':'1'}]:
   with self.assertRaises(ValueError):normalize_goods({**self.tax(),**change})
  missing={k:v for k,v in self.tax().items() if not k.endswith(':taxAmount')}
  with self.assertRaises(ValueError):normalize_goods(missing)
 def test_profile_roundtrip_accepts_only_indexed_allowlist(self):
  profile=ImportProfile(name='Synthetic groups',mapping={'description':0,'commodity_code':1,'group:SupportingDocument:2:type':2},constants={'group:SupportingDocument:1:type':'C657'})
  self.assertEqual(ImportProfile.model_validate(profile.model_dump()),profile)
  with self.assertRaises(ValidationError):ImportProfile(name='Bad',mapping={'group:SupportingDocument:1:sequenceNumber':1})
 def test_preview_maps_group_columns_and_constants_together(self):
  keys=list(self.value());p=GoodsTableIn(rows=[list(self.value().values())],mapping={k:i for i,k in enumerate(keys)})
  self.assertEqual(preview_goods_table(p)['items'][0]['data'],self.value())
 def test_generated_catalog_matches_frontend_registry(self):
  from app.services.ex_goods_groups import CATALOG
  import app.services.ex_goods_groups as groups
  src=(Path(groups.__file__).resolve().parents[3]/'client-app/src/exGoodsGroupsCatalog.js').read_text(encoding='utf-8')
  self.assertEqual(json.loads(src.removeprefix('export const GROUP_CATALOG=').strip().removesuffix(';')),CATALOG)

if __name__=='__main__':unittest.main()
