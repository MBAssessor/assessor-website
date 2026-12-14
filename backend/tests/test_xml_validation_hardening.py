from __future__ import annotations

import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.xml_validation_hardening import normalize_validation_results


class TestXmlValidationHardening(unittest.TestCase):
    def test_schema_wins_over_missing_for_xsd_message(self) -> None:
        raw = {
            "ok": False,
            "errors": [
                {
                    "message": "cvc-complex-type.2.4.a: Invalid content was found starting with element 'GoodsItem'.",
                    "severity": "error",
                }
            ],
        }
        out = normalize_validation_results(raw)
        self.assertEqual(out["items"][0]["category"], "schema")
        self.assertEqual(out["items"][0]["code"], "CVC-COMPLEX-TYPE.2.4.A")

    def test_missing_classification_and_path_extraction(self) -> None:
        raw = {
            "ok": False,
            "errors": [
                {
                    "message": "Field is required and cannot be empty at /IE513/Declaration/GoodsShipment/Consignment",
                    "severity": "error",
                }
            ],
        }
        out = normalize_validation_results(raw)
        self.assertEqual(out["items"][0]["category"], "missing")
        self.assertEqual(out["items"][0]["path"], "/IE513/Declaration/GoodsShipment/Consignment")

    def test_business_default_and_br_code_extraction(self) -> None:
        raw = {
            "ok": False,
            "errors": [
                {
                    "message": "BR_471: Declarant country is incompatible with exporter country",
                    "severity": "error",
                }
            ],
        }
        out = normalize_validation_results(raw)
        self.assertEqual(out["items"][0]["category"], "business")
        self.assertEqual(out["items"][0]["code"], "BR_471")

    def test_warning_fallback_from_message_text(self) -> None:
        raw = {
            "ok": True,
            "errors": [
                {
                    "message": "Warning: optional transport field looks suspicious",
                }
            ],
        }
        out = normalize_validation_results(raw)
        self.assertEqual(out["items"][0]["severity"], "warning")
        self.assertEqual(out["summary"]["warnings"], 1)

    def test_phase11_structure_is_stable(self) -> None:
        raw = {"ok": True, "errors": []}
        out = normalize_validation_results(raw)
        self.assertIn("ok", out)
        self.assertIn("summary", out)
        self.assertIn("items", out)
        self.assertIn("raw", out)
        self.assertIsInstance(out["summary"], dict)
        self.assertIsInstance(out["items"], list)
        self.assertIsInstance(out["raw"], dict)


if __name__ == "__main__":
    unittest.main()
