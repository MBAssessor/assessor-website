"""Offline scoring tests, independent of documents, scanner, DB and network."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("quality_report", Path(__file__).resolve().parents[2] / "tools/ops/document_quality_report.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
EXPECTED = dict(zip(module.FIELDS, ("SYN-1", "2026-10-19", "EUR", "123.45")))


def case(identifier="synthetic", **changes):
    result = {"id": identifier, "scan_status": "CLEAN", "reference_status": "human_verified",
              "reference_document_type": "invoice", "expected_fields": EXPECTED.copy(), "actual_fields": EXPECTED.copy()}
    result.update(changes)
    return result


class QualityReportTests(unittest.TestCase):
    def test_exact_values_are_counted_without_exposing_them(self):
        report = module.evaluate([case()])
        self.assertEqual(report["invoice_field_exact_rate"], 1)
        self.assertEqual(report["summary"]["correct_invoices"], 1)
        self.assertNotIn("123.45", str(report))
        self.assertFalse(report["supplier_quality_validated"])

    def test_high_ocr_confidence_cannot_hide_wrong_or_missing_fields(self):
        actual = dict(EXPECTED, total_amount="128.45", invoice_number=None)
        report = module.evaluate([case(actual_fields=actual, mean_confidence=99)])
        self.assertEqual(report["invoice_field_exact_rate"], .5)
        self.assertEqual(report["summary"]["missing_fields"], 1)
        self.assertEqual(report["summary"]["wrong_nonempty_fields"], 1)

    def test_unverified_or_unsafe_samples_do_not_enter_accuracy(self):
        report = module.evaluate([case("unknown", reference_status="pending"), case("unsafe", scan_status="INFECTED")])
        self.assertIsNone(report["invoice_field_exact_rate"])
        self.assertEqual(report["summary"]["pending_reference"], 1)
        self.assertEqual(report["summary"]["scan_blocked"], 1)

    def test_other_documents_measure_false_fills_not_invoice_accuracy(self):
        empty = dict.fromkeys(module.FIELDS)
        report = module.evaluate([case(reference_document_type="other", expected_fields=empty, actual_fields=dict(empty, date="2026-10-19"))])
        self.assertIsNone(report["invoice_field_exact_rate"])
        self.assertEqual(report["summary"]["other_documents_with_invoice_values"], 1)

    def test_invalid_references_and_duplicate_cases_are_rejected(self):
        for cases in [[case(), case()], [case(expected_fields={})], [case(actual_fields=dict(EXPECTED, currency=""))],
                      [case(reference_document_type="other")]]:
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                module.evaluate(cases)
