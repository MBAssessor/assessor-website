import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("storage_inventory", Path(__file__).resolve().parents[2] / "tools/ops/document_storage_inventory.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class StorageInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def file(self, stage, name="original", data=b"synthetic", mtime=1000):
        path = self.root / "document_pipeline" / stage / ("a" * 32) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (mtime, mtime))
        return path

    def test_counts_age_and_artifacts_without_reading_or_changing_contents(self):
        original = self.file("TEMP")
        self.file("CLEAN")
        artifact = self.file("CLEAN", "artifacts/normalized_private.pdf", b"rendered", 2000000)
        self.file("QUARANTINE", data=b"blocked")
        outside = self.root / "unrelated.txt"
        outside.write_bytes(b"unrelated")
        before = original.stat()
        with patch.object(Path, "open", side_effect=AssertionError("Inventory must not open files")):
            report = module.inventory(self.root, older_than_days=1, now=2000000)
        self.assertTrue(report["complete"])
        self.assertEqual(report["stages"]["CLEAN"]["files"], 2)
        self.assertEqual(report["stages"]["CLEAN"]["older_files"], 1)
        self.assertEqual(report["pipeline_bytes"], 9 + 9 + 8 + 7)
        self.assertNotIn("normalized_private", json.dumps(report))
        self.assertEqual(original.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertTrue(artifact.exists() and outside.exists())
        self.assertFalse(report["safe_to_delete_assessed"])

    def test_absent_storage_is_empty_and_limits_are_validated(self):
        self.assertEqual(module.inventory(self.root)["pipeline_bytes"], 0)
        for kwargs in [{"older_than_days": 0}, {"max_entries": 0}, {"max_entries": 1000001}]:
            with self.assertRaises(ValueError): module.inventory(self.root, **kwargs)

    def test_entry_budget_reports_incomplete_snapshot(self):
        self.file("TEMP")
        self.file("CLEAN")
        report = module.inventory(self.root, max_entries=1)
        self.assertTrue(report["truncated"])
        self.assertFalse(report["complete"])
        self.assertLessEqual(report["visited_entries"], 1)

    def test_symlinks_and_junctions_are_not_followed(self):
        self.file("TEMP")
        target = self.root / "private-outside"
        target.mkdir()
        (target / "not-counted").write_bytes(b"outside")
        link = self.root / "document_pipeline" / "CLEAN"
        try: link.symlink_to(target, target_is_directory=True)
        except OSError: self.skipTest("Directory symlink privilege unavailable")
        report = module.inventory(self.root)
        self.assertEqual(report["skipped_links"], 1)
        self.assertEqual(report["stages"]["CLEAN"]["files"], 0)
        self.assertFalse(report["complete"])

    def test_pipeline_link_is_rejected(self):
        target = self.root / "outside"
        target.mkdir()
        try: (self.root / "document_pipeline").symlink_to(target, target_is_directory=True)
        except OSError: self.skipTest("Directory symlink privilege unavailable")
        with self.assertRaises(ValueError): module.inventory(self.root)

    def test_metadata_errors_are_not_reported_as_complete(self):
        self.file("TEMP")
        with patch.object(module.os, "scandir", side_effect=PermissionError("synthetic")):
            report = module.inventory(self.root)
        self.assertGreater(report["metadata_errors"], 0)
        self.assertFalse(report["complete"])
