"""Synthetic clarification ledger tests; no mail, delivery or real customer files."""
from pathlib import Path
import unittest
from unittest.mock import patch

import test_attachment_packages as fixtures
from sqlalchemy import select

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import clarifications
from app.models.audit_log import AuditLog
from app.models.inbound_message import InboundMessage
from app.models.order_draft import OrderDraft
from app.models.draft_document import DraftDocument


class ClarificationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.enterContext(patch.object(clarifications, "get_imap_storage_dir", lambda: self.fixture.root))
        self.body = "Synthetic client reply: temperature is +4 C; CMR ref SYN-42."
        self.eml = self.fixture.root / "raw" / "synthetic-reply.eml"
        self.eml.parent.mkdir(parents=True)
        self.eml.write_bytes(("From: synthetic@example.invalid\nTo: staff@example.invalid\n"
                              "Subject: Synthetic reply\nContent-Type: text/plain; charset=utf-8\n\n"
                              + self.body).encode())
        with self.fixture.sessions() as db:
            db.add(InboundMessage(id=10, provider="test", provider_message_id="synthetic-reply-10",
                from_email="synthetic@example.invalid", client_id=1, raw_storage_path=str(self.eml), status="new"))
            db.commit()

    def state(self):
        return clarifications.list_clarifications(1, 1)

    def created(self):
        return clarifications.create_clarification(1, 1, ["temperature"],
            "Please confirm the temperature.", self.state()["source_fingerprint"])

    def answer(self, state):
        return clarifications.record_answer(1, 1, state["items"][0]["id"],
            "temperature is +4 C", 10, state["revision"])

    def audit_count(self, event):
        with self.fixture.sessions() as db:
            return len(list(db.scalars(select(AuditLog).where(AuditLog.event_type == event))))

    def test_question_answer_review_are_idempotent_and_never_send_or_apply(self):
        start = self.state()
        self.assertEqual(start["revision"], 0)
        question = self.created()
        self.assertEqual(question["items"][0]["status"], "question_prepared")
        self.assertEqual(question["source_fingerprint"], start["source_fingerprint"])
        self.assertEqual(question, self.created())
        self.assertEqual(self.audit_count("preparation_clarification_created"), 1)
        answer = self.answer(question)
        self.assertEqual(answer, self.answer(question))
        self.assertEqual(answer["items"][0]["status"], "answer_received")
        self.assertEqual(answer["items"][0]["answer"]["binding"], "explicit_staff_selection")
        self.assertEqual(self.audit_count("preparation_clarification_answer_bound"), 1)
        reviewed = clarifications.review_answer(1, 1, question["items"][0]["id"], answer["revision"], True)
        self.assertEqual(reviewed, clarifications.review_answer(1, 1, question["items"][0]["id"], answer["revision"], True))
        self.assertEqual(reviewed["items"][0]["status"], "answer_reviewed")
        self.assertFalse(reviewed["sent"])
        self.assertFalse(reviewed["applied_to_declaration"])
        self.assertFalse(reviewed["items"][0]["review"]["applied_to_declaration"])
        self.assertEqual(self.audit_count("preparation_clarification_answer_reviewed"), 1)
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            self.assertEqual(draft.extracted_data["summary"], {"invoice": {"total_amount": "1.00"}})

    def test_unverified_or_invented_answer_and_cross_client_are_rejected(self):
        question = self.created()
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            clarifications.record_answer(1, 1, question["items"][0]["id"], "invented value", 10, question["revision"])
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            clarifications.list_clarifications(1, 2)
        with self.fixture.sessions() as db:
            db.get(InboundMessage, 10).client_id = 2
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.answer(question)
        self.assertEqual(self.audit_count("preparation_clarification_answer_bound"), 0)

    def test_source_inputs_and_revision_changes_block_mutation_without_erasure(self):
        question = self.created()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.created_wrong_fingerprint()
        answer = self.answer(question)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            clarifications.review_answer(1, 1, question["items"][0]["id"], question["revision"], True)
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = dict(draft.extracted_data, summary={"invoice": {"total_amount": "2.00"}})
            db.commit()
        visible = self.state()
        self.assertFalse(visible["items"][0]["stale"])
        self.assertEqual(visible["items"][0]["source_basis"], 2)
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields or {}, invoice_number="changed")
            db.commit()
        visible = self.state()
        self.assertTrue(visible["items"][0]["stale"])
        self.assertEqual(visible["items"][0]["effective_status"], "stale")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            clarifications.review_answer(1, 1, question["items"][0]["id"], answer["revision"], True)
        self.assertEqual(self.audit_count("preparation_clarification_answer_reviewed"), 0)

    def test_legacy_full_source_question_stays_legacy_after_summary_change(self):
        self.created()
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = dict(draft.extracted_data)
            ledger = dict(data[clarifications.LEDGER_KEY])
            item = dict(ledger["items"][0])
            item.pop("source_basis")
            docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == 1)))
            item["source_fingerprint"] = clarifications._source_fingerprint(draft, docs)
            ledger["items"] = [item]
            data[clarifications.LEDGER_KEY] = ledger
            draft.extracted_data = data
            db.commit()
        self.assertEqual(self.state()["items"][0]["effective_status"], "question_prepared")
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = dict(draft.extracted_data, summary={"invoice": {"total_amount": "2.00"}})
            db.commit()
        self.assertEqual(self.state()["items"][0]["effective_status"], "stale")

    def created_wrong_fingerprint(self):
        return clarifications.create_clarification(1, 1, ["temperature"], "Another question", "0" * 64)

    def test_raw_eml_tamper_and_unsafe_path_invalidate_bound_answer(self):
        question = self.created()
        answer = self.answer(question)
        self.eml.write_bytes(self.eml.read_bytes() + b"\nchanged")
        visible = self.state()
        self.assertFalse(visible["items"][0]["answer_source_valid"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            clarifications.review_answer(1, 1, question["items"][0]["id"], answer["revision"], True)
        with self.fixture.sessions() as db:
            db.get(InboundMessage, 10).raw_storage_path = str(Path(__file__).resolve())
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            with self.fixture.sessions() as db:
                clarifications.read_inbound_body(db, 10, 1)

    def test_answer_reader_returns_verified_body_and_rejects_oversize(self):
        with self.fixture.sessions() as db:
            source = clarifications.read_inbound_body(db, 10, 1)
        self.assertEqual(source["body_text"], self.body)
        self.assertEqual(len(source["raw_sha256"]), 64)
        self.eml.write_bytes(self.eml.read_bytes() + b"x" * clarifications.MAX_EML_BYTES)
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            with self.fixture.sessions() as db:
                clarifications.read_inbound_body(db, 10, 1)

    def test_rejected_answer_can_be_replaced_with_new_evidence_without_losing_history(self):
        question = self.created()
        answer = self.answer(question)
        rejected = clarifications.review_answer(1, 1, question["items"][0]["id"], answer["revision"], False)
        self.assertEqual(rejected["items"][0]["status"], "answer_rejected")
        newer = self.fixture.root / "raw" / "synthetic-correction.eml"
        newer.write_bytes(b"From: synthetic@example.invalid\nContent-Type: text/plain; charset=utf-8\n\n"
                          b"Correction: temperature is +5 C.")
        with self.fixture.sessions() as db:
            db.add(InboundMessage(id=11, provider="test", provider_message_id="synthetic-reply-11",
                from_email="synthetic@example.invalid", client_id=1, raw_storage_path=str(newer), status="new"))
            db.commit()
        replaced = clarifications.record_answer(1, 1, question["items"][0]["id"],
            "temperature is +5 C", 11, rejected["revision"])
        self.assertEqual(replaced["items"][0]["status"], "answer_received")
        self.assertEqual(replaced["items"][0]["answer_history"][0]["answer"]["inbound_message_id"], 10)
        self.assertFalse(replaced["items"][0]["answer_history"][0]["review"]["accepted"])


if __name__ == "__main__":
    unittest.main()
