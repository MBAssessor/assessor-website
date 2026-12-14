"""Frozen review artifacts bind structured invoice source evidence as well as bytes."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

from sqlalchemy import select, text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import review_artifact
from app.domain.preparation.review_artifact import build_review_artifact, get_review_artifact
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest
from test_document_pipeline import xlsx_bytes
from test_preparation_invoice_lines import rows
import test_preparation_review_artifact as review_fixtures


class PreparationArtifactSourceBindingTests(unittest.TestCase):
    def setUp(self):
        self.base = review_fixtures.PreparationReviewArtifactTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fixture = self.base.fixture
        self.fixture.add_document(2, xlsx_bytes(), filename="synthetic-invoice.xlsx")
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 2).doc_code = "INV"
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == 2))
            job.extraction = {"method": "xlsx_cells", "text": "Synthetic invoice extraction",
                              "structured_rows": rows(), "structured_rows_limited": False}
            db.commit()
        selection = self.fixture.selection()
        selection["references"][1]["files"] = [{"document_id": 2, "pages": []}]
        self.plan = packages.save_attachment_plan(1, 1, selection, self.base.plan["fingerprint"])
        packages.build_declaration_attachment_package(1, 1)
        packages.approve_attachment_package(1, 1, self.plan["fingerprint"])

    def build(self):
        with self.fixture.sessions() as db:
            source = db.get(OrderDraft, 1).extracted_data["_attachment_plan"]["source_fingerprint"]
        return build_review_artifact(1, 1, 11, 12, "declarant", source)

    def pointer(self):
        with self.fixture.sessions() as db:
            value = deepcopy(db.get(OrderDraft, 1).extracted_data.get("_preparation_review_artifact"))
            audits = db.execute(text("SELECT COUNT(*) FROM audit_log WHERE "
                                     "event_type='preparation.declaration_review_artifact_prepared'")).scalar_one()
        return value, audits

    def mutate_extraction(self, change):
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == 2))
            artifact = deepcopy(job.extraction)
            change(artifact)
            job.extraction = artifact
            db.commit()

    def test_stable_invoice_binding_replays_one_full_xsd_artifact(self):
        first = self.build()
        binding = first["binding"]
        self.assertEqual(binding["source_evidence_binding_version"], "1")
        self.assertEqual(len(binding["source_evidence_fingerprint"]), 64)
        self.assertEqual(len(binding["line_evidence_fingerprint"]), 64)
        self.assertTrue(first["xsd_validation"]["checked"])
        self.assertTrue(first["xsd_validation"]["valid"])
        pointer, audits = self.pointer()
        self.assertEqual(self.build(), first)
        self.assertEqual(get_review_artifact(1, 1), first)
        self.assertEqual(self.pointer(), (pointer, audits))
        self.assertFalse(first["ready_for_submission"] or first["handoff_available"])

    def test_artifact_only_invoice_row_change_stales_prior_pointer_without_original_change(self):
        first = self.build()
        pointer, audits = self.pointer()
        path = packages._safe_folder(1) / pointer["filename"]
        old_bytes = path.read_bytes()
        with self.fixture.sessions() as db:
            original_sha = db.get(DraftDocument, 2).sha256
            original_fields = deepcopy(db.get(DraftDocument, 2).extracted_fields)
        self.mutate_extraction(lambda artifact: artifact["structured_rows"][1]["cells"][0].update(
            text="Changed synthetic goods A"))
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            get_review_artifact(1, 1)
        self.assertEqual(self.pointer(), (pointer, audits))
        self.assertEqual(path.read_bytes(), old_bytes)
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 2)
            self.assertEqual((doc.sha256, doc.extracted_fields), (original_sha, original_fields))
        rebuilt = self.build()
        self.assertEqual(rebuilt["binding"]["source_evidence_fingerprint"],
                         first["binding"]["source_evidence_fingerprint"])
        self.assertNotEqual(rebuilt["binding"]["line_evidence_fingerprint"],
                            first["binding"]["line_evidence_fingerprint"])

    def test_unselected_valid_invoice_row_change_also_stales(self):
        self.build()
        pointer, audits = self.pointer()
        self.mutate_extraction(lambda artifact: artifact["structured_rows"][2]["cells"][0].update(
            text="Changed unselected synthetic goods B"))
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            get_review_artifact(1, 1)
        self.assertEqual(self.pointer(), (pointer, audits))

    def test_extraction_change_during_generator_rejects_without_pointer_or_new_file(self):
        before_pointer, before_audits = self.pointer()
        folder = packages._safe_folder(1)
        before_files = set(folder.glob("declaration-review-*.json"))
        original = review_artifact.build_ie515_export

        def drift_during_generation(*args, **kwargs):
            built = original(*args, **kwargs)
            self.mutate_extraction(lambda artifact: artifact["structured_rows"][1]["cells"][0].update(
                text="Changed during generator"))
            return built

        with patch.object(review_artifact, "build_ie515_export", side_effect=drift_during_generation):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.build()
        self.assertEqual(self.pointer(), (before_pointer, before_audits))
        self.assertEqual(set(folder.glob("declaration-review-*.json")), before_files)

    def test_structured_evidence_unavailable_or_job_status_change_rejects(self):
        self.build()
        pointer, audits = self.pointer()
        self.mutate_extraction(lambda artifact: artifact.update(method="invalid_method"))
        with self.assertRaises(packages.DeclarationAttachmentError):
            get_review_artifact(1, 1)
        self.assertEqual(self.pointer(), (pointer, audits))
        self.mutate_extraction(lambda artifact: artifact.update(method="xlsx_cells"))
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == 2))
            job.work_status = "FAILED"
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentError):
            get_review_artifact(1, 1)
        self.assertEqual(self.pointer(), (pointer, audits))

    def test_legacy_binding_without_source_keys_is_stale_and_preserved(self):
        artifact = self.build()
        binding = {key: value for key, value in artifact["binding"].items()
                   if key not in {"source_evidence_binding_version", "source_evidence_fingerprint",
                                  "line_evidence_fingerprint"}}
        fingerprint = packages._digest(binding)
        legacy = deepcopy(artifact)
        legacy["binding"] = binding
        legacy["binding_fingerprint"] = fingerprint
        content = packages._json(legacy).encode("utf-8")
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = dict(draft.extracted_data)
            pointer = dict(data["_preparation_review_artifact"])
            path = packages._safe_folder(1) / pointer["filename"]
            path.write_bytes(content)
            pointer["binding_fingerprint"] = fingerprint
            pointer["sha256"] = hashlib.sha256(content).hexdigest()
            data["_preparation_review_artifact"] = pointer
            draft.extracted_data = data
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            get_review_artifact(1, 1)
        self.assertEqual(path.read_bytes(), content)
        self.assertEqual(self.pointer()[0], pointer)

    def test_bad_inspector_fingerprint_and_failure_are_controlled(self):
        original = review_artifact.invoice_lines.inspect_invoice_lines_in_session

        def malformed(*args):
            result = original(*args)
            return dict(result, line_evidence_fingerprint="invalid")

        with patch.object(review_artifact.invoice_lines, "inspect_invoice_lines_in_session",
                          side_effect=malformed):
            with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
                self.build()
        self.assertEqual(caught.exception.errors, ["declaration_source_evidence_unavailable"])
        with patch.object(review_artifact.invoice_lines, "inspect_invoice_lines_in_session",
                          side_effect=ValueError("synthetic inspector failure")):
            with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
                self.build()
        self.assertEqual(caught.exception.errors, ["declaration_source_evidence_unavailable"])
        self.assertIsNone(self.pointer()[0])

    def test_valid_empty_structured_rows_do_not_block_artifact(self):
        self.mutate_extraction(lambda artifact: artifact.update(structured_rows=[]))
        result = self.build()
        self.assertTrue(result["xsd_validation"]["valid"])
        self.assertFalse(result["ready_for_submission"])


if __name__ == "__main__":
    unittest.main()
