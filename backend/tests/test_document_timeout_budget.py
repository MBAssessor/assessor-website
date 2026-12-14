"""Worker timeout/claim-budget contract; no real customer data or network."""
import ast
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.domain.drafts import text_extract as subject
from app.domain.drafts import document_text_worker as ocr_worker
from app.services.document_scanner import ClamdScanner
from app.services.document_clamscan import DocumentClamscanScanner


class DocumentTimeoutBudgetTests(unittest.TestCase):
    def test_only_pdf_gets_the_bounded_sixty_second_budget(self):
        payload = {"text": "synthetic", "warnings": [], "locations": [], "method": "pdf_text"}
        completed = SimpleNamespace(returncode=0, stdout=json.dumps(payload).encode())
        for filename in ("case.pdf", "case.PDF", "case.png", "case.jpeg", "case.docx", "case.xls", "case.txt"):
            with self.subTest(filename=filename), patch.object(subject.subprocess, "run", return_value=completed) as run:
                self.assertEqual(subject.extract_clean_document(b"synthetic", filename, "application/pdf")["text"], "synthetic")
                self.assertEqual(run.call_args.kwargs["timeout"], 60 if filename.lower().endswith(".pdf") else 30)

    def test_pdf_timeout_discards_any_partial_output(self):
        timeout = subprocess.TimeoutExpired("synthetic-worker", 60, output=b'{"text":"partial')
        with patch.object(subject.subprocess, "run", side_effect=timeout):
            result = subject.extract_clean_document(b"synthetic", "case.pdf", "application/pdf")
        self.assertEqual(result["text"], "")
        self.assertEqual(result["method"], "unavailable")
        self.assertEqual(result["locations"], [])
        self.assertIn("document_worker_failed", result["warnings"][0])

    def test_timeout_fits_current_real_claim_lease_with_margin(self):
        # Read the actual claim's lease expression rather than assuming that a
        # separately documented runtime lease has already been implemented.
        pipeline = Path(subject.__file__).parents[2] / "services" / "document_pipeline.py"
        tree = ast.parse(pipeline.read_text(encoding="utf-8"))
        claim = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_claim")
        leases = [node.value.right for node in ast.walk(claim)
                  if isinstance(node, ast.keyword) and node.arg == "lease_until"
                  and isinstance(node.value, ast.BinOp)]
        self.assertEqual(len(leases), 1)
        lease = leases[0]
        self.assertIsInstance(lease, ast.Call)
        self.assertEqual(lease.func.id, "timedelta")
        seconds = next(item.value.value for item in lease.keywords if item.arg == "seconds")
        scanner_maximum = max(ClamdScanner(timeout=1_000_000).timeout,
                              DocumentClamscanScanner(executable=str(Path.cwd() / "synthetic-clamscan"),
                                database_dir=str(Path.cwd() / "synthetic-clamdb"), timeout=1_000_000).timeout)
        self.assertEqual(scanner_maximum, 45)
        self.assertGreaterEqual(seconds - scanner_maximum - subject.DOCUMENT_PDF_TIMEOUT_SECONDS, 15)
        self.assertEqual(subject.PDF_TIMEOUT_SECONDS, 5)  # separate text-only PDF path

    def test_empty_ocr_text_is_unavailable_even_with_high_confidence(self):
        for value in ("", " \n\t"):
            with self.subTest(text=value):
                api = MagicMock()
                api.AllWordConfidences.return_value = [99]
                api.MeanTextConf.return_value = 99
                api.GetUTF8Text.return_value = value
                context = MagicMock()
                context.__enter__.return_value = api
                library = SimpleNamespace(PyTessBaseAPI=MagicMock(return_value=context), PSM=SimpleNamespace(AUTO=3))
                with patch.dict("sys.modules", {"tesserocr": library}), \
                        patch.dict(os.environ, {"DOCUMENT_TESSDATA": "/synthetic-model", "DOCUMENT_OCR_LANG": "eng"}), \
                        patch.object(ocr_worker.Path, "is_file", return_value=True):
                    result = ocr_worker._ocr_image(object())
                self.assertEqual(result["text"], "")
                self.assertEqual(result["method"], "unavailable")
                self.assertIn("ocr_uncertain", result["warnings"][0])

    def test_low_confidence_remains_untrusted_but_retained_for_review(self):
        api = MagicMock()
        api.AllWordConfidences.return_value = [69, 99]
        api.MeanTextConf.return_value = 86
        api.GetUTF8Text.return_value = "Synthetic OCR review"
        context = MagicMock()
        context.__enter__.return_value = api
        library = SimpleNamespace(PyTessBaseAPI=MagicMock(return_value=context), PSM=SimpleNamespace(AUTO=3))
        with patch.dict("sys.modules", {"tesserocr": library}), \
                patch.dict(os.environ, {"DOCUMENT_TESSDATA": "/synthetic-model", "DOCUMENT_OCR_LANG": "eng"}), \
                patch.object(ocr_worker.Path, "is_file", return_value=True):
            result = ocr_worker._ocr_image(object())
        self.assertEqual(result["method"], "unavailable")
        self.assertEqual(result["text"], "")
        self.assertEqual(result["review"]["text"], "Synthetic OCR review")
        self.assertTrue(result["review"]["pages"][0]["uncertain"])


if __name__ == "__main__":
    unittest.main()
