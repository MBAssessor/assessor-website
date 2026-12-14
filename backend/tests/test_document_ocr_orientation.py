"""Bounded OSD proposal checking; no case IDs or page-specific rotations."""
from types import SimpleNamespace
from contextlib import contextmanager
import os
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from app.domain.drafts import document_text_worker as worker


class OcrOrientationTests(unittest.TestCase):
    def orient(self, image, angle, scores, confidence=1.1):
        detector = MagicMock()
        detector.DetectOrientationScript.return_value = {"orient_deg": angle, "orient_conf": confidence}
        manager = MagicMock()
        manager.__enter__.return_value = detector
        api = MagicMock()
        api.AllWordConfidences.side_effect = scores
        api.GetUTF8Text.return_value = "Synthetic thumbnail recognition"
        recognizer = MagicMock()
        recognizer.__enter__.return_value = api
        library = SimpleNamespace(PyTessBaseAPI=MagicMock(side_effect=[manager, recognizer]),
                                  PSM=SimpleNamespace(OSD_ONLY=0, AUTO=3))
        with patch.object(worker.Path, "is_file", return_value=True):
            result, metadata = worker._oriented_ocr_image(image, library, "/synthetic-model", "eng+lit+rus")
        return result, metadata, api, detector

    def test_right_angle_requires_recognition_improvement(self):
        for angle in (90, 180, 270):
            with self.subTest(angle=angle), Image.new("L", (40, 20)) as source:
                output, metadata, api, _ = self.orient(source, angle, [[10, 0], [95] * 20])
                try:
                    self.assertEqual(metadata["rotation_degrees"], angle)
                    self.assertEqual(output.size, (20, 40) if angle in (90, 270) else (40, 20))
                    self.assertEqual(source.size, (40, 20))
                    self.assertEqual(api.Recognize.call_count, 2)
                finally:
                    output.close()

    def test_wrong_osd_proposal_does_not_invert_upright_page(self):
        with Image.new("L", (40, 20)) as source:
            result, metadata, _, _ = self.orient(source, 180, [[95] * 20, [10] * 10])
            self.assertIs(result, source)
            self.assertEqual(metadata["rotation_degrees"], 0)

    def test_sparse_or_close_scores_keep_original(self):
        for scores in ([[0], [99]], [[90] * 10, [92] * 10]):
            with self.subTest(scores=scores), Image.new("L", (40, 20)) as source:
                result, metadata, _, _ = self.orient(source, 90, scores)
                self.assertIs(result, source)
                self.assertEqual(metadata["rotation_degrees"], 0)

    def test_thumbnail_size_and_probe_count_are_bounded(self):
        with Image.new("L", (4000, 3000)) as source:
            output, _, api, detector = self.orient(source, 90, [[95] * 20, [0]])
            self.assertIs(output, source)
            probe = detector.SetImage.call_args.args[0]
            self.assertLessEqual(max(probe.size), 1200)
            self.assertEqual(api.SetImage.call_count, 2)

    def test_unknown_osd_or_missing_model_retains_original(self):
        with Image.new("L", (40, 20)) as source:
            output, metadata, api, _ = self.orient(source, None, [])
            self.assertIs(output, source)

            self.assertEqual(metadata["orientation_method"], "unavailable")
            api.Recognize.assert_not_called()
            with patch.object(worker.Path, "is_file", return_value=False):
                output, _ = worker._oriented_ocr_image(source, object(), "/synthetic-model", "eng+lit+rus")
            self.assertIs(output, source)

    def test_phantom_confidence_without_text_cannot_select_orientation(self):
        self.assertEqual(worker._orientation_score([99] * 1000, ""), 0)
        self.assertEqual(worker._orientation_score([99] * 1000, "  \n"), 0)
        self.assertEqual(worker._orientation_score([99], "x" * (worker.MAX_TEXT + 1)), 0)

    def test_native_osd_failure_preserves_original_for_normal_recognition(self):
        library = SimpleNamespace(PyTessBaseAPI=MagicMock(side_effect=RuntimeError("no orientation")),
                                  PSM=SimpleNamespace(OSD_ONLY=0))
        with Image.new("L", (40, 20)) as source, patch.object(worker.Path, "is_file", return_value=True):
            result, metadata = worker._oriented_ocr_image(source, library, "/synthetic", "eng+lit+rus")
            self.assertIs(result, source)
            self.assertEqual(metadata["orientation_method"], "unavailable")

    def test_osd_probe_and_full_recognizer_engines_never_overlap(self):
        for orientation in (None, {"orient_deg": 90, "orient_conf": 2.0}):
            with self.subTest(orientation=orientation):
                active, sequence = [], []
                recognition_count = 0

                def factory(**options):
                    nonlocal recognition_count
                    self.assertEqual(active, [], "native engine initialized while another is alive")
                    if options["lang"] == "osd":
                        role = "osd"
                    else:
                        recognition_count += 1
                        role = "probe" if orientation and recognition_count == 1 else "full"
                    api = MagicMock()
                    api.DetectOrientationScript.return_value = orientation
                    api.AllWordConfidences.side_effect = [[10], [95] * 20] if role == "probe" else [[95]]
                    api.MeanTextConf.return_value = 95
                    api.GetUTF8Text.return_value = "Synthetic OCR text"

                    @contextmanager
                    def engine():
                        active.append(role)
                        sequence.append(role + "_enter")
                        try:
                            yield api
                        finally:
                            self.assertEqual(active.pop(), role)
                            sequence.append(role + "_exit")
                    return engine()

                library = SimpleNamespace(PyTessBaseAPI=factory, PSM=SimpleNamespace(OSD_ONLY=0, AUTO=3))
                with Image.new("L", (40, 20)) as image, \
                        patch.dict("sys.modules", {"tesserocr": library}), \
                        patch.dict(os.environ, {"DOCUMENT_TESSDATA": "/synthetic", "DOCUMENT_OCR_LANG": "eng+lit+rus"}), \
                        patch.object(worker.Path, "is_file", return_value=True):
                    result = worker._ocr_image(image)
                roles = ["osd", "probe", "full"] if orientation else ["osd", "full"]
                self.assertEqual(sequence, [event for role in roles for event in (role + "_enter", role + "_exit")])
                self.assertEqual(active, [])
                self.assertEqual(result["text"], "Synthetic OCR text")


if __name__ == "__main__":
    unittest.main()
