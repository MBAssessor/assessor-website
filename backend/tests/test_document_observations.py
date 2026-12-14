"""Exact text-span and ambiguity tests for proposed document observations."""
from copy import deepcopy
import unittest

from app.domain.document_register.cross_document import reconcile_documents
from app.domain.document_register.document_observations import extract_observations


SHA = "a" * 64


def context(parts, kind="invoice", start=1, end=None):
    text = "\n".join(parts)
    pages, offset = [], 0
    for number, part in enumerate(parts, 1):
        pages.append({"page": number, "start": offset, "end": offset + len(part),
                      "uncertain": False, "text_available": bool(part.strip()), "method": "pdf_text"})
        offset += len(part) + 1
    review = {"text": text, "pages": pages, "source_sha256": SHA}
    doc = {"logical_document_id": "logical-1", "document_id": 1, "source_sha256": SHA,
           "page_start": start, "page_end": len(parts) if end is None else end, "document_kind": kind}
    return review, doc


class DocumentObservationTests(unittest.TestCase):
    def test_labelled_values_references_and_absolute_unicode_spans(self):
        review, doc = context(["Šaltinis\nInvoice number: INV-1\nInvoice date: 2026-08-13\nInvoice issuer: Seller LT\n"
                               "Currency: EUR\nNet weight kg: 10.500\nIncoterm: FCA\nIncoterm place: Vilnius\n"
                               "CMR number: CMR-123\nShipment reference: S-1\n"])
        original = deepcopy((review, doc))
        result = extract_observations(review, doc)
        self.assertEqual(result["document"]["fields"]["net_weight"]["value"], "10.5")
        self.assertEqual(result["document"]["fields"]["mass_unit"]["value"], "kg")
        refs = result["document"]["references"]
        self.assertEqual({ref["kind"] for ref in refs}, {"invoice", "transport", "shipment"})
        invoice = next(ref for ref in refs if ref["kind"] == "invoice")
        self.assertEqual(invoice["value"], {"number": "INV-1", "date": "2026-08-13", "issuer": "Seller LT"})
        for obs in [*result["document"]["fields"].values(), *refs]:
            evidence = obs["evidence"]
            self.assertEqual(review["text"][evidence["start"]:evidence["end"]], evidence["raw_value"])
        self.assertEqual((review, doc), original)
        self.assertFalse(result["can_apply"])

    def test_packing_table_without_amounts_with_item_and_lot(self):
        review, doc = context(["Item code  Lot  Description  Net weight kg  Gross weight kg  Package count\n"
                               "SKU-1  LOT-1  Chicken  10.5  11  2\n"
                               "SKU-2  LOT-2  Fish  20  21  3\n"], kind="packing_list")
        result = extract_observations(review, doc)
        self.assertEqual(len(result["lines"]), 2)
        row = result["lines"][0]
        self.assertEqual([ref["kind"] for ref in row["references"]], ["item", "lot"])
        self.assertEqual(row["fields"]["gross_weight"]["value"], "11")
        self.assertEqual(row["fields"]["mass_unit"]["value"], "kg")
        self.assertNotIn("line_amount", row["fields"])
        self.assertNotIn("gross_weight", result["document"]["fields"])

    def test_invoice_table_candidates_without_item_ref_do_not_invent_reference(self):
        review, doc = context(["Description  Quantity  Unit  Amount  Currency\n"
                               "Chicken  2  kg  10  EUR\n"])
        result = extract_observations(review, doc)
        self.assertEqual(len(result["lines"]), 1)
        self.assertEqual(result["lines"][0]["references"], [])

    def test_unrecognized_single_space_table_is_not_guessed(self):
        review, doc = context(["SKU Description Amount Currency\nSKU-1 Chicken 10 EUR\n"])
        result = extract_observations(review, doc)
        self.assertEqual(result["lines"], [])
        self.assertIn("structured_goods_table_unavailable", [warning["code"] for warning in result["warnings"]])

    def test_ambiguous_numbers_not_normalized_or_discarded(self):
        review, doc = context(["Gross weight kg: 1,000\nPackage count: 2.5\n"
                               "SKU  Net weight kg\nSKU-1  1,23\n"])
        result = extract_observations(review, doc)
        self.assertIsNone(result["document"]["fields"]["gross_weight"]["value"])
        self.assertEqual(result["document"]["fields"]["gross_weight"]["evidence"]["raw_value"], "1,000")
        self.assertIsNone(result["document"]["fields"]["package_count"]["value"])
        self.assertIsNone(result["lines"][0]["fields"]["net_weight"]["value"])
        self.assertEqual(len([warning for warning in result["warnings"] if warning["code"] == "field_normalization_uncertain"]), 3)

    def test_duplicate_document_values_conflict_without_winner(self):
        review, doc = context(["Net weight kg: 10\nNet weight kg: 11\n"])
        result = extract_observations(review, doc)
        self.assertNotIn("net_weight", result["document"]["fields"])
        conflict = next(warning for warning in result["warnings"] if warning["code"] == "document_field_conflict")
        self.assertEqual([candidate["value"] for candidate in conflict["candidates"]], ["10", "11"])

    def test_corrobating_decimal_values_not_false_conflict(self):
        review, doc = context(["Net weight kg: 10.00\nNet weight kg: 10\n"])
        result = extract_observations(review, doc)
        self.assertEqual(result["document"]["fields"]["net_weight"]["value"], "10")
        self.assertNotIn("document_field_conflict", [warning["code"] for warning in result["warnings"]])

    def test_awb_chargeable_stays_separate_and_no_role_or_total_inheritance(self):
        review, doc = context(["Chargeable weight kg: 100\nGross weight kg: 80\nShipper: Carrier\n"
                               "SKU  Chargeable weight kg\nSKU-1  100\n"], kind="awb")
        result = extract_observations(review, doc)
        fields = result["document"]["fields"]
        self.assertEqual(fields["chargeable_weight"]["value"], "100")
        self.assertEqual(fields["gross_weight"]["value"], "80")
        self.assertNotIn("exporter", fields)
        self.assertNotIn("gross_weight", result["lines"][0]["fields"])

    def test_document_segment_bounds_and_repeated_headers(self):
        review, doc = context(["Currency: USD\nSKU  Net weight kg\nBAD  999\n",
                               "SKU  Net weight kg\nA  1\n",
                               "SKU  Net weight kg\nB  2\n"], kind="packing_list", start=2)
        result = extract_observations(review, doc)
        self.assertEqual(len(result["lines"]), 2)
        self.assertNotIn("currency", result["document"]["fields"])
        self.assertEqual([row["fields"]["net_weight"]["evidence"]["page"] for row in result["lines"]], [2, 3])

    def test_header_duplicates_and_structure_mismatch_warn(self):
        review, doc = context(["SKU  Net weight kg  Net weight kg\nA  1  2\n\n"
                               "SKU  Gross weight kg\nA   very   unclear   3\n"])
        result = extract_observations(review, doc)
        self.assertEqual(result["lines"], [])
        codes = [warning["code"] for warning in result["warnings"]]
        self.assertIn("table_duplicate_headers", codes)
        self.assertIn("table_row_structure_uncertain", codes)

    def test_goods_row_named_seller_not_misread_as_document_label(self):
        review, doc = context(["Description  Amount  Currency\nSeller  10  EUR\n"])
        result = extract_observations(review, doc)
        self.assertEqual(result["lines"][0]["fields"]["description"]["value"], "Seller")
        self.assertNotIn("seller", result["document"]["fields"])

    def test_invoice_reference_incomplete_conflicting_or_ambiguous_date(self):
        for body in ["Invoice number: INV-1\nInvoice date: 2026-08-13\n",
                     "Invoice number: INV-1\nInvoice number: INV-2\nInvoice date: 2026-08-13\nInvoice issuer: Seller\n",
                     "Invoice number: INV-1\nInvoice date: 08/09/2026\nInvoice issuer: Seller\n"]:
            with self.subTest(body=body):
                review, doc = context([body])
                result = extract_observations(review, doc)
                self.assertFalse(any(ref["kind"] == "invoice" for ref in result["document"]["references"]))
                self.assertTrue(any(warning["code"].startswith("invoice_identity") for warning in result["warnings"]))

    def test_explicit_unknown_not_zero_and_no_description_count_inference(self):
        review, doc = context(["Description  Amount  Currency\n1x15kg  10  EUR\n-  0  EUR\n"])
        result = extract_observations(review, doc)
        self.assertNotIn("package_count", result["lines"][0]["fields"])
        self.assertIsNone(result["lines"][1]["fields"]["description"]["value"])
        self.assertEqual(result["lines"][1]["fields"]["line_amount"]["value"], "0")

    def test_total_row_not_goods_and_no_silent_row_truncation(self):
        review, doc = context(["SKU  Net weight kg\nA  1\nTotal  1\n"])
        result = extract_observations(review, doc)
        self.assertEqual(len(result["lines"]), 1)
        self.assertIn("table_total_not_goods", [warning["code"] for warning in result["warnings"]])
        review, doc = context(["SKU  Net weight kg\n" + "".join(f"SKU-{number}  1\n" for number in range(201))])
        with self.assertRaisesRegex(ValueError, "document_observations_row_limit"):
            extract_observations(review, doc)

    def test_unknown_mass_units_and_payable_totals_not_assumed(self):
        review, doc = context(["Net weight: 10\nGross weight: 20\nGrand total: 100\n"
                               "Invoice goods total: 80\n"])
        result = extract_observations(review, doc)
        self.assertIsNone(result["document"]["fields"]["net_weight"]["value"])
        self.assertIsNone(result["document"]["fields"]["gross_weight"]["value"])
        self.assertNotIn("mass_unit", result["document"]["fields"])
        self.assertEqual(result["document"]["fields"]["total_amount"]["value"], "80")
        self.assertIn("non_goods_total_not_used", [warning["code"] for warning in result["warnings"]])
        review, doc = context(["Mass unit: kg\nNet weight: 10\nGross weight: 20 kg\n"])
        result = extract_observations(review, doc)
        self.assertEqual(result["document"]["fields"]["net_weight"]["value"], "10")
        self.assertEqual(result["document"]["fields"]["gross_weight"]["value"], "20")

    def test_uncertain_page_visible_and_shape_source_checks(self):
        review, doc = context(["Currency: EUR\n"])
        review["pages"][0]["uncertain"] = True
        result = extract_observations(review, doc)
        self.assertIn("page_ocr_uncertain", [warning["code"] for warning in result["warnings"]])
        review["source_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "source_mismatch"):
            extract_observations(review, doc)
        review["source_sha256"] = SHA
        doc["page_end"] = 3
        with self.assertRaises(ValueError):
            extract_observations(review, doc)

    def test_extracted_outputs_are_compatible_with_matching_and_deterministic(self):
        review, doc = context(["Invoice number: INV-1\nInvoice date: 2026-08-13\nInvoice issuer: Seller\n"
                               "SKU  Description  Amount  Currency\nA  Goods  10  EUR\n"])
        result = extract_observations(review, doc)
        first = reconcile_documents(scope_id="draft19", source_fingerprint="b" * 64,
                                    documents=[result["document"]], lines=result["lines"])
        second_result = extract_observations(review, doc)
        second = reconcile_documents(scope_id="draft19", source_fingerprint="b" * 64,
                                     documents=[second_result["document"]], lines=second_result["lines"])
        self.assertEqual(first["proposal_fingerprint"], second["proposal_fingerprint"])

    def test_flattened_commercial_header_consistent_comma_numbers_exact_spans(self):
        review, doc = context(["Currency: EUR\nDelivery conditions FCA Free Carrier\n"
                               "Item Item name BarCode Custom code Sales Package Qty. Price Amount\nQty.\n"
                               "SKU-99 Chicken frozen 12345678 12345678 = kg 1 200,000 0,250 300,00\n"
                               "Netto Weight, kg 1 200,000\n"])
        result = extract_observations(review, doc)
        self.assertEqual(len(result["lines"]), 1)
        row = result["lines"][0]
        expected = {"description": "Chicken frozen", "hs_code": "12345678", "unit": "kg",
                    "quantity": "1200", "line_amount": "300", "currency": "EUR"}
        self.assertNotIn('unit_price',row['fields'])
        for field, value in expected.items():
            self.assertEqual(row["fields"][field]["value"], value)
            source = row["fields"][field]["evidence"]
            self.assertEqual(review["text"][source["start"]:source["end"]], source["raw_value"])
        self.assertEqual(row["references"][0]["value"], "SKU-99")
        self.assertEqual(row["fields"]["quantity"]["evidence"]["raw_value"], "1 200,000")
        self.assertEqual(result["document"]["fields"]["net_weight"]["value"], "1200")
        self.assertEqual(result["document"]["fields"]["incoterm"]["value"], "FCA")
        self.assertNotIn("net_weight", row["fields"])

    def test_flattened_glued_barcode_description_remains_unknown(self):
        review, doc = context(["Item Item name BarCode Custom code Sales Package Qty. Price Amount\n"
                               "SKU-99 Chicken fro12345678 12345678 = kg 1 200,000 0,250 300,00\n"])
        result = extract_observations(review, doc)
        row = result["lines"][0]
        self.assertIsNone(row["fields"]["description"]["value"])
        self.assertEqual(row["fields"]["description"]["evidence"]["raw_value"], "Chicken fro12345678")
        self.assertEqual(row["fields"]["hs_code"]["value"], "12345678")
        self.assertIn("flattened_description_barcode_boundary_uncertain", [warning["code"] for warning in result["warnings"]])

    def test_flattened_row_without_header_or_inconsistent_locale_not_guessed(self):
        body = "SKU-99 Chicken 12345678 12345678 = kg 1 200,000 unreadable 300.00\n"
        review, doc = context([body])
        self.assertEqual(extract_observations(review, doc)["lines"], [])
        review, doc = context(["Item Item name BarCode Custom code Sales Package Qty. Price Amount\n" + body])
        result = extract_observations(review, doc)
        self.assertEqual(result["lines"], [])
        self.assertIn("flattened_table_mixed_number_formats", [warning["code"] for warning in result["warnings"]])

    def test_cmr_explicit_net_kg_and_packing_layout_limit_visible(self):
        review, doc = context(["Total neto: 1 200,00 kg\n"], kind="cmr")
        result = extract_observations(review, doc)
        self.assertEqual(result["document"]["fields"]["net_weight"]["value"], "1200")
        self.assertEqual(result["document"]["fields"]["mass_unit"]["evidence"]["raw_value"], "kg")
        self.assertEqual(result["lines"], [])
        review, doc = context(["Вес Вес нетто,\nТара брутто,\n2 5 8 10\n"], kind="packing_list")
        result = extract_observations(review, doc)
        self.assertEqual(result["lines"], [])
        self.assertIn("packing_multiline_layout_required", [warning["code"] for warning in result["warnings"]])


if __name__ == "__main__":
    unittest.main()
