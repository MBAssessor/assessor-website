"""Synthetic D2 lossless copies; no real originals, database or transport."""
import base64
import hashlib
import io
import subprocess
import unittest
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

from app.domain.declarations import attachment_derivative as api
from app.domain.declarations import attachment_derivative_worker as worker


def pdf(count=3, *, encrypted=False, unsafe=None):
    writer = PdfWriter()
    for n in range(count):
        page = writer.add_blank_page(width=180, height=140)
        stream = DecodedStreamObject()
        stream.set_data(f"{n+1} 0 0 rg 10 10 {30+n*10} 25 re f\n".encode() + b" " * 3000)
        page[NameObject("/Contents")] = writer._add_object(stream)
    if unsafe:
        # An orphan object must not escape the all-xref structural scan.
        writer._add_object(DictionaryObject({NameObject(unsafe): NameObject("/Sig")}))
    if encrypted:
        writer.encrypt("private-test")
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def prepare(data, pages):
    return worker.prepare(data, hashlib.sha256(data).hexdigest(), pages)


class AttachmentDerivativeTests(unittest.TestCase):
    def test_initial_internal_fit_view_allowed_but_actions_and_named_targets_block(self):
        from pypdf.generic import ArrayObject, TextStringObject
        for fit in ('/Fit', '/FitB'):
            writer = PdfWriter()
            page = writer.add_blank_page(width=180, height=140)
            writer._root_object[NameObject('/OpenAction')] = ArrayObject([page.indirect_reference, NameObject(fit)])
            stream = io.BytesIO(); writer.write(stream)
            result = prepare(stream.getvalue(), [1])
            self.assertTrue(result['manifest']['quality']['all_selected_pages_match'])
        for action in (DictionaryObject({NameObject('/S'): NameObject('/JavaScript'), NameObject('/JS'): TextStringObject('app.alert(1)')}),
                       TextStringObject('named-destination'), ArrayObject([NameObject('/Foreign'), NameObject('/Fit')])):
            writer = PdfWriter(); writer.add_blank_page(width=180, height=140)
            writer._root_object[NameObject('/OpenAction')] = action
            stream = io.BytesIO(); writer.write(stream)
            with self.assertRaises(worker.UnsafePdf):
                prepare(stream.getvalue(), [1])
        writer = PdfWriter(); page = writer.add_blank_page(width=180, height=140)
        writer._root_object[NameObject('/OpenAction')] = ArrayObject([page.indirect_reference, TextStringObject('/Fit')])
        stream = io.BytesIO(); writer.write(stream)
        with self.assertRaises(worker.UnsafePdf):
            prepare(stream.getvalue(), [1])

    def test_noncontiguous_subset_page_map_and_original_immutable(self):
        data = pdf()
        before = hashlib.sha256(data).hexdigest()
        result = prepare(data, [1, 3])
        output = base64.b64decode(result["data"])
        manifest = result["manifest"]
        self.assertEqual(len(PdfReader(io.BytesIO(output)).pages), 2)
        self.assertEqual(manifest["page_map"], [{"source_page": 1, "output_page": 1}, {"source_page": 3, "output_page": 2}])
        self.assertTrue(manifest["quality"]["all_selected_pages_match"])
        self.assertEqual(len(manifest["quality"]["pages"]), 2)
        self.assertEqual(hashlib.sha256(data).hexdigest(), before)
        self.assertEqual(manifest["antivirus_status"], "pending")
        self.assertFalse(manifest["can_send"])
        self.assertFalse(manifest["signature"]["cryptographically_validated"])
        self.assertEqual(manifest["customs_format"], "unknown")

    def test_compression_has_real_size_benefit_and_pixel_match(self):
        data = pdf(1)
        result = prepare(data, [1])
        self.assertLess(result["manifest"]["output_size"], len(data))
        self.assertEqual(result["manifest"]["representation"], "optimized_copy")
        self.assertEqual(result["manifest"]["quality"]["render_dpi"], 144)

    def test_whole_fallback_keeps_original_exact_bytes(self):
        data = pdf(1)
        with patch.object(worker, "_make_subset", return_value=data + b"\n%longer"):
            result = prepare(data, [1])
        self.assertEqual(base64.b64decode(result["data"]), data)
        self.assertEqual(result["manifest"]["representation"], "unchanged_original")
        self.assertEqual(result["manifest"]["warnings"], ["no_size_benefit"])

    def test_subset_no_benefit_never_restores_unselected_pages(self):
        data = pdf(3)
        baseline = worker._make_subset(worker._reader(data), [1, 3])
        with patch.object(worker, "_make_subset", side_effect=[baseline, baseline + b"\n%longer"]):
            result = prepare(data, [1, 3])
        self.assertEqual(base64.b64decode(result["data"]), baseline)
        self.assertEqual(result["manifest"]["representation"], "subset_copy")
        self.assertEqual(len(PdfReader(io.BytesIO(baseline)).pages), 2)

    def test_signature_unsafe_active_and_encrypted_block(self):
        for key in ("/ByteRange", "/Perms", "/DocMDP", "/XFA", "/OpenAction", "/JavaScript", "/EmbeddedFiles", "/AcroForm", "/Annots"):
            with self.subTest(key=key), self.assertRaises(worker.UnsafePdf):
                prepare(pdf(1, unsafe=key), [1])
        with self.assertRaisesRegex(worker.UnsafePdf, "encrypted"):
            prepare(pdf(1, encrypted=True), [1])

    def test_parent_rejects_wrong_hash_and_bad_pages_before_spawn(self):
        data = pdf()
        with patch.object(api.subprocess, "run") as run:
            self.assertEqual(api.prepare_pdf_copy(data, "0" * 64, [1])["state"], "blocked")
            for pages in ([True], [0], [21], [], [2, 1], [1, 1], ["1"], (1,)):
                with self.subTest(pages=pages):
                    self.assertEqual(api.prepare_pdf_copy(data, hashlib.sha256(data).hexdigest(), pages)["state"], "blocked")
            run.assert_not_called()
        with self.assertRaises(worker.UnsafePdf):
            prepare(data, [4])

    def test_pixel_or_geometry_change_never_quality_pass(self):
        data = pdf(2)
        wrong = worker._make_subset(worker._reader(data), [2])
        with self.assertRaisesRegex(worker.UnsafePdf, "pixel_mismatch"):
            worker._quality(data, wrong, [1])
        with self.assertRaises(worker.UnsafePdf):
            prepare(b"%PDF-1.7\nmalformed", [1])

    def test_parent_timeout_busy_and_untrusted_output_no_partial(self):
        data = pdf(1)
        digest = hashlib.sha256(data).hexdigest()
        with patch.object(api.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 45)):
            self.assertEqual(api.prepare_pdf_copy(data, digest, [1])["reason"], "worker_timeout")
        with patch.object(api, "_SLOTS") as slots:
            slots.acquire.return_value = False
            self.assertEqual(api.prepare_pdf_copy(data, digest, [1])["reason"], "worker_busy")
        response = prepare(data, [1])
        response["manifest"]["antivirus_status"] = "CLEAN"
        completed = subprocess.CompletedProcess([], 0, __import__("json").dumps(response).encode(), b"")
        with patch.object(api.subprocess, "run", return_value=completed):
            result = api.prepare_pdf_copy(data, digest, [1])
        self.assertEqual(result["state"], "blocked")
        self.assertNotIn("data", result)

    def test_real_disposable_worker_parent_path(self):
        data = pdf(1)
        result = api.prepare_pdf_copy(data, hashlib.sha256(data).hexdigest(), [1])
        self.assertEqual(result["state"], "candidate", result)
        self.assertTrue(result["manifest"]["quality"]["all_selected_pages_match"])
        self.assertFalse(result["manifest"]["can_send"])

    def test_page_rotation_and_text_geometry_are_checked(self):
        original = pdf(1)
        changed_reader = worker._reader(original)
        changed_reader.pages[0].rotate(90)
        changed = worker._make_subset(changed_reader, [1])
        with self.assertRaisesRegex(worker.UnsafePdf, "geometry_or_text_mismatch"):
            worker._quality(original, changed, [1])

    def test_real_text_is_preserved_and_changed_text_rejected(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=180, height=140)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf 10 70 Td (Invoice 123) Tj ET\n" + b" " * 3000)
        page[NameObject("/Contents")] = writer._add_object(content)
        stream = io.BytesIO()
        writer.write(stream)
        original = stream.getvalue()
        result = prepare(original, [1])
        self.assertEqual(worker._reader(base64.b64decode(result["data"])).pages[0].extract_text(), "Invoice 123")
        changed_reader = worker._reader(original)
        changed_content = DecodedStreamObject()
        changed_content.set_data(b"BT /F1 12 Tf 10 70 Td (Invoice 124) Tj ET\n")
        changed_reader.pages[0][NameObject("/Contents")] = changed_content
        changed = worker._make_subset(changed_reader, [1])
        with self.assertRaisesRegex(worker.UnsafePdf, "geometry_or_text_mismatch"):
            worker._quality(original, changed, [1])

    def test_source_and_output_limits_and_optional_active_actions(self):
        with patch.object(api, "MAX_BYTES", 2):
            self.assertEqual(api.prepare_pdf_copy(b"123", "0" * 64, [1])["state"], "blocked")
        with self.assertRaises(worker.UnsafePdf):
            prepare(pdf(21), [1])
        for key in ("/Launch", "/AA", "/EF", "/FFilter", "/FDecodeParms"):
            with self.subTest(key=key), self.assertRaises(worker.UnsafePdf):
                prepare(pdf(1, unsafe=key), [1])

    def test_render_budget_blocks_without_partial_quality(self):
        writer = PdfWriter()
        writer.add_blank_page(width=3000, height=3000)
        stream = io.BytesIO()
        writer.write(stream)
        with self.assertRaisesRegex(worker.UnsafePdf, "render_pixel_limit"):
            prepare(stream.getvalue(), [1])


if __name__ == "__main__":
    unittest.main()
