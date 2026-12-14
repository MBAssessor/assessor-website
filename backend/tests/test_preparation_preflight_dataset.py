"""Preparation preflight accepts the two stored Records digest conventions safely."""

import hashlib
import json
import unittest

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.form_preflight import _dataset


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


class PreparationPreflightDatasetTests(unittest.TestCase):
    def assert_rejected(self, raw, digest, code):
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            _dataset(raw, digest)
        self.assertEqual(caught.exception.errors, [code])

    def test_generic_records_writer_noncompact_json_and_canonical_digest(self):
        data = {"schema_version": "v1", "record_type": "EX",
                "metadata": {"customs_form_id": "ex-ie515-3.10"},
                "goods_items": []}
        stored_text = json.dumps(data)
        self.assertNotEqual(_sha(stored_text), _sha(_canonical(data)))
        self.assertEqual(_dataset(stored_text, _sha(_canonical(data))), data)

    def test_exact_text_digest_and_dict_canonical_digest(self):
        data = {"record_type": "EX", "metadata": {"name": "lietuvių"}}
        text = json.dumps(data, ensure_ascii=False, sort_keys=True)
        self.assertEqual(_dataset(text, _sha(text)), data)
        self.assertEqual(_dataset(data, _sha(_canonical(data))), data)
        self.assert_rejected(data, _sha(text), "preflight_dataset_sha_mismatch")

    def test_tampered_digest_and_raw_size_remain_distinct(self):
        text = '{"record_type":"EX"}'
        self.assert_rejected(text, "0" * 64, "preflight_dataset_sha_mismatch")
        oversized = '{"padding":"' + "x" * 4_000_001 + '"}'
        self.assert_rejected(oversized, _sha(oversized), "preflight_dataset_too_large")

    def test_duplicate_key_preserves_specific_error(self):
        raw = '{"outer":{"name":1,"name":2}}'
        self.assert_rejected(raw, _sha(raw), "preflight_duplicate_json_key")

    def test_nonfinite_numbers_are_rejected_even_with_matching_raw_digest(self):
        for raw in ('{"value":NaN}', '{"value":Infinity}', '{"value":1e999}'):
            with self.subTest(raw=raw):
                self.assert_rejected(raw, _sha(raw), "preflight_dataset_invalid_json")
        self.assert_rejected({"value": float("inf")}, "0" * 64,
                             "preflight_dataset_invalid_json")

    def test_lone_surrogates_are_rejected_even_with_matching_raw_digest(self):
        escaped = '{"value":"\\ud800"}'
        self.assert_rejected(escaped, _sha(escaped), "preflight_dataset_invalid_json")
        self.assert_rejected({"value": "\ud800"}, "0" * 64,
                             "preflight_dataset_invalid_json")

    def test_bounded_tree_rejects_depth_and_node_count(self):
        deep = {}
        for _ in range(128):
            deep = {"next": deep}
        raw = json.dumps(deep)
        self.assert_rejected(raw, _sha(raw), "preflight_dataset_invalid_json")
        broad = {"items": [None] * 250_000}
        raw = json.dumps(broad)
        self.assert_rejected(raw, _sha(raw), "preflight_dataset_invalid_json")

    def test_materialized_invalid_types_and_nonobject_root(self):
        self.assert_rejected({"value": object()}, "0" * 64,
                             "preflight_dataset_invalid_json")
        self.assert_rejected({1: "value"}, "0" * 64,
                             "preflight_dataset_invalid_json")
        raw = '[1,2]'
        self.assert_rejected(raw, _sha(raw), "preflight_dataset_invalid_json")


if __name__ == "__main__":
    unittest.main()
