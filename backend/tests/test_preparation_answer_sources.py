"""Synthetic reviewed-reply candidates; no mail, customs or Order writes."""

import unittest
from unittest.mock import patch

import test_attachment_packages as fixtures

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import clarifications
from app.domain.preparation.evidence import inspect_sources
from app.domain.preparation.source_choices import apply_source_choices
from app.models.inbound_message import InboundMessage
from app.models.order_draft import OrderDraft


class ReviewedAnswerSourceTests(unittest.TestCase):
    def test_reviewed_invoice_reply_can_feed_summary_and_canonical_proposal(self):
        from app.domain.preparation.declaration_proposal import build_declaration_proposal
        self.reply_path.write_bytes(b"Content-Type: text/plain; charset=utf-8\n\nTotal amount: 123.45 EUR\n")
        state = clarifications.list_clarifications(1, 1)
        question = clarifications.create_clarification(1, 1, ["total_amount", "currency"],
            "Please confirm the amount and currency.", state["source_fingerprint"])
        answer = clarifications.record_answer(1, 1, question["items"][0]["id"],
            "Total amount: 123.45 EUR", 20, question["revision"])
        clarifications.review_answer(1, 1, question["items"][0]["id"], answer["revision"], True)
        evidence, candidates = self.reply_candidates()
        self.assertEqual({c["field"] for c in candidates}, {"currency", "total_amount"})
        apply_source_choices(1, 1, [c["candidate_id"] for c in candidates],
                             evidence["evidence_fingerprint"], "Reply reviewed")
        current = inspect_sources(1, 1)
        result = build_declaration_proposal(1, 1, ["currency", "total_amount"], current["evidence_fingerprint"], True)
        values = {node["tag"]: node["text"] for node in result["declaration"]["children"] if not node["children"]}
        self.assertEqual(values["totalAmountInvoiced"], "123.45")
        self.assertEqual(values["invoiceCurrency"], "EUR")
        self.assertFalse(result["record_created"])

    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.enterContext(patch.object(clarifications, "get_imap_storage_dir", lambda: self.fixture.root))
        self.reply_path = self.fixture.root / "raw" / "synthetic-answer.eml"
        self.reply_path.parent.mkdir(parents=True)
        self.reply_path.write_bytes(
            b"From: synthetic@example.invalid\nContent-Type: text/plain; charset=utf-8\n\n"
            b"Temperature: +4 C\nPermit reference: SYN-PERMIT-1\n"
        )
        with self.fixture.sessions() as db:
            db.add(InboundMessage(id=20, provider="test", provider_message_id="synthetic-answer-20",
                from_email="synthetic@example.invalid", client_id=1,
                raw_storage_path=str(self.reply_path), status="new"))
            db.commit()

    def question(self):
        state = clarifications.list_clarifications(1, 1)
        return clarifications.create_clarification(1, 1, ["temperature"],
            "What is the temperature?", state["source_fingerprint"])

    def answered(self):
        question = self.question()
        return clarifications.record_answer(1, 1, question["items"][0]["id"],
            "Temperature: +4 C\nPermit reference: SYN-PERMIT-1", 20, question["revision"])

    def reviewed(self, accept=True):
        answered = self.answered()
        return clarifications.review_answer(1, 1, answered["items"][0]["id"],
                                            answered["revision"], accept)

    def reply_candidates(self):
        evidence = inspect_sources(1, 1)
        return evidence, [candidate for candidate in evidence["inventory"]["candidates"]
                          if candidate["source"]["kind"] == "clarification_answer"]

    def reviewed_excerpt(self, body: str, excerpt: str):
        self.reply_path.write_bytes(("From: synthetic@example.invalid\n"
            "Content-Type: text/plain; charset=utf-8\n\n" + body).encode())
        question = self.question()
        answered = clarifications.record_answer(1, 1, question["items"][0]["id"],
                                                excerpt, 20, question["revision"])
        clarifications.review_answer(1, 1, question["items"][0]["id"], answered["revision"], True)
        return self.reply_candidates()[1]

    def test_only_reviewed_declared_label_becomes_candidate_with_exact_binding(self):
        self.assertEqual(self.reply_candidates()[1], [])
        question = self.question()
        self.assertEqual(self.reply_candidates()[1], [])
        answer = clarifications.record_answer(1, 1, question["items"][0]["id"],
            "Temperature: +4 C\nPermit reference: SYN-PERMIT-1", 20, question["revision"])
        self.assertEqual(self.reply_candidates()[1], [])
        clarifications.review_answer(1, 1, question["items"][0]["id"], answer["revision"], True)
        evidence, candidates = self.reply_candidates()
        self.assertEqual([(item["field"], item["value"]) for item in candidates],
                         [("temperature", "+4 C")])
        source = candidates[0]["source"]
        self.assertEqual(source["question_id"], question["items"][0]["id"])
        self.assertEqual(source["inbound_message_id"], 20)
        self.assertEqual(len(source["raw_eml_sha256"]), 64)
        self.assertEqual(source["ledger_revision"], 3)
        self.assertEqual(len(candidates[0]["candidate_id"]), 64)
        self.assertEqual(evidence["clarification_source_fingerprint"],
                         clarifications.list_clarifications(1, 1)["source_fingerprint"])

    def test_reviewed_unlabelled_prose_does_not_guess_a_field(self):
        self.reply_path.write_bytes(
            b"From: synthetic@example.invalid\nContent-Type: text/plain; charset=utf-8\n\n"
            b"The required temperature is +4 C.\n"
        )
        question = self.question()
        answered = clarifications.record_answer(1, 1, question["items"][0]["id"],
            "The required temperature is +4 C.", 20, question["revision"])
        clarifications.review_answer(1, 1, question["items"][0]["id"], answered["revision"], True)
        self.assertEqual(self.reply_candidates()[1], [])

    def test_quoted_line_excerpt_without_quote_prefix_is_not_promoted(self):
        candidates = self.reviewed_excerpt("No, use the new value.\n> Temperature: +4 C\n",
                                           "Temperature: +4 C")
        self.assertEqual(candidates, [])

    def test_full_line_after_cited_history_boundary_is_not_promoted(self):
        candidates = self.reviewed_excerpt("Current answer has no temperature.\n"
            "From: previous sender\nTemperature: +4 C\n", "Temperature: +4 C")
        self.assertEqual(candidates, [])

    def test_duplicate_excerpt_is_ambiguous_and_not_promoted(self):
        candidates = self.reviewed_excerpt("Temperature: +4 C\nOther text\n"
            "Temperature: +4 C\n", "Temperature: +4 C")
        self.assertEqual(candidates, [])

    def test_midline_excerpt_is_not_promoted(self):
        candidates = self.reviewed_excerpt("  Temperature: +4 C\n",
                                           "Temperature: +4 C")
        self.assertEqual(candidates, [])

    def test_unique_complete_current_line_retains_original_line_number(self):
        candidates = self.reviewed_excerpt("Please use this value.\nTemperature: +4 C\n",
                                           "Temperature: +4 C")
        self.assertEqual([(item["field"], item["value"], item["source"]["line"])
                          for item in candidates], [("temperature", "+4 C", 2)])

    def test_rejected_changed_or_foreign_source_cannot_be_applied(self):
        self.reviewed(False)
        self.assertEqual(self.reply_candidates()[1], [])
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            inspect_sources(1, 2)

        # Replacing a rejected answer keeps its history. A reviewed replacement
        # is withdrawn when the exact source bytes or its tenant changes.
        state = clarifications.list_clarifications(1, 1)
        item = state["items"][0]
        rebound = clarifications.record_answer(1, 1, item["id"],
            "Temperature: +4 C", 20, state["revision"])
        clarifications.review_answer(1, 1, item["id"], rebound["revision"], True)
        evidence, candidates = self.reply_candidates()
        self.assertEqual(len(candidates), 1)
        self.reply_path.write_bytes(self.reply_path.read_bytes() + b"\nChanged")
        self.assertEqual(self.reply_candidates()[1], [])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            apply_source_choices(1, 1, [candidates[0]["candidate_id"]],
                                 evidence["evidence_fingerprint"], "Reviewed reply")
        with self.fixture.sessions() as db:
            db.get(InboundMessage, 20).client_id = 2
            db.commit()
        self.assertEqual(self.reply_candidates()[1], [])

    def test_reviewed_fields_are_bound_to_reviewed_answer(self):
        self.reviewed(True)
        self.assertEqual(len(self.reply_candidates()[1]), 1)
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = dict(draft.extracted_data)
            ledger = dict(data[clarifications.LEDGER_KEY])
            item = dict(ledger["items"][0], fields=["temperature", "permit_reference"])
            ledger["items"] = [item]
            data[clarifications.LEDGER_KEY] = ledger
            draft.extracted_data = data
            db.commit()
        state = clarifications.list_clarifications(1, 1)
        self.assertFalse(state["items"][0]["review_binding_valid"])
        self.assertEqual(self.reply_candidates()[1], [])

    def test_conflict_with_original_email_is_preserved_and_apply_is_explicit(self):
        original = self.fixture.root / "raw" / "synthetic-original.eml"
        original.write_bytes(b"From: synthetic@example.invalid\nContent-Type: text/plain; charset=utf-8\n\n"
                             b"Temperature: +2 C\n")
        with self.fixture.sessions() as db:
            db.add(InboundMessage(id=21, provider="test", provider_message_id="synthetic-original-21",
                from_email="synthetic@example.invalid", client_id=1,
                raw_storage_path=str(original), status="new"))
            draft = db.get(OrderDraft, 1)
            draft.inbound_message_id = 21
            db.commit()
        self.reviewed(True)
        evidence, candidates = self.reply_candidates()
        self.assertEqual(len(candidates), 1)
        self.assertIn("temperature", [entry["field"] for entry in evidence["inventory"]["conflicts"]])
        with self.fixture.sessions() as db:
            self.assertNotIn("instructions", db.get(OrderDraft, 1).extracted_data["summary"])
        applied = apply_source_choices(1, 1, [candidates[0]["candidate_id"]],
                                       evidence["evidence_fingerprint"], "Reviewed reply")
        self.assertFalse(applied["idempotent"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(OrderDraft, 1).extracted_data["summary"]["instructions"]["temperature"], "+4 C")
        # v2 binds source inputs, not the resulting summary. The candidate stays
        # available, but the full evidence fingerprint changes with that summary.
        after, current = self.reply_candidates()
        self.assertEqual(current[0]["candidate_id"], candidates[0]["candidate_id"])
        self.assertNotEqual(after["evidence_fingerprint"], evidence["evidence_fingerprint"])
        self.assertTrue(apply_source_choices(1, 1, [candidates[0]["candidate_id"]],
                         evidence["evidence_fingerprint"], "Reviewed reply")["idempotent"])

    def test_changed_linked_original_eml_withdraws_reviewed_reply_candidate(self):
        original = self.fixture.root / "raw" / "synthetic-original.eml"
        original.write_bytes(b"From: synthetic@example.invalid\nContent-Type: text/plain; charset=utf-8\n\n"
                             b"Vehicle: SYN-TRUCK-1\n")
        with self.fixture.sessions() as db:
            db.add(InboundMessage(id=21, provider="test", provider_message_id="synthetic-original-21",
                from_email="synthetic@example.invalid", client_id=1,
                raw_storage_path=str(original), status="new"))
            db.get(OrderDraft, 1).inbound_message_id = 21
            db.commit()
        self.reviewed(True)
        before, candidates = self.reply_candidates()
        self.assertEqual(len(candidates), 1)
        original.write_bytes(original.read_bytes() + b"\nChanged")
        state = clarifications.list_clarifications(1, 1)
        self.assertTrue(state["items"][0]["stale"])
        self.assertEqual(self.reply_candidates()[1], [])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            apply_source_choices(1, 1, [candidates[0]["candidate_id"]],
                                 before["evidence_fingerprint"], "Reviewed reply")


if __name__ == "__main__":
    unittest.main()
