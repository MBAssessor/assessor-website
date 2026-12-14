import unittest
from types import SimpleNamespace
from unittest.mock import patch
from app.domain.document_register import descriptions
from app.domain.document_register.descriptions import _same_product_state_position as position

class ContextTests(unittest.TestCase):
 def test_exact_same_product_complete_state(self):
  self.assertGreaterEqual(position('1 215800 Chicken MDM fat 20.9% 1x15kg frozen 18,825.00','215800 Chicken MDM fat 20.9% 1x15kg fro'),0)
 def test_other_product_and_embedded_sku_rejected(self):
  for text in ('215801 Chicken MDM fat 20.9% 1x15kg frozen','1215800 Chicken MDM fat 20.9% 1x15kg frozen','215800 Turkey MDM fat 20.9% 1x15kg frozen','215800 Chicken MDM fat 20.9% 1x12kg frozen','Frozen goods heading','215800 Chicken MDM fat 20.9% 1x15kg fro24513059'):
   with self.subTest(text=text):self.assertEqual(position(text,'215800 Chicken MDM fat 20.9% 1x15kg fro'),-1)
 def test_unknown_abbreviation_not_expanded(self):
  self.assertEqual(position('Chicken frozen','Chicken frz'),-1)

 def test_generic_product_without_sku_cannot_borrow_state(self):
  self.assertEqual(position('Chicken frozen','Chicken fro'),-1)

 def test_code_origin_and_mass_pages_are_not_description_evidence(self):
  original='215800 Chicken MDM fat 20.9% 1x15kg fro'
  texts=['215800 Chicken MDM fat 20.9% 1x15kg frozen 20700 02071410 21390',original,'Other page',original.replace(' fro',' frozen')]
  text='';pages=[]
  for n,value in enumerate(texts,1):
   start=len(text);text+=value;pages.append({'page':n,'start':start,'end':len(text)});text+='\n'
  review={'text':text,'pages':pages,'source_sha256':'a'*64}
  line={'line_id':'line1','logical_document_id':'inv1','field_provenance':{'description':{'document_id':67,'page':2},'hs_code':{'document_id':67,'page':1},'origin':{'document_id':68,'page':1},'net_weight':{'document_id':67,'page':6}}}
  registry=[{'logical_id':'inv1','confirmed':True,'document_kind':'invoice','document_id':67,'page_start':2,'page_end':2},
            {'logical_id':'quality1','confirmed':True,'document_kind':'quality_certificate','document_id':67,'page_start':4,'page_end':4}]
  snapshot={'goods':{'lines':[line]},'registry':{'documents':registry}}
  target={'line_ids':['line1'],'original_description':original,'target_id':'line:line1'}
  with patch.object(descriptions.preview,'_source',return_value=(review,None)) as source:
   result=descriptions._model_context(None,None,[SimpleNamespace(id=67),SimpleNamespace(id=68)],1,snapshot,target)
  self.assertEqual([(v['document_id'],v['page']) for v in result['evidence']],[(67,2),(67,4)])
  self.assertEqual(source.call_count,1)
  line['field_provenance']['description']={'document_id':67,'page':1}
  with patch.object(descriptions.preview,'_source',return_value=(review,None)):
   result=descriptions._model_context(None,None,[SimpleNamespace(id=67)],1,snapshot,target)
  self.assertIn((67,1),[(v['document_id'],v['page']) for v in result['evidence']])
