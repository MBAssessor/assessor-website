"""Display-only OCR evidence is bounded and never projected to business fields."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy import select

import test_document_pipeline as fixtures
from test_document_layouts import combine_pdf, scanned_pdf
from app.domain.drafts import document_text_worker as worker, pdf_text_worker
from app.domain.drafts import text_extract
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest


SOURCE = hashlib.sha256(b"synthetic source").hexdigest()


def review(text="Invoice No: SYN-2026-001\nTotal amount: 12345.67 EUR", sha=SOURCE):
    return worker._review_bundle([(text, "tesseract_local", 86, 0, True)], sha)


def recognized(text="Synthetic OCR", *, minimum=0, mean=86):
    api = MagicMock()
    api.AllWordConfidences.return_value = [minimum, 99]
    api.MeanTextConf.return_value = mean
    api.GetUTF8Text.return_value = text
    context = MagicMock()
    context.__enter__.return_value = api
    library = SimpleNamespace(PyTessBaseAPI=MagicMock(return_value=context), PSM=SimpleNamespace(AUTO=3))
    with patch.dict("sys.modules", {"tesserocr": library}), \
            patch.dict(os.environ, {"DOCUMENT_TESSDATA": "/synthetic-model", "DOCUMENT_OCR_LANG": "eng"}), \
            patch.object(worker.Path, "is_file", return_value=True):
        return worker._ocr_image(object())


class OcrReviewTests(unittest.TestCase):
    def test_one_low_word_preserves_review_but_not_trusted_fields(self):
        result = recognized()
        self.assertEqual(result["text"], "")
        self.assertEqual(result["method"], "unavailable")
        self.assertEqual(result["review"]["text"], "Synthetic OCR")
        self.assertTrue(result["review"]["complete"])
        self.assertTrue(result["review"]["pages"][0]["uncertain"])

    def test_high_confidence_trusted_semantics_are_preserved(self):
        result = recognized(minimum=70, mean=85)
        self.assertEqual(result["text"], "Synthetic OCR")
        self.assertEqual(result["method"], "tesseract_local")
        self.assertFalse(result["review"]["pages"][0]["uncertain"])

    def test_low_mean_remains_review_only(self):
        result = recognized(minimum=90, mean=84)
        self.assertEqual(result["text"], "")
        self.assertEqual(result["review"]["text"], "Synthetic OCR")

    def test_over_limit_text_is_not_returned_even_for_review(self):
        result = recognized("x" * (worker.MAX_TEXT + 1))
        self.assertEqual(result["text"], "")
        self.assertNotIn("review", result)

    def test_uncertain_and_missing_pages_do_not_discard_other_review_pages(self):
        data = combine_pdf(*([scanned_pdf()] * 3))
        responses = [recognized("Page1", minimum=90, mean=95), recognized("Page2 😀"), recognized("  ")]
        with patch.dict("sys.modules", {"pdf_text_worker": pdf_text_worker}), \
                patch.object(worker, "_ocr_image", side_effect=responses):
            result = worker.pdf_document(data)
        self.assertEqual(result["text"], "")
        self.assertEqual(result["review"]["text"], "Page1\nPage2 😀\n  ")
        self.assertEqual([p["page"] for p in result["review"]["pages"]], [1, 2, 3])
        self.assertEqual([p["text_available"] for p in result["review"]["pages"]], [True, True, False])
        self.assertFalse(result["review"]["complete"])
        text_extract.validate_ocr_review(result["review"], source_sha256=hashlib.sha256(data).hexdigest(), trusted_text="")

    def test_native_pdf_grayscale_reaches_ocr_without_changing_original(self):
        data = scanned_pdf()
        original_digest = hashlib.sha256(data).hexdigest()
        image_modes = []
        response = recognized("Synthetic grayscale OCR")

        def inspect_image(image):
            image_modes.append(image.mode)
            return response

        import pypdfium2 as pdfium
        render = pdfium.PdfPage.render
        render_options = []

        def recorded(page, *args, **kwargs):
            render_options.append(dict(kwargs))
            return render(page, *args, **kwargs)

        with patch.dict("sys.modules", {"pdf_text_worker": pdf_text_worker}), \
                patch.object(pdfium.PdfPage, "render", recorded), \
                patch.object(worker, "_ocr_image", side_effect=inspect_image):
            result = worker.pdf_document(data)
        self.assertEqual(image_modes, ["L"])
        self.assertTrue(render_options[0]["grayscale"])
        self.assertEqual(render_options[0]["scale"], 200 / 72)
        self.assertFalse(render_options[0]["may_draw_forms"])
        self.assertEqual(hashlib.sha256(data).hexdigest(), original_digest)
        self.assertEqual(result["review"]["source_sha256"], original_digest)
        self.assertEqual(result["review"]["text"], "Synthetic grayscale OCR")

    def test_strict_contract_rejects_forged_or_unbounded_sidecars(self):
        original = review("😀Exact review")
        text_extract.validate_ocr_review(original, source_sha256=SOURCE, trusted_text="")
        mutations = [lambda r: r.update(source_sha256="f" * 64), lambda r: r.update(version=True),
            lambda r: r.update(path="/private/original.pdf"), lambda r: r.update(complete=False),
            lambda r: r.update(text="x" * 100001), lambda r: r.update(pages=r["pages"] * 21),
            lambda r: r["pages"][0].update(mean_confidence=True),
            lambda r: r["pages"][0].update(method=[]), lambda r: r["pages"][0].update(start=1),
            lambda r: r["pages"][0].update(end=999), lambda r: r["pages"][0].update(uncertain=False)]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                changed = deepcopy(original)
                mutation(changed)
                with self.assertRaises(ValueError):
                    text_extract.validate_ocr_review(changed, source_sha256=SOURCE, trusted_text="")
        with self.assertRaises(ValueError):
            text_extract.validate_ocr_review(original, source_sha256=SOURCE, trusted_text=original["text"])

    def test_worker_parent_rejects_forged_review_digest(self):
        payload = {"text": "", "warnings": [], "method": "unavailable", "locations": [], "review": review()}
        completed = SimpleNamespace(returncode=0, stdout=json.dumps(payload).encode())
        with patch.object(text_extract.subprocess, "run", return_value=completed):
            result = text_extract.extract_clean_document(b"other original", "case.pdf", "application/pdf")
        self.assertEqual(result["text"], "")
        self.assertNotIn("review", result)

    def test_clean_pipeline_only_publishes_sidecar_to_display_source(self):
        fixture = fixtures.PipelineTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        data = fixtures.docx_bytes()
        draft_id, doc_id = fixture.upload_draft(data, name="invoice.docx")
        sidecar = review(sha=hashlib.sha256(data).hexdigest())
        artifact = {"text": "", "warnings": ["ocr_uncertain: Synthetic review only"],
                    "locations": [], "method": "unavailable", "review": sidecar}
        with patch.object(fixtures.service, "_classify_document", wraps=fixtures.service._classify_document) as classify:
            fixture.worker(extractor=lambda *_: artifact)
        self.assertEqual(classify.call_args.kwargs["extracted_text"], "")
        with fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            doc = db.get(DraftDocument, doc_id)
            draft = db.get(OrderDraft, draft_id)
            self.assertEqual((job.scan_status, job.work_status), ("CLEAN", "COMPLETE"))
            self.assertEqual(doc.extracted_fields["_source"]["review"], sidecar)
            business_fields = {k: v for k, v in doc.extracted_fields.items() if not k.startswith("_")}
            self.assertNotIn("SYN-2026-001", json.dumps(business_fields))
            self.assertNotIn("12345.67", json.dumps(business_fields))
            self.assertNotIn("SYN-2026-001", json.dumps(draft.extracted_data))
            self.assertNotIn("12345.67", json.dumps(draft.extracted_data))


if __name__ == "__main__":
    unittest.main()
