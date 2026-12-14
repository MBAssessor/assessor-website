"""Synthetic operator-attestation checks; no mail sending or declaration Apply."""
from copy import deepcopy
from uuid import uuid4
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from fastapi import HTTPException
from sqlalchemy import select

import test_preparation_clarifications as fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import clarifications, manual_clarifications, evidence, source_choices
from app.domain.preparation.contracts import ManualClarificationAnswerIn
from app.models.audit_log import AuditLog
from app.models.order_draft import OrderDraft
from app.models.draft_document import DraftDocument


class ManualClarificationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ClarificationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        # A manually known value needs no linked inbound reply or fabricated EML.
        with self.fixture.fixture.sessions() as db:
            db.get(OrderDraft, 1).inbound_message_id = None
            db.commit()

    def question(self, fields=("temperature",)):
        state = clarifications.list_clarifications(1, 1)
        return clarifications.create_clarification(1, 1, list(fields),
            "Confirm known transport details.", state["source_fingerprint"])

    def request(self, state, values=None, **changes):
        payload = {"request_id": str(uuid4()), "expected_revision": state["revision"],
            "expected_source_fingerprint": state["source_fingerprint"],
            "values": values or [{"field": "temperature", "value": "  +4 C  "}],
            "knowledge_basis": "Operator reviewed dispatch instructions",
            "reason": "Known transport instruction supplied by operator",
            "attested_known_information": True}
        payload.update(changes)
        return payload

    def record(self, state, request):
        return manual_clarifications.record_manual_answer(1, 1, state["items"][0]["id"], request)

    def audit_count(self, event="preparation_manual_clarification_answer_recorded"):
        with self.fixture.fixture.sessions() as db:
            return len(list(db.scalars(select(AuditLog).where(AuditLog.event_type == event))))

    def test_contract_strict_and_raw_values_preserved(self):
        state = self.question()
        request = self.request(state)
        model = ManualClarificationAnswerIn.model_validate(request)
        self.assertEqual(model.values[0].value, "  +4 C  ")
        for change in ({"attested_known_information": 1}, {"expected_revision": True},
                       {"values": [{"field": "temperature", "value": "\nunsafe"}]},
                       {"knowledge_basis": "ok"}, {"extra": 1},
                       {"request_id": str(uuid4()).upper()}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                ManualClarificationAnswerIn.model_validate(dict(request, **change))
        with self.assertRaises(HTTPException) as caught:
            ManualClarificationAnswerIn.model_validate(dict(request, values=[{
                "field": "temperature", "value": "\ud800"}]))
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(caught.exception.detail, "manual_clarification_invalid_text")
        saved = self.record(state, request)["items"][0]
        corrupt = deepcopy(saved["answer"])
        corrupt["request"]["values"][0]["value"] = "\ud800"
        self.assertFalse(manual_clarifications._answer_valid(saved, corrupt, 1, 1))

    def test_no_mail_record_review_candidate_then_explicit_source_choice(self):
        state = self.question()
        request = self.request(state)
        with patch.object(clarifications, "_verified_inbound", side_effect=AssertionError("no mail")):
            answer = self.record(state, request)
            item = answer["items"][0]
            self.assertEqual(item["status"], "answer_received")
            self.assertEqual(item["answer"]["binding"], "manual_operator_attestation")
            self.assertEqual(item["answer"]["request"], request)
            self.assertEqual(item["answer"]["text"], "temperature:   +4 C  ")
            self.assertNotIn("inbound_message_id", item["answer"])
            self.assertTrue(item["answer_source_valid"])
            self.assertEqual(self.record(state, request), answer)
            self.assertEqual(self.audit_count(), 1)
            before = evidence.inspect_sources(1, 1)
            self.assertFalse(any(c["source"]["kind"] == "manual_clarification_answer"
                                 for c in before["inventory"]["candidates"]))
            reviewed = clarifications.review_answer(1, 1, item["id"], answer["revision"], True)
            self.assertEqual(reviewed["items"][0]["effective_status"], "answer_reviewed")
            visible = evidence.inspect_sources(1, 1)
            candidates = [c for c in visible["inventory"]["candidates"]
                          if c["source"]["kind"] == "manual_clarification_answer"]
            self.assertEqual([(c["field"], c["value"]) for c in candidates],
                             [("temperature", "  +4 C  ")])
            self.assertEqual(candidates[0]["source"]["request_id"], request["request_id"])
            self.assertNotIn("raw_eml_sha256", candidates[0]["source"])
            with self.fixture.fixture.sessions() as db:
                self.assertNotIn("temperature", db.get(OrderDraft, 1).extracted_data["summary"].get("instructions", {}))
            choice = source_choices.apply_source_choices(1, 1, [candidates[0]["candidate_id"]],
                visible["evidence_fingerprint"], "Explicitly selected operator claim")
            self.assertFalse(choice["idempotent"])
            with self.fixture.fixture.sessions() as db:
                self.assertEqual(db.get(OrderDraft, 1).extracted_data["summary"]["instructions"]["temperature"],
                                 "+4 C")

    def test_exact_field_set_revision_client_and_context(self):
        state = self.question(("temperature", "vehicle"))
        request = self.request(state)
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.record(state, request)
        complete = self.request(state, values=[{"field": "temperature", "value": "+4 C"},
                                               {"field": "vehicle", "value": "ABC123"}])
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            manual_clarifications.record_manual_answer(1, 2, state["items"][0]["id"], complete)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.record(state, dict(complete, expected_revision=0))
        with self.fixture.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields or {}, source_mutation="changed")
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.record(state, complete)
        self.assertEqual(self.audit_count(), 0)

    def test_rejected_history_exact_retry_and_changed_uuid_intent(self):
        state = self.question()
        first_request = self.request(state)
        first = self.record(state, first_request)
        rejected = clarifications.review_answer(1, 1, first["items"][0]["id"], first["revision"], False)
        second_request = self.request(rejected, values=[{"field": "temperature", "value": "+5 C"}])
        second = self.record(rejected, second_request)
        self.assertEqual(len(second["items"][0]["answer_history"]), 1)
        self.assertFalse(second["items"][0]["answer_history"][0]["review"]["accepted"])
        self.assertEqual(self.record(state, first_request), second)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.record(state, dict(first_request, reason="Changed reason after recording"))
        other = clarifications.create_clarification(1, 1, ["temperature"],
            "Another separate question.", second["source_fingerprint"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            manual_clarifications.record_manual_answer(1, 1, other["items"][1]["id"],
                dict(first_request, expected_revision=other["revision"]))
        self.assertEqual(self.audit_count(), 2)
        with self.fixture.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data[clarifications.LEDGER_KEY]["items"][0]["answer_history"][0]["answer"]["request"]["reason"] = "tampered"
            draft.extracted_data = data
            db.commit()
        self.assertTrue(clarifications.list_clarifications(1, 1)["items"][0]["stale"])

    def test_manual_receipt_and_retained_history_tamper_fail_closed(self):
        state = self.question()
        answer = self.record(state, self.request(state))
        clarifications.review_answer(1, 1, state["items"][0]["id"], answer["revision"], True)
        self.assertTrue(any(c["source"]["kind"] == "manual_clarification_answer"
                            for c in evidence.inspect_sources(1, 1)["inventory"]["candidates"]))
        with self.fixture.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            item = data[clarifications.LEDGER_KEY]["items"][0]
            item["answer"]["values"][0]["value"] = "invented"
            draft.extracted_data = data
            db.commit()
        visible = clarifications.list_clarifications(1, 1)
        self.assertFalse(visible["items"][0]["answer_source_valid"])
        self.assertTrue(visible["items"][0]["stale"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            clarifications.review_answer(1, 1, visible["items"][0]["id"], answer["revision"], True)
        self.assertFalse(any(c["source"]["kind"] == "manual_clarification_answer"
                             for c in evidence.inspect_sources(1, 1)["inventory"]["candidates"]))

    def test_audit_failure_rolls_back_answer(self):
        state = self.question()
        with patch.object(packages, "log_event_system", side_effect=RuntimeError("synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.record(state, self.request(state))
        current = clarifications.list_clarifications(1, 1)
        self.assertEqual(current["revision"], state["revision"])
        self.assertIsNone(current["items"][0]["answer"])
        self.assertEqual(self.audit_count(), 0)

    def test_corrupt_manual_review_state_basis_and_foreign_draft_provenance(self):
        state = self.question()
        answer = self.record(state, self.request(state))
        clarifications.review_answer(1, 1, state["items"][0]["id"], answer["revision"], True)
        with self.fixture.fixture.sessions() as db:
            original = deepcopy(db.get(OrderDraft, 1).extracted_data)
        for label in ("missing_review", "negative_review", "bool_basis", "legacy_basis", "foreign_draft"):
            with self.subTest(label=label), self.fixture.fixture.sessions() as db:
                draft = db.get(OrderDraft, 1)
                data = deepcopy(original)
                item = data[clarifications.LEDGER_KEY]["items"][0]
                if label == "missing_review":
                    item["review"] = None
                elif label == "negative_review":
                    item["review"]["accepted"] = False
                elif label == "bool_basis":
                    item["source_basis"] = True
                elif label == "legacy_basis":
                    item["source_basis"] = 1
                else:
                    receipt = item["answer"]
                    receipt["draft_id"] = 2
                    intent = {"request": receipt["request"], "actor_id": receipt["bound_by"],
                              "draft_id": 2, "client_id": receipt["client_id"],
                              "question_id": item["id"]}
                    receipt["intent_sha256"] = packages._digest(intent)
                    receipt["answer_sha256"] = packages._digest({
                        key: value for key, value in receipt.items() if key != "answer_sha256"})
                    item["review"]["manual_answer_sha256"] = receipt["answer_sha256"]
                draft.extracted_data = data
                db.commit()
            visible = clarifications.list_clarifications(1, 1)
            self.assertTrue(visible["items"][0]["stale"], label)
            self.assertFalse(visible["items"][0]["review_binding_valid"], label)
            self.assertFalse(any(c["source"]["kind"] == "manual_clarification_answer"
                                 for c in evidence.inspect_sources(1, 1)["inventory"]["candidates"]), label)
        with self.fixture.fixture.sessions() as db:
            db.get(OrderDraft, 1).extracted_data = original
            db.commit()

    def test_exact_retry_after_linked_original_unavailable_is_historical_stale(self):
        with self.fixture.fixture.sessions() as db:
            db.get(OrderDraft, 1).inbound_message_id = 10
            db.commit()
        state = self.question()
        request = self.request(state)
        answer = self.record(state, request)
        with self.fixture.fixture.sessions() as db:
            from app.models.inbound_message import InboundMessage
            db.get(InboundMessage, 10).raw_storage_path = str(self.fixture.fixture.root / "raw" / "missing.eml")
            db.commit()
        replay = self.record(state, request)
        self.assertEqual(replay["revision"], answer["revision"])
        self.assertTrue(replay["items"][0]["stale"])
        self.assertEqual(self.audit_count(), 1)

    def test_unsupported_question_field_and_duplicate_values_are_rejected(self):
        state = self.question(("not_a_supported_source_field",))
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.record(state, self.request(state, values=[{
                "field": "not_a_supported_source_field", "value": "known"}]))
        self.assertEqual(self.audit_count(), 0)
        with self.assertRaises(ValidationError):
            ManualClarificationAnswerIn.model_validate(self.request(state, values=[
                {"field": "temperature", "value": "+4 C"},
                {"field": "temperature", "value": "+5 C"}]))


if __name__ == "__main__":
    unittest.main()
