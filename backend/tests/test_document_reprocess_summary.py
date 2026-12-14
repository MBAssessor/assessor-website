"""Explicit OCR refresh publishes evidence without rebuilding staff summaries."""
from copy import deepcopy
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

import test_document_pipeline as fixtures
from sqlalchemy import select
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest
from app.services import document_pipeline as pipeline
from app.domain.drafts import service


MARKER = "_reprocess_preserve_summary_v1"


class ReprocessSummaryTests(unittest.TestCase):
    setUp = fixtures.PipelineTests.setUp
    worker = fixtures.PipelineTests.worker
    upload_draft = fixtures.PipelineTests.upload_draft

    def artifact(self, *_args):
        return {"text": fixtures.TEXT.replace("SYN-2026-001", "OCR-REFRESH-002"),
                "method": "synthetic_refresh", "locations": [], "warnings": []}

    def prepare(self):
        draft_id, doc_id = self.upload_draft()
        self.assertTrue(self.worker(extractor=lambda *_: {**self.artifact(), "text": fixtures.TEXT}))
        payload = {"summary": {"invoice": {"invoice_number": "STAFF-DECISION"},
                               "staff_note": "Keep exact staff choice", "document_register": {
                                   "scope": "document_register_human_decisions", "revision": 2}},
                   "_document_register_v1": {"events": [{"sequence": 1}]},
                   "_document_attachment_jobs_v1": {"jobs": [{"job_id": "historical"}]},
                   "_document_register_goods_v1": {"events": [{"sequence": 2}]}}
        with self.sessions() as db:
            db.get(OrderDraft, draft_id).extracted_data = deepcopy(payload)
            db.commit()
        return draft_id, doc_id, payload

    def queue(self, doc_id):
        with self.sessions() as db:
            old = deepcopy(db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == doc_id)).extraction)
            job = pipeline.request_reprocess(db, db.get(DraftDocument, doc_id))
            self.assertEqual(job.extraction, {**(old or {}), MARKER: True})
            self.assertEqual(db.get(DraftDocument, doc_id).status, "pending")
            self.assertNotIn("_source", db.get(DraftDocument, doc_id).extracted_fields)
            db.commit()

    def assert_preserved(self, draft_id, expected):
        with self.sessions() as db:
            self.assertEqual(db.get(OrderDraft, draft_id).extracted_data, expected)

    def test_refresh_publishes_new_evidence_and_preserves_exact_summary_and_ledgers(self):
        draft_id, doc_id, payload = self.prepare()
        self.queue(doc_id)
        self.assert_preserved(draft_id, payload)
        with patch.object(service, "_build_draft_summary") as build:
            self.assertTrue(self.worker(extractor=self.artifact))
            build.assert_not_called()
        self.assert_preserved(draft_id, payload)
        with self.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            doc = db.get(DraftDocument, doc_id)
            self.assertEqual((job.scan_status, job.work_status), ("CLEAN", "COMPLETE"))
            self.assertTrue(job.extraction[MARKER])
            self.assertEqual(doc.extracted_fields["invoice_number"], "OCR-REFRESH-002")
            self.assertEqual(doc.extracted_fields["_source"]["method"], "synthetic_refresh")
            self.assertEqual(doc.sha256, job.sha256)
            self.assertEqual(pipeline.verified_bytes(job), fixtures.docx_bytes())

    def test_first_ingest_still_builds_and_extractor_cannot_set_internal_marker(self):
        draft_id, _ = self.upload_draft()
        artifact = self.artifact()
        artifact[MARKER] = True
        with patch.object(service, "_build_draft_summary", wraps=service._build_draft_summary) as build:
            self.worker(extractor=lambda *_: artifact)
            build.assert_called_once()
        with self.sessions() as db:
            self.assertNotIn(MARKER, db.scalar(select(DocumentIngest)).extraction)
            self.assertEqual(db.get(OrderDraft, draft_id).extracted_data["summary"]["invoice"]["invoice_number"],
                             "OCR-REFRESH-002")

    def test_initial_mail_attachments_each_update_summary(self):
        with patch.object(service, "_build_draft_summary", wraps=service._build_draft_summary) as build:
            fixtures.PipelineTests.test_mail_attachments_share_review_without_auto_order(self)
            self.assertEqual(build.call_count, 2)
        with self.sessions() as db:
            for job in db.scalars(select(DocumentIngest)):
                self.assertNotIn(MARKER, job.extraction)

    def test_refresh_without_summary_can_build_first_summary(self):
        for existing in (None, {}):
            with self.subTest(existing=existing):
                draft_id, doc_id, payload = self.prepare()
                with self.sessions() as db:
                    payload["summary"] = existing
                    db.get(OrderDraft, draft_id).extracted_data = deepcopy(payload)
                    db.commit()
                self.queue(doc_id)
                with patch.object(service, "_build_draft_summary", wraps=service._build_draft_summary) as build:
                    self.worker(extractor=self.artifact)
                    build.assert_called_once()
                with self.sessions() as db:
                    actual = db.get(OrderDraft, draft_id).extracted_data
                    self.assertEqual(actual["summary"]["invoice"]["invoice_number"], "OCR-REFRESH-002")
                    self.assertEqual({k: v for k, v in actual.items() if k != "summary"},
                                     {k: v for k, v in payload.items() if k != "summary"})

    def test_staff_summary_committed_after_publish_wins_over_missing_summary_build(self):
        draft_id, doc_id, payload = self.prepare()
        with self.sessions() as db:
            db.get(OrderDraft, draft_id).extracted_data = {**payload, "summary": None}
            db.commit()
        self.queue(doc_id)
        original_log = pipeline.log_event_system
        def logged(db, event_type, **kwargs):
            original_log(db, event_type, **kwargs)
            if event_type == "document.processing_completed":
                with self.sessions() as staff:
                    staff.get(OrderDraft, draft_id).extracted_data = deepcopy(payload)
                    staff.commit()
        with patch.object(pipeline, "log_event_system", side_effect=logged), \
             patch.object(service, "_build_draft_summary") as build:
            self.worker(extractor=self.artifact)
            build.assert_not_called()
        self.assert_preserved(draft_id, payload)

    def test_failed_scan_and_extraction_retry_preserve_summary_and_marker(self):
        for mode in ("scan", "extraction"):
            with self.subTest(mode=mode):
                draft_id, doc_id, payload = self.prepare()
                self.queue(doc_id)
                def fail(*_args):
                    raise ValueError("synthetic_failure")
                with patch.object(service, "_build_draft_summary") as build:
                    self.worker(status="FAILED" if mode == "scan" else "CLEAN",
                                extractor=fail if mode == "extraction" else self.artifact)
                    build.assert_not_called()
                self.assert_preserved(draft_id, payload)
                with self.sessions() as db:
                    job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == doc_id))
                    self.assertIn(job.work_status, {"BLOCKED", "FAILED"})
                    self.assertTrue(job.extraction[MARKER])
                    pipeline.request_reprocess(db, db.get(DraftDocument, doc_id))
                    db.commit()
                self.worker(extractor=self.artifact)
                self.assert_preserved(draft_id, payload)

    def test_legacy_reprocess_new_job_preserves_summary(self):
        draft_id, doc_id, payload = self.prepare()
        with self.sessions() as db:
            db.delete(db.scalar(select(DocumentIngest)))
            db.commit()
            job = pipeline.request_reprocess(db, db.get(DraftDocument, doc_id))
            self.assertEqual(job.extraction, {MARKER: True})
            db.commit()
        self.worker(extractor=self.artifact)
        self.assert_preserved(draft_id, payload)

    def test_expired_claim_keeps_marker_for_explicit_retry(self):
        draft_id, doc_id, payload = self.prepare()
        self.queue(doc_id)
        with self.sessions() as db:
            job_id, _ = pipeline._claim(db)
            job = db.get(DocumentIngest, job_id)
            job.lease_until = datetime.utcnow() - timedelta(seconds=1)
            db.commit()
        self.assertFalse(self.worker(extractor=self.artifact))
        self.assert_preserved(draft_id, payload)
        with self.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            self.assertEqual(job.error_code, "worker_lease_expired")
            self.assertTrue(job.extraction[MARKER])
        self.queue(doc_id)
        self.worker(extractor=self.artifact)
        self.assert_preserved(draft_id, payload)


if __name__ == "__main__":
    unittest.main()
