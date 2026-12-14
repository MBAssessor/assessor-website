"""Strict frozen Records JSON loading across the two stored SHA conventions."""
import hashlib
import json
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import record_adapter
from app.domain.preparation.record_adapter import _decode_frozen_dataset, load_frozen_dataset


def sha(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


class PreparationFrozenDatasetTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as conn:
            conn.execute(text("CREATE TABLE records (id INTEGER PRIMARY KEY, client_id INTEGER, "
                              "record_type TEXT, lrn TEXT, mrn TEXT)"))
            conn.execute(text("CREATE TABLE record_datasets (id INTEGER PRIMARY KEY, "
                              "record_id INTEGER, version_no INTEGER, dataset_json TEXT, "
                              "dataset_sha256 TEXT, status TEXT)"))
            conn.execute(text("INSERT INTO records VALUES (11,1,'EX','SYN-LRN',NULL)"))
        self.data = {"record_type": "EX", "goods_items": [],
                     "metadata": {"customs_form_id": "ex-ie515-3.10", "label": "Žąsis"}}
        self.store(json.dumps(self.data, sort_keys=True, ensure_ascii=False))

    def store(self, raw, digest=None, *, row_id=12, version=1, status="frozen"):
        with self.engine.begin() as conn:
            conn.execute(text("INSERT INTO record_datasets "
                              "(id,record_id,version_no,dataset_json,dataset_sha256,status) "
                              "VALUES(:id,11,:version,:raw,:sha,:status) "
                              "ON CONFLICT(id) DO UPDATE SET version_no=excluded.version_no, "
                              "dataset_json=excluded.dataset_json, "
                              "dataset_sha256=excluded.dataset_sha256,status=excluded.status"),
                         {"id": row_id, "version": version, "raw": raw,
                          "sha": digest or sha(raw), "status": status})

    def load(self, client_id=1, dataset_id=12):
        with Session(self.engine) as db:
            return load_frozen_dataset(db, 11, dataset_id, client_id)

    def invalid(self, code, dataset_id=12):
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            self.load(dataset_id=dataset_id)
        self.assertEqual(caught.exception.errors, [code])

    def test_exact_raw_sha_accepts_preparation_writer_spaced_unicode_json(self):
        record, row, data = self.load()
        self.assertEqual(record["lrn"], "SYN-LRN")
        self.assertEqual(row["id"], 12)
        self.assertEqual(data, self.data)

    def test_compact_canonical_sha_accepts_generic_writer_noncompact_store(self):
        stored = json.dumps(self.data, ensure_ascii=False)
        self.assertNotEqual(stored, canonical(self.data))
        self.store(stored, sha(canonical(self.data)))
        self.assertEqual(self.load()[2], self.data)

    def test_dict_input_accepts_only_canonical_sha(self):
        self.assertEqual(_decode_frozen_dataset(self.data, sha(canonical(self.data))), self.data)
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            _decode_frozen_dataset(self.data, sha(json.dumps(self.data, ensure_ascii=False)))
        self.assertEqual(caught.exception.errors, ["declaration_dataset_digest_mismatch"])

    def test_tamper_or_unknown_digest_rejected(self):
        stored = json.dumps(self.data, sort_keys=True, ensure_ascii=False)
        self.store(stored + " ", sha(stored))
        self.invalid("declaration_dataset_digest_mismatch")
        self.store(stored, "0" * 64)
        self.invalid("declaration_dataset_digest_mismatch")

    def test_nested_duplicate_rejected_even_with_matching_raw_sha(self):
        raw = '{"metadata":{"a":1,"a":2}}'
        self.store(raw)
        self.invalid("declaration_dataset_invalid")

    def test_nonfinite_and_overflow_float_rejected_even_with_matching_raw_sha(self):
        for raw in ('{"n":NaN}', '{"n":Infinity}', '{"n":1e999}'):
            with self.subTest(raw=raw):
                self.store(raw)
                self.invalid("declaration_dataset_invalid")
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            _decode_frozen_dataset({"n": float("inf")}, "0" * 64)

    def test_bad_unicode_wrong_root_depth_and_size_fail_closed(self):
        for raw in ('{"name":"\\ud800"}', '[1,2,3]',
                    '{"deep":' + '[' * 130 + '0' + ']' * 130 + '}'):
            with self.subTest(raw=raw[:30]):
                self.store(raw)
                self.invalid("declaration_dataset_invalid")
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            _decode_frozen_dataset({"name": "\ud800"}, "0" * 64)
        self.assertEqual(caught.exception.errors, ["declaration_dataset_invalid"])
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            _decode_frozen_dataset('{"name":"\ud800"}', "0" * 64)
        self.assertEqual(caught.exception.errors, ["declaration_dataset_invalid"])
        self.store('{"x":"' + 'a' * 4_000_000 + '"}')
        self.invalid("declaration_dataset_size_limit")

    def test_node_count_limit_rejects_dense_json_before_serializing(self):
        with patch.object(record_adapter, "MAX_FROZEN_NODES", 3):
            with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
                _decode_frozen_dataset('{"items":[1,2]}', sha('{"items":[1,2]}'))
        self.assertEqual(caught.exception.errors, ["declaration_dataset_invalid"])

    def test_status_ownership_latest_ex_and_lrn_gates_remain(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.load(client_id=2)
        self.store(json.dumps(self.data), row_id=13, version=2, status="draft")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.load(dataset_id=12)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.load(dataset_id=13)
        self.store(json.dumps(self.data), row_id=13, version=2, status="frozen")
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE records SET record_type='IM' WHERE id=11"))
        self.invalid("saved_export_declaration_required", dataset_id=13)
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE records SET record_type='EX',lrn='' WHERE id=11"))
        self.invalid("saved_export_declaration_required", dataset_id=13)


if __name__ == "__main__":
    unittest.main()
