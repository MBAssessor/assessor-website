"""Independent crop receipt validation; original review/word evidence is immutable."""
from copy import deepcopy
import unittest

from app.domain.document_register.layout_tables import validate_layout
from app.domain.drafts import document_text_worker as worker
from test_document_layout_tables import context, word


def fixture(token='20700', confidence=55):
    review, doc, layout = context([[word(token, 30, 40, 35, 10, confidence)]])
    kind = 'number' if token.isdigit() else 'unit'
    text = token if kind == 'number' else 'кг'
    layout['crop_checks'] = [{'page': 1, 'start': 0, 'end': len(token),
        'rect': [27, 37, 68, 53], 'rotation': 0, 'scale': 3, 'border': 15,
        'language': 'rus', 'kind': kind, 'crop_sha256': 'b' * 64,
        'reads': [{'psm': psm, 'text': text, 'minimum_confidence': 74,
                   'mean_confidence': 85} for psm in (7, 8)]}]
    return review, doc, layout


class CropChecksTests(unittest.TestCase):
    def validate(self, data):
        review, doc, layout = data
        return validate_layout(review, layout, source_sha256=doc['source_sha256'])

    def test_valid_check_does_not_rewrite_original_word_confidence_or_review(self):
        data = fixture()
        before = deepcopy(data)
        parsed = self.validate(data)
        self.assertEqual(data, before)
        item = parsed['words_by_page'][1][0]
        self.assertEqual(item['confidence'], 55)
        self.assertEqual(item['text'], '20700')
        self.assertEqual(item['crop_check'], data[2]['crop_checks'][0])

    def test_unit_lookalike_is_separate_read_not_rewritten_review(self):
        data = fixture('kr', 95)
        parsed = self.validate(data)
        self.assertEqual(parsed['words_by_page'][1][0]['text'], 'kr')
        self.assertEqual(data[0]['text'], 'kr')
        data[2]['crop_checks'][0]['reads'][0]['text'] = 'KG'
        self.validate(data)

    def test_empty_optional_marker_and_legacy_layout_are_valid(self):
        data = fixture()
        data[2]['crop_checks'] = []
        self.assertNotIn('crop_check', self.validate(data)['words_by_page'][1][0])
        del data[2]['crop_checks']
        self.validate(data)

    def test_tampered_geometry_scope_shape_and_bounds_rejected(self):
        mutations = [lambda c: c.update(page=2), lambda c: c.update(start=1),
            lambda c: c.update(end=4), lambda c: c.update(rect=[26, 37, 68, 53]),
            lambda c: c.update(rect=[True, 37, 68, 53]), lambda c: c.update(rotation=90),
            lambda c: c.update(scale=2), lambda c: c.update(border=14),
            lambda c: c.update(crop_sha256='x' * 64), lambda c: c.update(language='rus;echo'),
            lambda c: c.update(extra=True)]
        for mutate in mutations:
            data = fixture(); mutate(data[2]['crop_checks'][0])
            with self.subTest(check=data[2]['crop_checks'][0]):
                with self.assertRaises(ValueError): self.validate(data)

    def test_confidence_threshold_wrong_number_and_psm_rejected(self):
        for key, value in [('minimum_confidence', 69.999), ('mean_confidence', 69),
                ('minimum_confidence', float('nan')), ('mean_confidence', True),
                ('text', '20701'), ('text', '20700\n'), ('psm', 8)]:
            data = fixture(); data[2]['crop_checks'][0]['reads'][0][key] = value
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError): self.validate(data)
        data = fixture()
        for read in data[2]['crop_checks'][0]['reads']:
            read.update(minimum_confidence=70, mean_confidence=70)
        self.validate(data)

    def test_unknown_units_and_wrong_kind_rejected(self):
        for token in ('lb', 'KT'):
            data = fixture(token)
            if token == 'KT': data[2]['crop_checks'][0]['reads'][0]['text'] = 'KT'
            with self.subTest(token=token):
                with self.assertRaises(ValueError): self.validate(data)
        data = fixture(); data[2]['crop_checks'][0]['kind'] = 'unit'
        with self.assertRaises(ValueError): self.validate(data)

    def test_duplicate_and_overbudget_receipts_rejected(self):
        for count in (2, 9):
            data = fixture(); data[2]['crop_checks'] *= count
            with self.assertRaises(ValueError): self.validate(data)

    def test_mock_ocr_without_native_crop_capability_retains_legacy_layout(self):
        class PSM: pass
        class OCR: pass
        OCR.PSM = PSM
        self.assertIsNone(worker._crop_checks(object(), {}, OCR, '', 'rus'))

    def test_worker_two_reads_unique_angle_and_language_are_required(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow native worker dependency unavailable')
        from types import SimpleNamespace
        class API:
            def __init__(self, **kwargs):
                calls.append(kwargs)
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def SetImage(self, image): pass
            def Recognize(self): self.value = next(outputs)
            def GetUTF8Text(self): return self.value[0]
            def AllWordConfidences(self): return [self.value[1]]
            def MeanTextConf(self): return self.value[1]
        native = SimpleNamespace(PSM=SimpleNamespace(SINGLE_LINE=7, SINGLE_WORD=8), PyTessBaseAPI=API)
        data = fixture('kr', 95)
        original = deepcopy(data[2])
        image = Image.new('L', (600, 300), 255)
        try:
            calls, outputs = [], iter([('кг\n', 74), ('кг\n', 85), ('bad', 95)])
            checks = worker._crop_checks(image, data[2], native, '/models', 'eng+rus')
            self.assertEqual(len(checks), 1)
            self.assertEqual(checks[0]['language'], 'rus')
            self.assertEqual([v['psm'] for v in checks[0]['reads']], [7, 8])
            self.assertEqual(data[2], original)
            calls, outputs = [], iter([('кг', 80)] * 4)
            self.assertEqual(worker._crop_checks(image, data[2], native, '/models', 'eng+rus'), [])
            calls, outputs = [], iter([('кг', 69), ('bad', 95)])
            self.assertEqual(worker._crop_checks(image, data[2], native, '/models', 'eng+rus'), [])
        finally:
            image.close()


if __name__ == '__main__':
    unittest.main()
