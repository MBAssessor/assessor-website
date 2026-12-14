"""Synthetic, read-only invoice grouping observations; never a declaration plan."""

import unittest

from sqlalchemy import select

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.grouping_proposal import inspect_grouping_proposal
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest
import test_attachment_packages as fixture_module


class PreparationGroupingTests(unittest.TestCase):
    def setUp(self):
        # Reuse the existing synthetic CLEAN/TEMP, tenant and optional guarded PG
        # fixture without inheriting its unrelated package test methods.
        self.fixture = fixture_module.AttachmentPackageTests("test_mixed_six_page_original_references_and_idempotent_prepare")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def document(self, identity, code, fields, *, content=None, filename=None, scan="CLEAN", owner=1):
        if identity != 1:
            self.fixture.add_document(identity, content if content is not None else
                                      f"synthetic-{identity}".encode(), filename or f"document-{identity}.pdf",
                                      scan=scan, client=owner)
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, identity)
            doc.doc_code = code
            doc.filename = filename or f"document-{identity}.pdf"
            doc.extracted_fields = {**fields, "_source": {"locations": [{"page": 1}], "method": "synthetic"}}
            db.commit()

    def test_two_invoices_and_unassigned_packing_cmr(self):
        self.document(1, "INV", {"invoice_number": "SYN-INV-A", "date": "2026-10-20",
                                  "currency": "EUR", "total_amount": "10.00", "seller": "Synthetic Seller"},
                      filename="invoice-A.pdf")
        self.document(2, "INV", {"invoice_number": "SYN-INV-B", "currency": "EUR",
                                  "total_amount": "20.00", "buyer": "Synthetic Buyer"}, filename="invoice-B.pdf")
        self.document(3, "PACKING", {"package_count": 2, "invoice_number": "SYN-INV-A"}, filename="packing-A.pdf")
        self.document(4, "PACKING", {"package_count": 3}, filename="packing-B.pdf")
        self.document(5, "CMR", {"transport_doc_number": "SYN-CMR"}, filename="cmr.pdf")
        result = inspect_grouping_proposal(1, 1)
        self.assertEqual([(g["document_id"], g["identity_value"]) for g in result["groups"]],
                         [(1, "SYN-INV-A"), (2, "SYN-INV-B")])
        self.assertEqual({d["document_id"] for d in result["unassigned_documents"]}, {3, 4, 5})
        self.assertEqual({d["reason"] for d in result["unassigned_documents"]}, {"no_explicit_membership"})
        self.assertEqual(result["groups"][0]["observations"][0]["source"]["kind"], "document")
        self.assertTrue(all(item["candidate_id"] for g in result["groups"] for item in g["observations"]))
        self.assertEqual(result["state"], "proposal_requires_review")
        self.assertFalse(result["complete"] or result["confirmed"] or result["ready_for_submission"])
        self.assertNotIn("total", result)

    def test_same_number_conflicting_headers_and_different_currency_stay_separate(self):
        self.document(1, "INV", {"invoice_number": "SYN-INV-A", "total_amount": "10.00", "currency": "EUR"})
        self.document(2, "INV", {"invoice_number": "SYN-INV-A", "total_amount": "20.00", "currency": "USD"})
        result = inspect_grouping_proposal(1, 1)
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual({g["document_id"] for g in result["groups"]}, {1, 2})
        self.assertIn("same_number_multiple_sources", result["issues"])
        self.assertIn("conflicting_header_values", result["issues"])
        self.assertIn("different_currencies_require_review", result["issues"])
        self.assertTrue(all("same_number_multiple_sources" in g["issues"] for g in result["groups"]))

    def test_identical_verified_bytes_and_combined_other_file(self):
        self.document(1, "INV", {"invoice_number": "SYN-DUP"}, filename="first.pdf")
        self.document(2, "INV", {"invoice_number": "SYN-DUP"},
                      content=fixture_module.pdf_bytes(), filename="second.pdf")
        self.document(3, "OTHER", {"invoice_number": "SYN-INV", "proforma_number": "SYN-PF",
                                    "currency": "EUR"}, filename="combined.pdf")
        result = inspect_grouping_proposal(1, 1)
        self.assertEqual(len(result["groups"]), 4)
        self.assertIn("possible_duplicate_bytes", result["issues"])
        self.assertIn("multiple_invoice_identities_in_one_file", result["issues"])
        self.assertIn("logical_document_boundaries_unverified", result["issues"])
        combined = [g for g in result["groups"] if g["document_id"] == 3]
        self.assertEqual({g["identity_field"] for g in combined}, {"invoice_number", "proforma_number"})
        self.assertTrue(all("logical_document_boundaries_unverified" in g["issues"] for g in combined))

    def test_missing_identity_temp_changed_bytes_and_foreign_receipt_never_expose_fields(self):
        self.document(1, "INV", {"currency": "EUR"})
        self.document(2, "INV", {"invoice_number": "SYN-SECRET-TEMP"}, scan="TEMP")
        self.document(3, "INV", {"invoice_number": "SYN-SECRET-CHANGED"})
        self.document(4, "INV", {"invoice_number": "SYN-SECRET-OTHER"}, owner=2)
        with self.fixture.sessions() as db:
            path = db.scalar(select(DocumentIngest.storage_path).where(DocumentIngest.draft_document_id == 3))
        from pathlib import Path
        Path(path).write_bytes(b"changed synthetic bytes")
        result = inspect_grouping_proposal(1, 1)
        self.assertEqual(result["groups"], [])
        reasons = {d["document_id"]: d["reason"] for d in result["unassigned_documents"]}
        self.assertEqual(reasons, {1: "invoice_identity_missing", 2: "source_unavailable",
                                   3: "source_unavailable", 4: "source_unavailable"})
        self.assertNotIn("SYN-SECRET", str(result))
        self.assertIn("source_unavailable", result["issues"])

    def test_non_string_and_invalid_identities_do_not_create_groups(self):
        self.document(1, "INV", {"invoice_number": True})
        self.document(2, "PROFORMA", {"proforma_number": 12345})
        self.document(3, "INV", {"invoice_number": "???"})
        self.document(4, "INV", {"invoice_number": {"untrusted": "value"}})
        result = inspect_grouping_proposal(1, 1)
        self.assertEqual(result["groups"], [])
        reasons = {item["document_id"]: item["reason"] for item in result["unassigned_documents"]}
        self.assertEqual(reasons, {1: "invoice_identity_unverified", 2: "invoice_identity_unverified",
                                   3: "invoice_identity_unverified", 4: "invoice_identity_missing"})
        self.assertIn("invoice_identity_unverified", result["issues"])

    def test_thirty_documents_with_both_identities_never_exceed_sixty_observations(self):
        for identity in range(1, 31):
            self.document(identity, "OTHER", {"invoice_number": f"SYN-INV-{identity}",
                                              "proforma_number": f"SYN-PF-{identity}"})
        result = inspect_grouping_proposal(1, 1)
        self.assertEqual(len(result["groups"]), 60)
        self.assertFalse(result["complete"])
        self.assertIn("logical_document_boundaries_unverified", result["issues"])

    def test_idempotent_read_only_fingerprint_drift_and_tenant_gate(self):
        self.document(1, "INV", {"invoice_number": "SYN-A"})
        with self.fixture.sessions() as db:
            before = dict(db.get(OrderDraft, 1).extracted_data)
        first = inspect_grouping_proposal(1, 1)
        self.assertEqual(first, inspect_grouping_proposal(1, 1))
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(OrderDraft, 1).extracted_data, before)
            self.assertEqual(len(list(db.scalars(select(DocumentIngest)))), 1)
        self.document(1, "INV", {"invoice_number": "SYN-B"})
        second = inspect_grouping_proposal(1, 1)
        self.assertNotEqual(first["evidence_fingerprint"], second["evidence_fingerprint"])
        self.assertEqual(second["groups"][0]["identity_value"], "SYN-B")
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            inspect_grouping_proposal(1, 2)


if __name__ == "__main__":
    unittest.main()
