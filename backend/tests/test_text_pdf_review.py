import hashlib
import io
import unittest

from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from app.domain.drafts.text_extract import extract_clean_document, validate_ocr_review


def text_pdf(encrypted=False):
    writer = PdfWriter()
    for title in ['Commercial Invoice INV-SYN-001', 'Packing List PACK-SYN-001']:
        page = writer.add_blank_page(width=600, height=800)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                NameObject('/Subtype'): NameObject('/Type1'),
                                NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(('BT /F1 16 Tf 50 740 Td (' + title + ') Tj ET').encode())
        page[NameObject('/Contents')] = writer._add_object(stream)
    if encrypted:
        writer.encrypt('synthetic-only')
    output = io.BytesIO(); writer.write(output)
    return output.getvalue()


class TextPDFReviewTests(unittest.TestCase):
    def test_every_native_text_page_has_a_bound_review_without_OCR(self):
        data = text_pdf(); before = hashlib.sha256(data).hexdigest()
        result = extract_clean_document(data, 'invoice.pdf', 'application/pdf')
        self.assertEqual(result['method'], 'pdf_text')
        review = validate_ocr_review(result['review'], source_sha256=before, trusted_text=result['text'])
        self.assertEqual([p['page'] for p in review['pages']], [1, 2])
        self.assertTrue(review['complete'] and review['requires_review'])
        self.assertTrue(all(p['method'] == 'pdf_text' and not p['uncertain'] for p in review['pages']))
        self.assertIn('INV-SYN-001', review['text'])
        self.assertIn('PACK-SYN-001', review['text'])
        self.assertEqual(hashlib.sha256(data).hexdigest(), before)

    def test_encrypted_or_invalid_PDF_never_acquires_a_successful_review(self):
        for data in [text_pdf(encrypted=True), b'%PDF-invalid-synthetic']:
            result = extract_clean_document(data, 'invoice.pdf', 'application/pdf')
            self.assertFalse(result['text'])
            self.assertNotIn('review', result)
