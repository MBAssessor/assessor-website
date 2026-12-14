"""Synthetic retained originals; scan/extraction state is fixture data, not OCR QA."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import event, select
import test_attachment_packages as fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_sources as sources
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest


class DescriptionSourceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.artifact = {'method': 'pdf_text_and_local_ocr', 'text': 'Prefix Pump A123 suffix',
                         'warnings': [], 'locations': [{'page': 2}]}
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.extraction = deepcopy(self.artifact)
            self.path = job.storage_path
            self.request = {'document_id': 1, 'expected_original_sha256': job.sha256,
                'expected_extraction_sha256': sources.artifact_digest(self.artifact),
                'start': 7, 'end': 16, 'quote': 'Pump A123', 'literal': 'A123'}
            db.commit()

    def verify(self, payload=None, actor=1):
        with self.fixture.sessions() as db:
            return sources.verify_text_evidence_in_session(db, draft_id=1, actor_user_id=actor,
                                                           payload=self.request if payload is None else payload)

    def change(self, model, changes):
        with self.fixture.sessions() as db:
            obj = db.scalar(select(model))
            for key, value in changes.items():
                setattr(obj, key, value)
            db.commit()

    def assert_blocked(self, payload=None):
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.verify(payload)

    def test_exact_receipt_is_deterministic_read_only_and_never_page_or_approval(self):
        writes = []
        def capture(_c, _cur, sql, _p, _ctx, _many):
            if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'REPLACE')):
                writes.append(sql)
        event.listen(self.fixture.engine, 'before_cursor_execute', capture)
        try:
            report = self.verify()
            self.assertEqual(report, self.verify())
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', capture)
        self.assertEqual(writes, [])
        self.assertTrue(report['content_verified'])
        self.assertEqual(report['location'], {'kind': 'extraction_text', 'start': 7, 'end': 16})
        for flag in ('source_role_verified', 'same_item_verified', 'semantic_fact_verified',
                     'source_evidence_verified', 'approved', 'changed', 'eligible_for_mapping',
                     'business_rules_checked', 'ready_for_submission', 'handoff_available'):
            self.assertIs(report[flag], False)
        self.assertNotIn(self.path, str(report))

    def test_owner_checked_before_file_or_request_inspection(self):
        with patch.object(sources, 'verified_bytes') as read:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.verify({'not': 'valid'}, actor=2)
            read.assert_not_called()

    def test_wrong_document_and_cross_case_job_rejected(self):
        self.assert_blocked(dict(self.request, document_id=999))
        self.change(DocumentIngest, {'draft_document_id': None})
        with patch.object(sources, 'verified_bytes') as read:
            self.assert_blocked()
            read.assert_not_called()

    def test_tenant_scan_worker_and_blocked_document_rejected(self):
        for changes in ({'client_id': 2}, {'scan_status': 'FAILED'}, {'work_status': 'QUEUED'}):
            self.change(DocumentIngest, changes)
            with patch.object(sources, 'verified_bytes') as read:
                self.assert_blocked()
                read.assert_not_called()
            self.change(DocumentIngest, {'client_id': 1, 'scan_status': 'CLEAN', 'work_status': 'COMPLETE'})
        self.change(DraftDocument, {'status': 'blocked'})
        self.assert_blocked()

    def test_original_bytes_and_document_size_are_rechecked(self):
        from pathlib import Path
        original = Path(self.path).read_bytes()
        self.change(DraftDocument, {'size_bytes': len(original) + 1})
        self.assert_blocked()
        self.change(DraftDocument, {'size_bytes': len(original)})
        # Preserve the old original in a separate fixture copy before tampering.
        Path(self.path).with_name('original-before-tamper').write_bytes(original)
        Path(self.path).write_bytes(original + b'changed')
        self.assert_blocked()

    def test_entire_artifact_not_just_quote_is_bound(self):
        self.change(DocumentIngest, {'extraction': dict(self.artifact, text=self.artifact['text'] + ' tail')})
        self.assert_blocked()
        self.change(DocumentIngest, {'extraction': dict(self.artifact, locations=[{'page': 3}])})
        self.assert_blocked()
        self.assert_blocked(dict(self.request, expected_original_sha256='a' * 64))

    def test_exact_offsets_and_case_sensitive_literal_not_search_match(self):
        self.assert_blocked(dict(self.request, start=0, end=9))
        self.assert_blocked(dict(self.request, quote='pump A123'))
        for change in ({'literal': 'a123'}, {'start': True}, {'page': 2}, {'end': 17}, {'approved': True}):
            with self.assertRaises(ValidationError):
                self.verify(dict(self.request, **change))

    def test_mutated_nested_request_and_invented_role_are_revalidated(self):
        request = sources.TextEvidenceIn.model_validate(self.request)
        request.expected_extraction_sha256 = 'bad'
        with self.assertRaises(ValidationError):
            self.verify(request)
        with self.assertRaises(ValidationError):
            self.verify(dict(self.request, source_role='manufacturer_spec'))

    def test_unavailable_oversize_malformed_artifact_rejected(self):
        for artifact in (None, dict(self.artifact, method='external_ai'),
                         dict(self.artifact, text='x' * 100001), dict(self.artifact, warnings=[{}])):
            self.change(DocumentIngest, {'extraction': artifact})
            request = dict(self.request, expected_extraction_sha256=sources.artifact_digest(artifact))
            self.assert_blocked(request)

    def test_context_change_changes_receipt_without_claiming_old_receipt_current(self):
        first = self.verify()
        self.change(DraftDocument, {'filename': 'renamed.pdf'})
        second = self.verify()
        self.assertNotEqual(first['document_context_sha256'], second['document_context_sha256'])
        self.assertNotEqual(first['receipt_sha256'], second['receipt_sha256'])
        self.change(OrderDraft, {'status': 'approved'})
        self.assert_blocked()

    def test_cached_session_does_not_reuse_revoked_scan_state(self):
        with self.fixture.sessions() as db:
            cached = db.scalar(select(DocumentIngest))
            self.assertEqual(cached.scan_status, 'CLEAN')
            self.change(DocumentIngest, {'scan_status': 'FAILED'})
            with patch.object(sources, 'verified_bytes') as read:
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    sources.verify_text_evidence_in_session(db, draft_id=1, actor_user_id=1, payload=self.request)
                read.assert_not_called()

    def test_caller_pending_edits_rejected_without_flush_or_discard(self):
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.status = 'approved'
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                sources.verify_text_evidence_in_session(db, draft_id=1, actor_user_id=1, payload=self.request)
            self.assertEqual(draft.status, 'approved')
            self.assertIn(draft, db.dirty)

    def test_whole_artifact_depth_nodes_and_bytes_fail_closed(self):
        deep = []
        for _ in range(40):
            deep = [deep]
        for metadata in (deep, [0] * 50_001, 'x' * 2_000_001, '\u20ac' * 700_000):
            self.change(DocumentIngest, {'extraction': dict(self.artifact, metadata=metadata)})
            self.assert_blocked()
