import unittest
from app.domain.document_register.ex1_source_plans import source_plan
from app.domain.document_register.ex1_collection_catalog import build_catalog
from app.services.customs_forms import profile
GAPS=['Declaration/specificCircumstanceIndicator', 'Declaration/internalCurrencyUnit', 'Declaration/DeferredPayments/sequenceNumber', 'Declaration/DeferredPayments/deferredPayment', 'Declaration/SupervisingCustomsOffice/referenceNumber', 'Declaration/GoodsShipment/Warehouse/type', 'Declaration/GoodsShipment/Warehouse/identifier', 'Declaration/GoodsShipment/AdditionalSupplyChainActor/sequenceNumber', 'Declaration/GoodsShipment/AdditionalSupplyChainActor/role', 'Declaration/GoodsShipment/AdditionalSupplyChainActor/identificationNumber', 'Declaration/GoodsShipment/Consignment/referenceNumberUCR', 'Declaration/GoodsShipment/Consignment/CountryOfRoutingOfConsignment/sequenceNumber', 'Declaration/GoodsShipment/Consignment/CountryOfRoutingOfConsignment/country', 'Declaration/GoodsShipment/GoodsItem/referenceNumberUCR', 'Declaration/GoodsShipment/GoodsItem/totalDutiesAndTaxesAmount', 'Declaration/GoodsShipment/GoodsItem/cusCode', 'Declaration/GoodsShipment/GoodsItem/AdditionalSupplyChainActor/sequenceNumber', 'Declaration/GoodsShipment/GoodsItem/AdditionalSupplyChainActor/role', 'Declaration/GoodsShipment/GoodsItem/AdditionalSupplyChainActor/identificationNumber', 'Declaration/GoodsShipment/GoodsItem/DangerousGoods/sequenceNumber', 'Declaration/GoodsShipment/GoodsItem/DangerousGoods/unNumber', 'Declaration/GoodsShipment/GoodsItem/Vehicle/brand', 'Declaration/GoodsShipment/GoodsItem/Vehicle/model', 'Declaration/GoodsShipment/GoodsItem/Vehicle/colour', 'Declaration/GoodsShipment/GoodsItem/Vehicle/yearOfProduction', 'Declaration/GoodsShipment/GoodsItem/Vehicle/vinNumber', 'Declaration/GoodsShipment/GoodsItem/Vehicle/engineNumber', 'Declaration/GoodsShipment/GoodsItem/Vehicle/powerOfEngine', 'Declaration/GoodsShipment/GoodsItem/Vehicle/capacityOfEngine', 'Declaration/GoodsShipment/GoodsItem/Vehicle/typeOfFuel', 'Declaration/GoodsShipment/GoodsItem/Vehicle/description', 'Declaration/GoodsShipment/GoodsItem/Gun/sequenceNumber', 'Declaration/GoodsShipment/GoodsItem/Gun/category', 'Declaration/GoodsShipment/GoodsItem/Gun/type', 'Declaration/GoodsShipment/GoodsItem/Gun/model', 'Declaration/GoodsShipment/GoodsItem/Gun/calibre', 'Declaration/GoodsShipment/GoodsItem/Gun/description', 'Declaration/GoodsShipment/GoodsItem/Gun/SerialNumber/sequenceNumber', 'Declaration/GoodsShipment/GoodsItem/Gun/SerialNumber/number']
class SourceCompletionTests(unittest.TestCase):
 def test_all_39_exact_fields_covered_without_approval(self):
  for path in GAPS:
   with self.subTest(path=path):
    p=source_plan(path);self.assertTrue(p['mapped']);self.assertFalse(p['automatic_save']);self.assertFalse(p['ready_for_submission']);self.assertFalse(p['requirement_defined']);self.assertEqual(p['policy_version'],2)
 def test_real_official_profile_no_source_plan_gaps(self):
  c=build_catalog(profile('ex-ie515-3.10'));self.assertTrue(c['source']['verified']);self.assertEqual(c['mapped_source_field_count'],234);self.assertEqual(c['non_system_field_count'],234);self.assertFalse(c['ready_for_submission']);self.assertFalse(c['all_official_rules_implemented']);self.assertEqual(c['policy_version'],2)
 def test_new_sequence_fields_are_not_client_facts(self):
  for p in GAPS:
   if p.endswith('/sequenceNumber'):self.assertEqual(source_plan(p)['transfer_mode'],'derived_sequence')
 def test_unrecognised_new_subfield_is_not_wildcard_covered(self):
  for parent in ('Warehouse','AdditionalSupplyChainActor','GoodsItem/Vehicle','GoodsItem/Gun','GoodsItem/DangerousGoods'):
   self.assertFalse(source_plan('Declaration/GoodsShipment/'+parent+'/unsupportedFutureField')['mapped'])
 def test_vehicle_goods_not_transport_truck(self):self.assertIn('declared_vehicle_goods_only_not_carrier_truck',source_plan('Declaration/GoodsShipment/GoodsItem/Vehicle/vinNumber')['constraints'])
 def test_controlled_goods_no_permission_inference(self):self.assertIn('no_inferred_licence_or_permission',source_plan('Declaration/GoodsShipment/GoodsItem/Gun/category')['constraints'])
 def test_deferment_not_invoice_payment_terms(self):self.assertIn('not_invoice_payment_terms',source_plan('Declaration/DeferredPayments/deferredPayment')['constraints'])
 def test_internal_currency_not_INV_default(self):
  p=source_plan('Declaration/internalCurrencyUnit');self.assertIn('not_invoice_currency',p['constraints']);self.assertIn('no_implicit_EUR_default',p['constraints'])
 def test_route_not_fabricated_and_sequence_derived(self):
  root='Declaration/GoodsShipment/Consignment/CountryOfRoutingOfConsignment/'
  self.assertIn('known_route_not_full_itinerary_proof',source_plan(root+'country')['constraints']);self.assertEqual(source_plan(root+'sequenceNumber')['transfer_mode'],'derived_sequence')
 def test_warehouse_not_physical_storage_address(self):self.assertIn('physical_cold_store_not_automatically_customs_warehouse',source_plan('Declaration/GoodsShipment/Warehouse/identifier')['constraints'])
 def test_UCR_not_LRN(self):self.assertIn('not_internal_LRN_or_MRN',source_plan('Declaration/GoodsShipment/Consignment/referenceNumberUCR')['constraints'])
 def test_postcode_local_waiver_removed(self):self.assertNotIn('LOCAL_EX1_RECIPIENT_POSTCODE',source_plan('Declaration/GoodsShipment/Consignment/Consignee/Address/postcode')['local_policies'])

 def test_missing_sequence_does_not_prepare_client_question(self):
  from test_ex1_collection_catalog import case,setv,SPEC
  from copy import deepcopy
  from app.domain.document_register.ex1_collection_catalog import evaluate
  t=case();setv(t,'GoodsShipment/GoodsItem/DangerousGoods/unNumber','3480');old=deepcopy(t)
  r=evaluate(SPEC,t,{'field_conditions':[],'issues':[]})
  task=next(x for x in r['tasks'] if x['path'].endswith('/DangerousGoods[1]/sequenceNumber[1]'))
  self.assertEqual(task['action'],'derive_selected_record_sequence');self.assertIsNone(task['question_draft']);self.assertEqual(t,old)
 def test_customs_event_is_not_a_question_to_client(self):
  from test_ex1_collection_catalog import case,SPEC
  from app.domain.document_register.ex1_collection_catalog import evaluate
  path='Declaration/GoodsShipment[1]/dateOfAcceptance[1]'
  r=evaluate(SPEC,case(),{'field_conditions':[{'path':path,'status':'required','rules':['R660LT'],'reason':'Synthetic applicability input for routing-policy test'}],'issues':[]})
  task=next(x for x in r['tasks'] if x['path']==path)
  self.assertEqual(task['action'],'await_authoritative_customs_event');self.assertIsNone(task['question_draft'])
 def test_unused_special_groups_not_new_missing_fields(self):
  from test_ex1_collection_catalog import case,report
  r=report(case());rows=[x for x in r['rows'] if any('/'+group+'/' in x['schema_path'] for group in ('Gun','Vehicle','Warehouse','DangerousGoods'))]
  self.assertTrue(rows);self.assertTrue(all(x['state']=='not_applicable' for x in rows))
