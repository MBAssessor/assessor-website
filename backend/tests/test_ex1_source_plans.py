import json
import unittest
from app.domain.document_register.ex1_source_plans import normalize_path,source_plan

class Ex1SourcePlansTests(unittest.TestCase):
    def test_indexed_paths_normalize(self):
        self.assertEqual(normalize_path('IE515/Declaration/GoodsShipment[1]/GoodsItem[27]/netMass'),'Declaration/GoodsShipment/GoodsItem/netMass')
    def test_invalid_paths_do_not_map(self):
        for path in ('',None,'Other/Exporter','Declaration/GoodsItem[0]/netMass','Declaration/../Exporter','Declaration//Exporter'):
            with self.subTest(path=path):self.assertFalse(source_plan(path)['mapped'])
    def test_unknown_leaf_explicit_todo(self):
        plan=source_plan('Declaration/UnknownField');self.assertFalse(plan['mapped']);self.assertEqual(plan['transfer_mode'],'no_automatic_write')
    def test_no_plan_claims_requirement_or_readiness(self):
        for path in ('Declaration/security','Declaration/Exporter/name','Declaration/GoodsShipment/GoodsItem/statisticalValue'):
            p=source_plan(path);self.assertFalse(p['requirement_defined']);self.assertFalse(p['automatic_save']);self.assertFalse(p['ready_for_submission'])
    def test_invoice_total_disallows_unit_price_multiplication(self):
        self.assertIn('no_quantity_times_unit_price_check',source_plan('Declaration/totalAmountInvoiced')['constraints'])
    def test_consignee_priority_not_payer(self):
        p=source_plan('Declaration/GoodsShipment/Consignment/Consignee/Address/country');self.assertEqual(p['source_kinds'][0],'invoice_consignee');self.assertIn('payer_or_buyer_does_not_replace_explicit_consignee',p['constraints'])
    def test_origin_not_exporter_country(self):
        p=source_plan('Declaration/GoodsShipment[1]/GoodsItem[2]/countryOfOrigin');self.assertIn('exporter_dispatch_manufacturing_address_not_automatically_origin',p['constraints'])
    def test_validity_not_issue_date(self):
        p=source_plan('Declaration/GoodsShipment[1]/SupportingDocument[1]/dateOfValidity');self.assertEqual(p['plan_id'],'document_validity');self.assertIn('issue_or_loading_date_not_dateOfValidity',p['constraints'])
    def test_number_absence_not_ocr_failure(self):
        self.assertIn('B_N_only_after_confirmed_absent_number_not_OCR_failure',source_plan('Declaration/GoodsShipment/SupportingDocument/referenceNumber')['constraints'])
    def test_transport_leg_separate(self):
        self.assertNotEqual(source_plan('Declaration/GoodsShipment/Consignment/DepartureTransportMeans/identificationNumber')['plan_id'],source_plan('Declaration/GoodsShipment/Consignment/ActiveBorderTransportMeans/identificationNumber')['plan_id'])
    def test_mif_unknown_not_zero(self):
        p=source_plan('Declaration/GoodsShipment/GoodsItem/statisticalValue');self.assertEqual(p['transfer_mode'],'calculation');self.assertIn('unknown_costs_not_zero',p['constraints'])
    def test_units_require_commodity_requirement(self):
        self.assertIn('unit_must_match_selected_commodity_requirement',source_plan('Declaration/GoodsShipment/GoodsItem/supplementaryUnits')['constraints'])
    def test_local_policy_label_is_not_official_rule(self):
        p=source_plan('Declaration/security');self.assertEqual(p['authority'],'application_source_policy');self.assertEqual(p['local_policies'],['export_combined_security_preferred'])
    def test_result_isolated_and_json_safe(self):
        p=source_plan('Declaration/invoiceCurrency');p['source_kinds'].clear();self.assertTrue(source_plan('Declaration/invoiceCurrency')['source_kinds']);json.dumps(p)
    def test_sequence_is_derived_not_customer_question(self):
        self.assertEqual(source_plan('Declaration/GoodsShipment[1]/Consignment[1]/TransportDocument[2]/sequenceNumber')['transfer_mode'],'derived_sequence')
    def test_real_profile_export_country_and_item_destination(self):
        self.assertEqual(source_plan('Declaration/GoodsShipment[1]/GoodsItem[1]/countryOfExport')['plan_id'],'country_export')
        self.assertEqual(source_plan('Declaration/GoodsShipment[1]/GoodsItem[1]/countryOfDestination')['plan_id'],'country_destination')
    def test_customs_acceptance_date_is_not_invoice_date(self):
        p=source_plan('Declaration/GoodsShipment/dateOfAcceptance');self.assertEqual(p['source_kinds'],['authoritative_customs_event']);self.assertEqual(p['transfer_mode'],'external_event_no_automatic_write')
    def test_XML_exchange_rate_is_contract_rate_not_daily_MIF_rate(self):
        p=source_plan('Declaration/exchangeRate')
        self.assertEqual(p['source_kinds'],['contract_fixed_exchange_rate','client_contract','operator_confirmed_source'])
        self.assertIn('optional_contract_rate_R726LT_not_MIF_daily_rate',p['constraints'])
        self.assertIn('do_not_copy_daily_92LT_to_XML_exchangeRate',p['constraints'])
        self.assertNotIn('dated_92LT_reference',p['source_kinds'])
        self.assertFalse(p['requirement_defined'])

if __name__=='__main__':unittest.main()
