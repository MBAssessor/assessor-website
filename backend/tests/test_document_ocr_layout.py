"""Native-free bounded geometry capture; legacy OCR text/review stay identical."""
from copy import deepcopy
from contextlib import nullcontext
import hashlib
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.domain.drafts import document_text_worker as worker


class WordIterator:
    def __init__(self, words):
        self.words = words
        self.index = 0

    def GetUTF8Text(self, level):
        return self.words[self.index][0]

    def BoundingBox(self, level):
        return self.words[self.index][1]

    def Confidence(self, level):
        return self.words[self.index][2]

    def Next(self, level):
        self.index += 1
        return self.index < len(self.words)


def native_words(values):
    return [(value, (1 + index * 10, 2, 9 + index * 10, 12), 95.25)
            for index, value in enumerate(values)]


def recognized(text, words, *, minimum=95, mean=95):
    image = SimpleNamespace(width=300, height=200)
    api = SimpleNamespace(SetImage=MagicMock(), Recognize=MagicMock(),
        AllWordConfidences=lambda: [minimum], MeanTextConf=lambda: mean,
        GetUTF8Text=lambda: text, GetIterator=lambda: WordIterator(words))
    library = SimpleNamespace(PyTessBaseAPI=lambda **_: nullcontext(api),
                              PSM=SimpleNamespace(AUTO=3), RIL=SimpleNamespace(WORD=3))
    with patch.dict('sys.modules', {'tesserocr': library}), \
            patch.dict(os.environ, {'DOCUMENT_TESSDATA': '/synthetic', 'DOCUMENT_OCR_LANG': 'eng'}), \
            patch.object(worker.Path, 'is_file', return_value=True), \
            patch.object(worker, '_oriented_ocr_image', return_value=(image,
                {'rotation_degrees': 0, 'orientation_method': 'unavailable'})):
        result = worker._ocr_image(image)
    return result, api


