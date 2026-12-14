"""Audit INSERT failure must roll back package metadata; immutable files remain."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import re
import unittest

from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from app.domain.declarations import attachment_packager as packages
from app.models.audit_log import AuditLog
from app.models.draft_document import DraftDocument
from app.models.order_draft import OrderDraft
import test_attachment_packages as fixtures


class AttachmentPackageAuditAtomicityTests(unittest.TestCase):
    """Compose the existing isolated SQLite/private-PG fixture, not its tests."""

    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests(
            "test_mixed_six_page_original_references_and_idempotent_prepare")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    @contextmanager
    def audit_insert_failure(self):
        statements = []

        def fail(_conn, _cursor, statement, params, _context, _many):
            if re.search(r'\binsert\s+into\s+"?audit_log"?\b', statement, re.I):
                statements.append(statement)
                raise IntegrityError(statement, params, Exception("synthetic audit insert failure"))

        event.listen(self.fixture.engine, "before_cursor_execute", fail)
        try:
            yield statements
        finally:
            event.remove(self.fixture.engine, "before_cursor_execute", fail)

    def stored(self):
        with self.fixture.sessions() as db:
            return deepcopy(db.get(OrderDraft, 1).extracted_data)

    def count(self, name):
        with self.fixture.sessions() as db:
            return db.scalar(select(func.count()).select_from(AuditLog).where(
                AuditLog.event_type == name))

    def original(self):
        with self.fixture.sessions() as db:
            key = db.get(DraftDocument, 1).storage_key
        return self.fixture.root / key

    def test_plan_insert_failure_rolls_back_then_retry_and_replay_audit_once(self):
        before = self.stored()
        original = self.original()
        original_sha = hashlib.sha256(original.read_bytes()).hexdigest()
        with self.audit_insert_failure() as attempted:
            with self.assertRaises(IntegrityError):
                packages.save_attachment_plan(1, 1, self.fixture.selection())
        self.assertEqual(len(attempted), 1)
        self.assertEqual(self.stored(), before)
        self.assertEqual(self.count("declaration_attachment_plan_saved"), 0)
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), original_sha)

        state = packages.save_attachment_plan(1, 1, self.fixture.selection())
        self.assertEqual(self.count("declaration_attachment_plan_saved"), 1)
        replay = packages.save_attachment_plan(1, 1, self.fixture.selection(), state["fingerprint"])
        self.assertEqual(replay, state)
        self.assertEqual(self.count("declaration_attachment_plan_saved"), 1)

    def test_build_insert_failure_retains_old_zip_and_orphan_then_retry(self):
        prior_state, prior_result, old_path = self.fixture.prepare()
        old_sha = hashlib.sha256(old_path.read_bytes()).hexdigest()
        original = self.original()
        original_sha = hashlib.sha256(original.read_bytes()).hexdigest()
        next_selection = self.fixture.selection()
        next_selection["declaration_version"] = "synthetic-v2"
        next_state = packages.save_attachment_plan(1, 1, next_selection, prior_state["fingerprint"])
        before_pointer = self.stored()["_attachment_package"]
        folder = packages._safe_folder(1)
        files_before = set(folder.glob("attachments-*.zip"))
        self.assertIn(old_path, files_before)

        with self.audit_insert_failure() as attempted:
            with self.assertRaises(IntegrityError):
                packages.build_declaration_attachment_package(1, 1)
        self.assertEqual(len(attempted), 1)
        self.assertEqual(self.stored()["_attachment_package"], before_pointer)
        self.assertEqual(self.count("declaration_attachment_package_prepared"), 1)
        orphan_files = set(folder.glob("attachments-*.zip")) - files_before
        self.assertEqual(len(orphan_files), 1)
        orphan = next(iter(orphan_files))
        orphan_sha = hashlib.sha256(orphan.read_bytes()).hexdigest()
        self.assertEqual(hashlib.sha256(old_path.read_bytes()).hexdigest(), old_sha)
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), original_sha)

        result = packages.build_declaration_attachment_package(1, 1)
        retry_path = packages.get_declaration_attachment_package_path(1, 1)
        self.assertNotEqual(retry_path, orphan)
        self.assertNotEqual(retry_path, old_path)
        self.assertEqual(result["fingerprint"], next_state["fingerprint"])
        self.assertEqual(self.count("declaration_attachment_package_prepared"), 2)
        self.assertEqual(packages.build_declaration_attachment_package(1, 1), result)
        self.assertEqual(self.count("declaration_attachment_package_prepared"), 2)
        self.assertEqual(hashlib.sha256(orphan.read_bytes()).hexdigest(), orphan_sha)
        self.assertEqual(hashlib.sha256(old_path.read_bytes()).hexdigest(), old_sha)
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), original_sha)
        self.assertEqual(prior_result["package_filename"], old_path.name)

    def test_approval_insert_failure_preserves_prepared_then_retry_and_replay(self):
        state, prepared, path = self.fixture.prepare()
        package_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        original = self.original()
        original_sha = hashlib.sha256(original.read_bytes()).hexdigest()
        before_pointer = self.stored()["_attachment_package"]
        with self.audit_insert_failure() as attempted:
            with self.assertRaises(IntegrityError):
                packages.approve_attachment_package(1, 1, state["fingerprint"])
        self.assertEqual(len(attempted), 1)
        self.assertEqual(self.stored()["_attachment_package"], before_pointer)
        self.assertEqual(packages.get_attachment_plan(1, 1)["state"], "prepared")
        self.assertEqual(self.count("declaration_attachment_package_approved"), 0)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), package_sha)
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), original_sha)

        approved = packages.approve_attachment_package(1, 1, state["fingerprint"])
        self.assertEqual(approved["state"], "approved")
        self.assertEqual(self.count("declaration_attachment_package_approved"), 1)
        self.assertEqual(packages.approve_attachment_package(1, 1, state["fingerprint"]), approved)
        self.assertEqual(self.count("declaration_attachment_package_approved"), 1)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), package_sha)
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), original_sha)
        self.assertEqual(prepared["package_filename"], path.name)


if __name__ == "__main__":
    unittest.main()
