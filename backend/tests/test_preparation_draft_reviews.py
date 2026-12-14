"""Synthetic draft preflight acknowledgement; no release or transport authority."""
from copy import deepcopy
import os
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text
from pydantic import ValidationError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.draft_reviews import inspect_draft_reviews, record_draft_review, _intent_sha
from app.domain.preparation.contracts import DraftReviewIn
from app.models import OrderDraft
import test_preparation_form_preflight as fixtures


class PreparationDraftReviewTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormPreflightTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.record_id = self.helper.record_id
        self.enterContext(patch.object(packages, "SessionLocal", self.fixture.sessions))

    def preflight(self):
        return self.helper.inspect()

    def payload(self, report=None, request_id=None):
        report = report or self.preflight()
        return {"request_id": str(request_id or uuid4()),
                "expected_dataset_id": report["dataset_id"],
                "expected_dataset_sha256": report["dataset_sha256"],
                "expected_preflight_fingerprint": report["fingerprint"],
                "reviewed_snapshot": True, "reason": "Synthetic review only"}

    def get(self, actor=1):
        return inspect_draft_reviews(1, actor, self.record_id)

    def post(self, payload, actor=1):
        return record_draft_review(1, actor, self.record_id, **payload)

    def prepare_package(self):
        selected = self.helper.helper.helper.fixture.selection()
        with self.fixture.sessions() as db:
            selected["lrn"] = db.execute(text("SELECT lrn FROM records WHERE id=:id"),
                                         {"id": self.record_id}).scalar_one()
        state = packages.save_attachment_plan(1, 1, selected)
        packages.build_declaration_attachment_package(1, 1)
        return state

    def test_get_is_read_only_and_scope_is_narrow(self):
        with self.fixture.sessions() as db:
            before = db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        result = self.get()
        self.assertEqual(result, self.get())
        self.assertEqual(result["scope"], "saved_draft_preflight_acknowledgement")
        self.assertEqual(result["items"], [])
        self.assertTrue(result["current"]["can_record_review"])
        self.assertFalse(result["ready_for_submission"] or result["handoff_available"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(), before)

    def test_reason_rejects_database_invalid_characters_before_write(self):
        payload = self.payload()
        for reason in ("bad\x00reason", "bad\ud800reason"):
            with self.subTest(reason=repr(reason)):
                with self.assertRaises(ValidationError):
                    DraftReviewIn.model_validate(dict(payload, reason=reason))

    def test_receipt_keeps_dataset_and_preflight_fingerprint_unchanged(self):
        before = self.preflight()
        with self.fixture.sessions() as db:
            dataset = db.execute(text("SELECT dataset_json,dataset_sha256,status FROM record_datasets "
                                      "WHERE id=:id"), {"id": before["dataset_id"]}).one()
            audit_count = db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        result = self.post(self.payload(before))
        self.assertTrue(result["changed"])
        self.assertFalse(result["replayed"])
        self.assertEqual(result["items"][0]["state"], "current")
        self.assertEqual(result["items"][0]["receipt"]["observed"]["blockers"], before["blockers"])
        self.assertFalse(result["ready_for_submission"] or result["handoff_available"])
        self.assertEqual(self.preflight()["fingerprint"], before["fingerprint"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT dataset_json,dataset_sha256,status "
                                             "FROM record_datasets WHERE id=:id"),
                                           {"id": before["dataset_id"]}).one(), dataset)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(), audit_count + 1)

    def test_exact_replay_has_one_receipt_and_one_audit(self):
        payload = self.payload()
        first = self.post(payload)
        second = self.post(payload)
        self.assertTrue(second["replayed"])
        self.assertFalse(second["changed"])
        self.assertEqual(second["items"], first["items"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log WHERE "
                                             "event_type='preparation_draft_review_recorded'")).scalar_one(), 1)
        reused = dict(payload, reason="Different intent")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(reused)

    def test_dataset_or_source_drift_rejects_old_request(self):
        payload = self.payload()
        self.post(payload)
        self.helper.modify_latest(lambda data: data["metadata"].update(source_name="edited"), version=2)
        self.assertEqual(self.get()["items"][0]["state"], "stale")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(payload)
        current = self.payload()
        with self.fixture.sessions() as db:
            doc = db.execute(text("SELECT id FROM draft_documents ORDER BY id LIMIT 1")).scalar_one()
            db.execute(text("UPDATE draft_documents SET filename='changed.pdf' WHERE id=:id"), {"id": doc})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(current)

    def test_package_change_stales_old_request_and_receipt_does_not_stale_package(self):
        old = self.payload()
        self.prepare_package()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(old)
        current = self.preflight()
        self.assertEqual(current["attachment_preflight"]["package"]["state"], "prepared")
        receipt = self.post(self.payload(current))
        self.assertEqual(receipt["items"][0]["receipt"]["observed"]["package_zip_sha256"],
                         current["attachment_preflight"]["package"]["zip_sha256"])
        after = self.preflight()
        self.assertEqual(after["fingerprint"], current["fingerprint"])
        self.assertEqual(after["attachment_preflight"]["package"]["state"], "prepared")

    def test_foreign_actor_and_noneditable_record_are_rejected(self):
        payload = self.payload()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.get(actor=2)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.post(payload, actor=2)
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET mrn='SYN-MRN' WHERE id=:id"), {"id": self.record_id})
            db.commit()
        self.assertFalse(self.get()["current"]["can_record_review"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(payload)

    def test_archived_or_frozen_record_cannot_record_review(self):
        payload = self.payload()
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET is_archived=:archived WHERE id=:id"),
                       {"id": self.record_id, "archived": True})
            db.commit()
        self.assertFalse(self.get()["current"]["can_record_review"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(payload)
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET is_archived=:archived WHERE id=:id"),
                       {"id": self.record_id, "archived": False})
            db.execute(text("UPDATE record_datasets SET status='frozen' WHERE record_id=:id"),
                       {"id": self.record_id})
            db.commit()
        self.assertFalse(self.get()["current"]["can_record_review"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(payload)

    def test_malformed_ledger_fails_closed(self):
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = dict(draft.extracted_data, _preparation_draft_reviews=None)
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.get()

    def test_receipt_request_identity_cannot_be_rewritten(self):
        self.post(self.payload())
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data["_preparation_draft_reviews"]["items"][0]["request_id"] = str(uuid4())
            draft.extracted_data = data
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.get()

    def test_capacity_blocks_new_request_but_allows_exact_replay(self):
        payload = self.payload()
        self.post(payload)
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            ledger = deepcopy(draft.extracted_data["_preparation_draft_reviews"])
            original = ledger["items"][0]
            for _ in range(99):
                clone = deepcopy(original)
                clone["request_id"] = str(uuid4())
                clone["request_intent_sha256"] = _intent_sha(1, 1, self.record_id, 1, {
                    "request_id": clone["request_id"],
                    "expected_dataset_id": clone["dataset_id"],
                    "expected_dataset_sha256": clone["dataset_sha256"],
                    "expected_preflight_fingerprint": clone["preflight_fingerprint"],
                    "reviewed_snapshot": True, "reason": clone["reason"],
                })
                ledger["items"].append(clone)
            draft.extracted_data = dict(draft.extracted_data, _preparation_draft_reviews=ledger)
            db.commit()
        self.assertFalse(self.get()["current"]["can_record_review"])
        self.assertTrue(self.post(payload)["replayed"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.post(self.payload())

    def test_audit_failure_rolls_back_receipt(self):
        before = self.preflight()
        with patch.object(packages, "log_event_system", side_effect=RuntimeError("synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.post(self.payload(before))
        self.assertEqual(self.get()["items"], [])
        self.assertEqual(self.preflight()["fingerprint"], before["fingerprint"])

    @unittest.skipUnless(os.environ.get("DOCUMENT_PIPELINE_TEST_PG_DSN"),
                         "PostgreSQL row-lock test needs private synthetic DSN")
    def test_two_concurrent_receipts_append_under_draft_lock(self):
        report = self.preflight()
        first_payload = self.payload(report)
        second_payload = self.payload(report)
        at_audit = threading.Event()
        second_started = threading.Event()
        second_done = threading.Event()
        release = threading.Event()
        failures = []
        original_audit = packages.log_event_system
        calls = []

        def paused_audit(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                at_audit.set()
                if not release.wait(10):
                    raise AssertionError("first receipt audit not released")
            return original_audit(*args, **kwargs)

        def first():
            try:
                self.post(first_payload)
            except BaseException as exc:
                failures.append(exc)

        def second():
            try:
                if not at_audit.wait(10):
                    raise AssertionError("first receipt did not reach audit")
                second_started.set()
                self.post(second_payload)
            except BaseException as exc:
                failures.append(exc)
            finally:
                second_done.set()

        with patch.object(packages, "log_event_system", side_effect=paused_audit):
            threads = [threading.Thread(target=first), threading.Thread(target=second)]
            for thread in threads:
                thread.start()
            try:
                self.assertTrue(at_audit.wait(10))
                self.assertTrue(second_started.wait(10))
                self.assertFalse(second_done.wait(.15), "second receipt bypassed draft row lock")
            finally:
                release.set()
                for thread in threads:
                    thread.join(12)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        if failures:
            raise failures[0]
        self.assertEqual(len(self.get()["items"]), 2)
        self.assertEqual(self.preflight()["fingerprint"], report["fingerprint"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log WHERE "
                                             "event_type='preparation_draft_review_recorded'")).scalar_one(), 2)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_datasets WHERE record_id=:id"),
                                         {"id": self.record_id}).scalar_one(), 1)


if __name__ == "__main__":
    unittest.main()
