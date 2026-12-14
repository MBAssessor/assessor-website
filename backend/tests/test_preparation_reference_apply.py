"""Reviewed reference proposal apply on synthetic saved EX drafts."""
from copy import deepcopy
import os
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError
from fastapi import HTTPException
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight, reference_apply
from app.domain.preparation.contracts import ReferenceApplyIn
from app.models import DraftDocument
import test_preparation_reference_proposal as proposal_fixtures


class PreparationReferenceApplyTests(unittest.TestCase):
    def setUp(self):
        self.base = proposal_fixtures.PreparationReferenceProposalTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fixture = self.base.fixture
        self.record_id = self.base.record_id
        self.placement = self.base.item_transport()

    def request(self, placements=None):
        selected = placements if placements is not None else [self.placement]
        proposal = self.base.preview(selected)
        report = self.base.preflight()
        return {
            "request_id": str(uuid4()),
            "expected_dataset_id": report["dataset_id"],
            "expected_dataset_sha256": report["dataset_sha256"],
            "expected_preflight_fingerprint": report["fingerprint"],
            "expected_plan_fingerprint": self.base.plan_state["fingerprint"],
            "expected_proposal_fingerprint": proposal["proposal_fingerprint"],
            "placements": selected,
            "reviewed_placements": True,
            "reason": "Reviewed document placement for this draft.",
        }

    def apply(self, payload=None, actor=1):
        return reference_apply.apply_reference_proposal(1, actor, self.record_id,
                                                        **(payload or self.request()))

    def counts(self):
        with self.fixture.sessions() as db:
            return (db.execute(text("SELECT COUNT(*) FROM record_datasets WHERE record_id=:rid"),
                               {"rid": self.record_id}).scalar_one(),
                    db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one())

    def test_adds_new_draft_version_and_preserves_other_dataset_fields(self):
        request = self.request()
        before = self.counts()
        with self.fixture.sessions() as db:
            source_raw = db.execute(text("SELECT dataset_json,dataset_sha256 FROM record_datasets "
                                         "WHERE id=:id"), {"id": request["expected_dataset_id"]}).one()
            source = form_preflight._dataset(*source_raw)
        result = self.apply(request)
        self.assertTrue(result["changed"])
        self.assertFalse(result["replayed"] or result["ready_for_submission"]
                         or result["handoff_available"] or result["business_rules_checked"])
        self.assertTrue(result["template_review_required"])
        self.assertEqual(result["source_dataset_id"], request["expected_dataset_id"])
        self.assertEqual(self.counts(), (before[0] + 1, before[1] + 1))
        with self.fixture.sessions() as db:
            old_raw = db.execute(text("SELECT dataset_json,dataset_sha256 FROM record_datasets "
                                      "WHERE id=:id"), {"id": request["expected_dataset_id"]}).one()
            new_raw = db.execute(text("SELECT dataset_json,dataset_sha256,status,version_no "
                                      "FROM record_datasets WHERE id=:id"),
                                 {"id": result["dataset_id"]}).one()
            ledger = db.get(proposal_fixtures.packages.OrderDraft, 1).extracted_data[
                reference_apply.LEDGER_KEY]
        self.assertEqual(old_raw, source_raw)
        self.assertEqual(new_raw.status, "draft")
        self.assertEqual(new_raw.version_no, result["version_no"])
        self.assertEqual(new_raw.dataset_sha256, result["dataset_sha256"])
        new = form_preflight._dataset(new_raw.dataset_json, new_raw.dataset_sha256)
        expected = deepcopy(source)
        target = expected["metadata"]["declaration_template"]
        ship = next(child for child in target["children"] if child["tag"] == "GoodsShipment")
        item = next(child for child in ship["children"] if child["tag"] == "GoodsItem")
        item["children"].append({"tag": "TransportDocument", "text": "", "children": [
            {"tag": "sequenceNumber", "text": "1", "children": []},
            {"tag": "referenceNumber", "text": "SYN-CMR", "children": []},
            {"tag": "type", "text": "N730", "children": []},
        ]})
        expected["metadata"]["template_review_required"] = True
        self.assertEqual(new, expected)
        self.assertEqual(len(ledger["items"]), 1)
        self.assertEqual(ledger["items"][0]["result"]["dataset_sha256"], result["dataset_sha256"])
        self.assertEqual(self.base.preflight()["fingerprint"], result["preflight_fingerprint"])

    def test_exact_retry_is_read_only_but_old_binding_or_reused_uuid_conflicts(self):
        request = self.request()
        first = self.apply(request)
        before = self.counts()
        retry = self.apply(request)
        self.assertEqual((retry["dataset_id"], retry["dataset_sha256"]),
                         (first["dataset_id"], first["dataset_sha256"]))
        self.assertTrue(retry["replayed"])
        self.assertFalse(retry["changed"])
        self.assertEqual(self.counts(), before)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.apply(dict(request, reason="A different review reason"))
        with self.fixture.sessions() as db:
            path = self.fixture.root / db.get(DraftDocument, 1).storage_key
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.apply(request)
        self.assertEqual(self.counts(), before)

    def test_all_already_present_is_no_op_without_receipt_or_audit(self):
        def add(data):
            data["metadata"]["template_review_required"] = False
            ship = next(child for child in data["metadata"]["declaration_template"]["children"]
                        if child["tag"] == "GoodsShipment")
            item = next(child for child in ship["children"] if child["tag"] == "GoodsItem")
            item["children"].append({"tag": "TransportDocument", "text": "", "children": [
                {"tag": "sequenceNumber", "text": "1", "children": []},
                {"tag": "referenceNumber", "text": "SYN-CMR", "children": []},
                {"tag": "type", "text": "N730", "children": []},
            ]})
        self.base.helper.modify_latest(add, version=2)
        request = self.request()
        before = self.counts()
        result = self.apply(request)
        self.assertFalse(result["changed"] or result["replayed"])
        self.assertFalse(result["template_review_required"])
        self.assertEqual(result["dataset_id"], request["expected_dataset_id"])
        self.assertEqual(self.counts(), before)
        with self.fixture.sessions() as db:
            draft = db.get(proposal_fixtures.packages.OrderDraft, 1)
            self.assertNotIn(reference_apply.LEDGER_KEY, draft.extracted_data)

    def test_stale_bindings_foreign_actor_and_review_input_rejected(self):
        request = self.request()
        for update in ({"expected_dataset_id": request["expected_dataset_id"] + 1},
                       {"expected_dataset_sha256": "0" * 64},
                       {"expected_preflight_fingerprint": "0" * 64},
                       {"expected_plan_fingerprint": "0" * 64},
                       {"expected_proposal_fingerprint": "0" * 64}):
            with self.subTest(update=update), self.assertRaises(packages.DeclarationAttachmentError):
                self.apply(dict(request, **update))
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.apply(request, actor=2)
        for update in ({"reviewed_placements": 1}, {"reviewed_placements": False},
                       {"placements": []}, {"reason": "abc\x00def"}):
            with self.subTest(update=repr(update)), self.assertRaises(ValidationError):
                ReferenceApplyIn.model_validate(dict(request, **update))
        with self.assertRaises(HTTPException):
            ReferenceApplyIn.model_validate(dict(request, reason="abc\ud800def"))
        self.assertEqual(self.counts()[0], 1)

    def test_audit_failure_rolls_back_dataset_and_case_receipt(self):
        request = self.request()
        before = self.counts()
        with patch.object(packages, "log_event_system", side_effect=RuntimeError("audit_unavailable")):
            with self.assertRaises(RuntimeError):
                self.apply(request)
        self.assertEqual(self.counts(), before)
        with self.fixture.sessions() as db:
            draft = db.get(proposal_fixtures.packages.OrderDraft, 1)
            self.assertNotIn(reference_apply.LEDGER_KEY, draft.extracted_data)

    def test_changed_structured_source_evidence_after_insert_rolls_back(self):
        request = self.request()
        before = self.counts()
        inspect = form_preflight.inspect_saved_form_preflight_in_session

        def drift_after_insert(*args):
            report = inspect(*args)
            if report["dataset_id"] != request["expected_dataset_id"]:
                report = deepcopy(report)
                report["initial_source_freshness"]["current_line_evidence_fingerprint"] = "0" * 64
            return report

        with patch.object(form_preflight, "inspect_saved_form_preflight_in_session",
                          side_effect=drift_after_insert):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.apply(request)
        self.assertEqual(self.counts(), before)
        with self.fixture.sessions() as db:
            draft = db.get(proposal_fixtures.packages.OrderDraft, 1)
            self.assertNotIn(reference_apply.LEDGER_KEY, draft.extracted_data)

    def test_malformed_case_ledger_is_fail_closed(self):
        request = self.request()
        with self.fixture.sessions() as db:
            draft = db.get(proposal_fixtures.packages.OrderDraft, 1)
            draft.extracted_data = {**draft.extracted_data, reference_apply.LEDGER_KEY: None}
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.apply(request)
        self.assertEqual(self.counts()[0], 1)

    @unittest.skipUnless(os.environ.get("DOCUMENT_PIPELINE_TEST_PG_DSN"),
                         "PostgreSQL row-lock test needs private synthetic DSN")
    def test_concurrent_same_uuid_waits_then_replays_one_version(self):
        request = self.request()
        original_audit = packages.log_event_system
        at_audit = threading.Event()
        second_started = threading.Event()
        second_done = threading.Event()
        release = threading.Event()
        results, failures = [], []

        def paused_audit(*args, **kwargs):
            at_audit.set()
            if not release.wait(10):
                raise AssertionError("first apply audit not released")
            return original_audit(*args, **kwargs)

        def first():
            try:
                results.append(self.apply(request))
            except BaseException as exc:
                failures.append(exc)

        def second():
            try:
                if not at_audit.wait(10):
                    raise AssertionError("first apply did not reach audit")
                second_started.set()
                results.append(self.apply(request))
            except BaseException as exc:
                failures.append(exc)
            finally:
                second_done.set()

        before = self.counts()
        with patch.object(packages, "log_event_system", side_effect=paused_audit):
            threads = [threading.Thread(target=first), threading.Thread(target=second)]
            for thread in threads:
                thread.start()
            try:
                self.assertTrue(at_audit.wait(10))
                self.assertTrue(second_started.wait(10))
                self.assertFalse(second_done.wait(.15), "second apply bypassed draft lock")
            finally:
                release.set()
                for thread in threads:
                    thread.join(12)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        if failures:
            raise failures[0]
        self.assertEqual(len(results), 2)
        self.assertEqual(sorted((item["changed"], item["replayed"]) for item in results),
                         [(False, True), (True, False)])
        self.assertEqual(self.counts(), (before[0] + 1, before[1] + 1))


if __name__ == "__main__":
    unittest.main()
