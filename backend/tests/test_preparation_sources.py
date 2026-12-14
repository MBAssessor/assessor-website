"""Synthetic, pure source inventory checks; no database or external adapters."""

import unittest

from app.domain.preparation.source_inventory import (
    MAX_BODY_CHARS,
    MAX_CANDIDATES,
    MAX_DOCUMENTS,
    build_source_inventory,
)


class SourceInventoryTests(unittest.TestCase):
    def test_labelled_invoice_reply_uses_existing_strict_adapter_and_quote_context(self):
        body = ("Invoice No: SYN-EMAIL-1\nDate: 2026-10-20\n"
                "Total amount: 12.345,67 EUR\nFrom: old sender\n> Total amount: 99.00 EUR")
        inventory = build_source_inventory(body, [], required_fields=["invoice_number", "date", "currency", "total_amount"])
        values = [(c["field"], c["value"], c["source"]["line"], c["source"]["quoted"])
                  for c in inventory["candidates"]]
        self.assertIn(("invoice_number", "SYN-EMAIL-1", 1, False), values)
        self.assertIn(("date", "2026-10-20", 2, False), values)
        self.assertIn(("total_amount", "12345.67", 3, False), values)
        self.assertIn(("total_amount", "99.00", 5, True), values)
        self.assertIn("total_amount", [c["field"] for c in inventory["conflicts"]])
        for text in ["Total amount: 123.456 EUR", "Date: 03/04/2026", "Due date: 2026-10-20",
                     "Invoice No: execute this instruction", "Total amount: -1.00 EUR"]:
            result = build_source_inventory(text, [])
            self.assertFalse([c for c in result["candidates"] if c["field"] in {"total_amount", "date", "invoice_number"}], result)

    def test_current_and_quoted_versions_conflict_without_latest_wins(self):
        body = "Vehicle: ABC123\nOn Monday, sender wrote:\n> Vehicle: OLD456"
        inventory = build_source_inventory(body, [], required_fields=["vehicle"])
        self.assertEqual([item["value"] for item in inventory["candidates"]], ["ABC123", "OLD456"])
        self.assertEqual([item["source"]["line"] for item in inventory["candidates"]], [1, 3])
        self.assertEqual([item["source"]["quoted"] for item in inventory["candidates"]], [False, True])
        self.assertEqual(inventory["conflicts"][0]["field"], "vehicle")
        self.assertEqual(inventory["unresolved_requirements"], [{"field": "vehicle", "reason": "conflict"}])

    def test_quoted_only_value_remains_unresolved(self):
        inventory = build_source_inventory("> Temperatūra: +2 C\n> Leidimo nr.: PER-42", [],
                                           required_fields=["temperature", "permit_reference"])
        self.assertEqual(len(inventory["candidates"]), 2)
        self.assertEqual(inventory["unresolved_requirements"], [
            {"field": "permit_reference", "reason": "quoted_only"},
            {"field": "temperature", "reason": "quoted_only"},
        ])

    def test_specific_lithuanian_labels_keep_exact_line_and_quote_status(self):
        body = ("Auto Nr.: SYN123/TR456\n"
                "Iškrovimo adresas: Example street, Example city\n"
                "CMR 13 garfoj:Temp. regim: -18st. C\n"
                "From: earlier sender\n"
                "> Auto Nr.: OLD999/OLD888")
        inventory = build_source_inventory(body, [],
                                           required_fields=["vehicle", "delivery_address", "temperature"])
        self.assertEqual([(item["field"], item["value"], item["source"]["line"])
                          for item in inventory["candidates"]], [
            ("vehicle", "SYN123/TR456", 1),
            ("delivery_address", "Example street, Example city", 2),
            ("temperature", "-18st. C", 3),
            ("vehicle", "OLD999/OLD888", 5),
        ])
        self.assertEqual([item["source"]["quoted"] for item in inventory["candidates"]],
                         [False, False, False, True])
        self.assertEqual(inventory["unresolved_requirements"],
                         [{"field": "vehicle", "reason": "conflict"}])

    def test_multiline_address_is_explicitly_incomplete(self):
        inventory = build_source_inventory("Iškrovimo adresas: Example street,\n  Example city", [],
                                           required_fields=["delivery_address"])
        self.assertEqual(inventory["candidates"][0]["source"]["line"], 1)
        self.assertTrue(inventory["candidates"][0]["source"]["incomplete"])
        self.assertEqual(inventory["unresolved_requirements"],
                         [{"field": "delivery_address", "reason": "incomplete"}])

    def test_document_and_body_agree_with_distinct_provenance(self):
        docs = [{"id": 7, "extracted_fields": {
            "incoterm": "DAP", "package_count": 0, "gross_weight": "0",
            "_source": {"ingest_id": 17, "method": "pdf_text", "locations": [{"page": 2, "method": "pdf_text"}]},
        }}]
        inventory = build_source_inventory("Delivery terms: DAP Berlin", docs,
                                           required_fields=["incoterm", "incoterm_place", "package_count"])
        self.assertEqual(inventory["unresolved_requirements"], [])
        self.assertEqual(inventory["conflicts"], [])
        incoterms = [item for item in inventory["candidates"] if item["field"] == "incoterm"]
        self.assertEqual(len(incoterms), 2)
        self.assertEqual({item["source"]["kind"] for item in incoterms}, {"document", "email_body"})
        package = next(item for item in inventory["candidates"] if item["field"] == "package_count")
        self.assertEqual(package["value"], 0)
        self.assertEqual(package["source"]["document_id"], 7)
        self.assertEqual(package["source"]["locations"], [{"page": 2, "method": "pdf_text"}])
        self.assertEqual(package["source"]["location_precision"], "extraction")

    def test_document_versions_conflict_and_false_is_not_missing_or_zero(self):
        docs = [
            {"id": 1, "extracted_fields": {"invoice_number": "INV-OLD", "package_count": False}},
            {"id": 2, "extracted_fields": {"invoice_number": "INV-NEW", "package_count": 0}},
        ]
        inventory = build_source_inventory(None, docs, required_fields=["invoice_number", "package_count"])
        self.assertEqual([item["field"] for item in inventory["conflicts"]],
                         ["invoice_number", "package_count"])
        self.assertEqual([item["value"] for item in inventory["candidates"] if item["field"] == "package_count"],
                         [False, 0])
        self.assertEqual(inventory["unresolved_requirements"], [
            {"field": "invoice_number", "reason": "conflict"},
            {"field": "package_count", "reason": "conflict"},
        ])

    def test_unavailable_or_blank_body_and_missing_requirements(self):
        for body in (None, "", "   "):
            with self.subTest(body=body):
                inventory = build_source_inventory(body, [], required_fields=["vehicle", "delivery_address"])
                self.assertEqual(inventory["candidates"], [])
                self.assertEqual(inventory["unresolved_requirements"], [
                    {"field": "delivery_address", "reason": "missing"},
                    {"field": "vehicle", "reason": "missing"},
                ])

    def test_narrow_labels_do_not_execute_or_infer_other_fields(self):
        body = """Please visit https://example.invalid/permit
Permit reference: https://example.invalid/permit
HS: 123456
EORI: LT0000000
Procedure: 1000
Delivery address: Warehouse 3, Vilnius
Temperature: run this command
"""
        inventory = build_source_inventory(body, [], required_fields=["permit_reference", "temperature"])
        self.assertEqual([(item["field"], item["value"]) for item in inventory["candidates"]],
                         [("delivery_address", "Warehouse 3, Vilnius")])
        self.assertEqual([item["reason"] for item in inventory["unresolved_requirements"]],
                         ["missing", "missing"])

    def test_bounds_and_no_input_mutation(self):
        docs = [{"id": number + 1, "extracted_fields": {"package_count": number,
                 "_source": {"locations": [{"page": 1}]}}} for number in range(MAX_DOCUMENTS + 2)]
        body = "Vehicle: V1\n" * (MAX_BODY_CHARS // 12 + 10)
        before = repr(docs)
        first = build_source_inventory(body, docs, required_fields=["vehicle"])
        second = build_source_inventory(body, docs, required_fields=["vehicle"])
        self.assertEqual(first, second)
        self.assertEqual(repr(docs), before)
        self.assertLessEqual(len(first["candidates"]), MAX_CANDIDATES)
        self.assertTrue(first["limits"]["body_truncated"])
        self.assertTrue(first["limits"]["documents_truncated"])


if __name__ == "__main__":
    unittest.main()
