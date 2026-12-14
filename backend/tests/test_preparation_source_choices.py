"""Explicit source Apply, never Order/Records mutation; synthetic provenance."""
import unittest
import test_attachment_packages as fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.evidence import inspect_sources
from app.domain.preparation.source_choices import apply_source_choices
from app.models import DraftDocument, OrderDraft


class SourceChoiceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).extracted_fields = {"invoice_number": "SYN-ONE", "currency": "EUR",
                "date": "2026-10-20", "total_amount": "123.45", "_source": {"locations": [{"page": 2}], "method": "synthetic"}}
            db.commit()

    def choices(self, evidence, fields):
        return [c["candidate_id"] for c in evidence["inventory"]["candidates"] if c["field"] in fields]

    def test_explicit_apply_preserves_sections_provenance_and_is_idempotent(self):
        evidence = inspect_sources(1, 1)
        ids = self.choices(evidence, {"invoice_number", "currency", "date", "total_amount"})
        result = apply_source_choices(1, 1, ids, evidence["evidence_fingerprint"], "Sutikrinta su originalu")
        self.assertFalse(result["core_fields_changed"])
        again = apply_source_choices(1, 1, ids, evidence["evidence_fingerprint"], "Sutikrinta su originalu")
        self.assertTrue(again["idempotent"])
        with self.fixture.sessions() as db:
            data = db.get(OrderDraft, 1).extracted_data
            self.assertEqual(data["summary"]["invoice"]["total_amount"], "123.45")
            self.assertEqual(data["summary"]["invoice"]["invoice_date"], "2026-10-20")
            self.assertEqual(data["summary"]["_source_choices"]["invoice_number"]["source"]["document_id"], 1)

    def test_source_change_cannot_apply_stale_choice(self):
        evidence = inspect_sources(1, 1)
        ids = self.choices(evidence, {"invoice_number"})
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields, invoice_number="SYN-TWO")
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            apply_source_choices(1, 1, ids, evidence["evidence_fingerprint"], "Peržiūrėta")

    def test_same_candidate_after_other_source_change_requires_new_review(self):
        evidence = inspect_sources(1, 1)
        ids = self.choices(evidence, {"currency"})
        apply_source_choices(1, 1, ids, evidence["evidence_fingerprint"], "Peržiūrėta")
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.filename = "changed-context.pdf"
            doc.extracted_fields = dict(doc.extracted_fields, total_amount="999.00")
            db.commit()
        current = inspect_sources(1, 1)
        self.assertEqual(ids, self.choices(current, {"currency"}))
        self.assertNotEqual(evidence["input_context_fingerprint"], current["input_context_fingerprint"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            apply_source_choices(1, 1, ids, evidence["evidence_fingerprint"], "Peržiūrėta")
        self.assertFalse(apply_source_choices(1, 1, ids, current["evidence_fingerprint"], "Peržiūrėta")["idempotent"])

    def test_apply_revokes_previously_approved_package(self):
        state, _, path = self.fixture.prepare()
        packages.approve_attachment_package(1, 1, state["fingerprint"])
        evidence = inspect_sources(1, 1)
        apply_source_choices(1, 1, self.choices(evidence, {"invoice_number"}), evidence["evidence_fingerprint"], "Sutikrinta")
        self.assertEqual(packages.get_attachment_plan(1, 1)["state"], "stale")
        self.assertTrue(path.exists())

    def test_inexact_money_value_and_other_client_are_rejected(self):
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields, total_amount="123.456")
            db.commit()
        evidence = inspect_sources(1, 1)
        ids = self.choices(evidence, {"total_amount"})
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            apply_source_choices(1, 1, ids, evidence["evidence_fingerprint"], "Peržiūrėta")
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            apply_source_choices(1, 2, ids, evidence["evidence_fingerprint"], "Peržiūrėta")


if __name__ == "__main__":
    unittest.main()