class OcrLayoutTests(unittest.TestCase):
    def test_exact_unicode_spans_geometry_and_same_single_recognition(self):
        text = 'INV 😀\n10 kg\n'
        result, api = recognized(text, native_words(['INV', '😀', '10', 'kg']))
        layout = result['layout_v1']
        self.assertEqual(layout['text_sha256'], hashlib.sha256(text.encode('utf-8')).hexdigest())
        self.assertEqual([(word['start'], word['end']) for word in layout['words']], [(0, 3), (4, 5), (6, 8), (9, 11)])
        self.assertTrue(all(text[word['start']:word['end']] == word['text'] for word in layout['words']))
        self.assertEqual(layout['page_sizes'], [{'page': 1, 'width': 300, 'height': 200, 'rotation_degrees': 0}])
        self.assertEqual(layout['coordinate_space'], 'ocr_oriented_pixels')
        self.assertEqual(layout['words'][0]['width'], 8)
        self.assertEqual(api.Recognize.call_count, 1)

    def test_repeated_words_are_aligned_sequentially_but_missing_or_changed_tokens_drop_layout(self):
        valid, _ = recognized('1 1\n', native_words(['1', '1']))
        self.assertEqual([word['start'] for word in valid['layout_v1']['words']], [0, 2])
        for text, words in [('1 1\n', ['1']), ('INV 123\n', ['INV', '124']), ('INV 123\n', ['123']),
                            ('1.00\n', ['1']), ('A B\n', ['A B'])]:
            with self.subTest(text=text, words=words):
                result, _ = recognized(text, native_words(words))
                self.assertNotIn('layout_v1', result)
                self.assertEqual(result['text'], text)
                self.assertTrue(any(code.startswith('ocr_layout_unavailable:') for code in result['warnings']))

    def test_geometry_confidence_and_word_bounds_fail_without_discarding_text(self):
        for box, confidence in [((True, 1, 10, 10), 95), ((1, 1, 301, 10), 95),
                                ((1, 1, 1, 10), 95), ((-1, 1, 10, 10), 95),
                                ((1, 1, 10, 10), float('nan')), ((1, 1, 10, 10), True)]:
            with self.subTest(box=box, confidence=confidence):
                result, _ = recognized('INV', [('INV', box, confidence)])
                self.assertNotIn('layout_v1', result)
                self.assertEqual(result['text'], 'INV')
        with patch.object(worker, 'MAX_LAYOUT_WORDS_PER_PAGE', 1):
            too_many, _ = recognized('A B', native_words(['A', 'B']))
            exact, _ = recognized('A', native_words(['A']))
        self.assertNotIn('layout_v1', too_many)
        self.assertEqual(len(exact['layout_v1']['words']), 1)

    def test_optional_layout_never_changes_legacy_trust_review_bytes_or_digest(self):
        for minimum, mean in [(95, 95), (0, 86)]:
            with self.subTest(minimum=minimum):
                text = 'Synthetic OCR 😀\n'
                result, _ = recognized(text, native_words(['Synthetic', 'OCR', '😀']), minimum=minimum, mean=mean)
                expected = worker._review_bundle([(text, 'tesseract_local', mean, minimum, minimum < 70 or mean < 85)], '')
                encoded = lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')
                self.assertEqual(encoded(result['review']), encoded(expected))
                self.assertEqual(hashlib.sha256(encoded(result['review'])).hexdigest(), hashlib.sha256(encoded(expected)).hexdigest())
                self.assertEqual(result['text'], text if minimum >= 70 and mean >= 85 else '')
                self.assertEqual(result['method'], 'tesseract_local' if minimum >= 70 and mean >= 85 else 'unavailable')

    def test_layout_byte_budget_drops_only_sidecar(self):
        with patch.object(worker, 'MAX_LAYOUT_BYTES', 1):
            result, _ = recognized('INV\n', native_words(['INV']))
        self.assertNotIn('layout_v1', result)
        self.assertEqual(result['text'], 'INV\n')
        self.assertEqual(result['review']['text'], 'INV\n')
        self.assertTrue(any(code.startswith('ocr_layout_byte_limit:') for code in result['warnings']))

    def test_native_table_ruling_whitespace_entries_are_not_words_or_text_offsets(self):
        entries = [(' ', (1, 1, 2, 199), 95), *native_words(['A']),
                   ('\n', (1, 1, 2, 199), 95), *native_words(['B']),
                   (' ', (1, 1, 2, 199), 95)]
        result, _ = recognized('A B\n', entries)
        self.assertEqual([word['text'] for word in result['layout_v1']['words']], ['A', 'B'])
        self.assertEqual([word['start'] for word in result['layout_v1']['words']], [0, 2])
        missing, _ = recognized('A B\n', [(' ', (1, 1, 2, 199), 95), *native_words(['A'])])
        self.assertNotIn('layout_v1', missing)
        with patch.object(worker, 'MAX_LAYOUT_WORDS_PER_PAGE', 1):
            bounded, _ = recognized('A', [(' ', (1, 1, 2, 199), 95)] * 5 + native_words(['A']))
        self.assertNotIn('layout_v1', bounded)

    def pdf(self, pages, responses):
        class Image:
            width, height = 300, 200
            def close(self): pass
        class Bitmap:
            def to_pil(self): return Image()
            def close(self): pass
        class Page:
            def get_size(self): return 30, 40
            def render(self, **kwargs): return Bitmap()
            def close(self): pass
        class Pdf:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def __len__(self): return len(pages)
            def __getitem__(self, number): return Page()
        pdf_text = SimpleNamespace(MAX_PAGES=20, extract=lambda *_args, **_kwargs:
            {'pages': list(pages), 'text': '\n'.join(pages), 'warnings': []})
        pdfium = SimpleNamespace(PdfDocument=lambda data: Pdf())
        with patch.dict('sys.modules', {'pdf_text_worker': pdf_text, 'pypdfium2': pdfium}), \
                patch.object(worker, '_ocr_image', side_effect=responses) as ocr:
            result = worker.pdf_document(b'synthetic verified original PDF')
        return result, ocr

    def test_pdf_absolute_offsets_use_combined_review_even_when_ocr_text_is_untrusted(self):
        second, _ = recognized('PACK 😀\n10 kg\n', native_words(['PACK', '😀', '10', 'kg']), minimum=0, mean=86)
        third, _ = recognized('INV 7\n', native_words(['INV', '7']))
        result, ocr = self.pdf(['Native 😀', '', ''], [second, third])
        expected = worker._review_bundle([('Native 😀', 'pdf_text', None, None, False),
            ('PACK 😀\n10 kg\n', 'tesseract_local', 86, 0, True),
            ('INV 7\n', 'tesseract_local', 95, 95, False)], hashlib.sha256(b'synthetic verified original PDF').hexdigest())
        self.assertEqual(result['review'], expected)
        self.assertEqual(result['text'], '')
        self.assertEqual(ocr.call_count, 2)
        layout = result['layout_v1']
        self.assertEqual([size['page'] for size in layout['page_sizes']], [2, 3])
        self.assertEqual(layout['source_sha256'], expected['source_sha256'])
        self.assertEqual(layout['text_sha256'], hashlib.sha256(expected['text'].encode('utf-8')).hexdigest())
        for word in layout['words']:
            page = expected['pages'][word['page'] - 1]
            self.assertLessEqual(page['start'], word['start'])
            self.assertLessEqual(word['end'], page['end'])
            self.assertEqual(expected['text'][word['start']:word['end']], word['text'])

    def test_pdf_one_failed_layout_keeps_other_page_and_old_review_without_fabricated_geometry(self):
        first, _ = recognized('ONE\n', native_words(['ONE']))
        second, _ = recognized('TWO\n', native_words(['MISMATCH']))
        result, _ = self.pdf(['', ''], [first, second])
        self.assertEqual(result['review']['text'], 'ONE\n\nTWO\n')
        self.assertEqual(result['text'], 'ONE\n\nTWO\n')
        self.assertEqual([size['page'] for size in result['layout_v1']['page_sizes']], [1])
        self.assertTrue(any(code.startswith('ocr_layout_unavailable:') for code in result['warnings']))
        self.assertEqual([word['page'] for word in result['layout_v1']['words']], [1])

    def test_tampered_page_text_hash_drops_aggregate_layout_but_not_review(self):
        page, _ = recognized('ONE', native_words(['ONE']))
        page['layout_v1']['text_sha256'] = '0' * 64
        result, _ = self.pdf([''], [page])
        self.assertNotIn('layout_v1', result)
        self.assertEqual(result['review']['text'], 'ONE')
        self.assertEqual(result['text'], 'ONE')


if __name__ == '__main__':
    unittest.main()
