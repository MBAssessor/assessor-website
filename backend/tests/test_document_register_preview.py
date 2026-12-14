"""Synthetic same-client integration; supports the existing isolated PG13 fixture."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

import test_attachment_packages as fixtures
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview
from app.domain.document_register import candidates
from app.models import DraftDocument, OrderDraft, User
from app.models.audit_log import AuditLog
from app.models.document_ingest import DocumentIngest


class DocumentRegisterPreviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.seed_review(1, ['CMR\nDocument No: CMR-001\nIssue date: 2026-10-25',
                             'Commercial Invoice\nInvoice No: INV-002\nIssue date: 2026-10-24'])

    def seed_review(self, doc_id, bodies):
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, doc_id)
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == doc_id))
            text = '\n'.join(bodies)
            offset, pages = 0, []
            for number, body in enumerate(bodies, 1):
                pages.append({'page': number, 'start': offset, 'end': offset + len(body),
                    'method': 'tesseract_local', 'mean_confidence': 80, 'minimum_confidence': 0,
                    'uncertain': True, 'text_available': bool(body.strip())})
                offset += len(body) + 1
            review = {'version': 1, 'source_sha256': doc.sha256, 'text': text, 'pages': pages,
                      'complete': all(bool(body.strip()) for body in bodies), 'requires_review': True}
            job.extraction = {'text': '', 'review': deepcopy(review), 'method': 'tesseract_local'}
            doc.extracted_fields = {'_source': {'ingest_id': job.id, 'sha256': doc.sha256,
                                               'review': deepcopy(review)}}
            db.commit()

    def snapshot(self):
        with self.fixture.sessions() as db:
            return deepcopy((db.get(OrderDraft, 1).extracted_data,
                [(d.id, d.extracted_fields) for d in db.scalars(select(DraftDocument).order_by(DraftDocument.id))],
                [(j.id, j.extraction) for j in db.scalars(select(DocumentIngest).order_by(DocumentIngest.id))],
                len(list(db.scalars(select(AuditLog))))))

    def inspect(self, actor=1):
        return preview.inspect_register(1, actor)

    def test_two_documents_have_exact_sources_without_any_database_write(self):
        before = self.snapshot()
        result = self.inspect()
        self.assertEqual(result, self.inspect())
        self.assertFalse(result['can_apply'] or result['ready_for_submission'] or result['handoff_available'])
        docs = result['files'][0]['analysis']['documents']
        self.assertEqual([d['document_kind'] for d in docs], ['cmr', 'invoice'])
        self.assertEqual([d['page_start'] for d in docs], [1, 2])
        for doc in docs:
            self.assertEqual(doc['source']['document_id'], 1)
            for field in doc['field_candidates']:
                self.assertEqual(field['source']['sha256'], result['files'][0]['sha256'])
        self.assertEqual(before, self.snapshot())

    def test_same_analyzer_version_has_stable_fingerprint_without_source_or_data_changes(self):
        before = self.snapshot()
        first, second = self.inspect(), self.inspect()
        self.assertEqual(first['analyzer_version'], candidates.ANALYZER_VERSION)
        self.assertEqual(first['source_fingerprint'], second['source_fingerprint'])
        self.assertEqual(first['files'], second['files'])
        self.assertEqual(before, self.snapshot())

    def test_analyzer_version_changes_fingerprint_without_changing_original_or_review(self):
        before = self.snapshot()
        first = self.inspect()
        with patch.object(candidates, 'ANALYZER_VERSION', 'synthetic_next_rules_version'):
            second = self.inspect()
        restored = self.inspect()
        self.assertEqual(second['analyzer_version'], 'synthetic_next_rules_version')
        self.assertNotEqual(first['source_fingerprint'], second['source_fingerprint'])
        self.assertEqual(first['source_fingerprint'], restored['source_fingerprint'])
        self.assertEqual([f['sha256'] for f in first['files']], [f['sha256'] for f in second['files']])
        self.assertEqual(before, self.snapshot())

    def test_client_denied_before_source_or_analysis_read(self):
        with patch.object(preview, 'verified_bytes', side_effect=AssertionError('private IO')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.inspect(2)

    def test_changed_job_owner_denied_before_original_read(self):
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.client_id = 2
            db.commit()
        with patch.object(preview, 'verified_bytes', side_effect=AssertionError('private IO')):
            result = self.inspect()
        self.assertEqual(result['files'][0]['state'], 'unavailable')

    def test_drive_relative_path_is_rejected_before_io(self):
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.storage_key = 'D:original'
            db.commit()
        with patch.object(preview, 'verified_bytes', side_effect=AssertionError('private IO')):
            self.assertEqual(self.inspect()['files'][0]['state'], 'unavailable')

    def test_review_cannot_be_forged_in_draft_metadata(self):
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            fields = deepcopy(doc.extracted_fields)
            fields['_source']['review']['text'] = 'Forged'
            doc.extracted_fields = fields
            db.commit()
        with patch.object(preview, 'verified_bytes', side_effect=AssertionError('private IO')):
            self.assertEqual(self.inspect()['files'][0]['state'], 'unavailable')

    def test_original_digest_mismatch_is_not_available(self):
        with self.fixture.sessions() as db:
            path = Path(db.scalar(select(DocumentIngest)).storage_path)
        path.write_bytes(b'synthetic changed original')
        self.assertEqual(self.inspect()['files'][0]['state'], 'unavailable')

    def test_blocked_or_incomplete_work_never_yields_candidates(self):
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.work_status = 'FAILED'
            db.commit()
        self.assertEqual(self.inspect()['files'][0]['state'], 'unavailable')

    def test_file_and_review_change_produce_new_fingerprint_without_touching_summary(self):
        before = self.inspect()
        baseline = self.snapshot()[0]
        self.seed_review(1, ['Certificate of origin\nDocument No: ORG-003'])
        after = self.inspect()
        self.assertNotEqual(before['source_fingerprint'], after['source_fingerprint'])
        self.assertEqual(baseline, self.snapshot()[0])

    def test_missing_page_is_visible_not_a_complete_registry(self):
        self.seed_review(1, ['CMR\nDocument No: CMR-1', ''])
        analysis = self.inspect()['files'][0]['analysis']
        self.assertIn(2, [page['page'] for page in analysis['unassigned_pages']])

    def test_endpoint_is_no_store_and_has_no_mutating_method(self):
        app = FastAPI()
        app.include_router(router, prefix='/api/admin/order_drafts')
        with self.fixture.sessions() as db:
            actor = db.get(User, 1)
            _ = actor.role
            db.expunge(actor)
        app.dependency_overrides[get_current_user] = lambda: actor
        before = self.snapshot()
        with TestClient(app) as client:
            path = '/api/admin/order_drafts/1/document_register'
            response = client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertEqual(response.headers['x-content-type-options'], 'nosniff')
            self.assertEqual(client.post(path, json={}).status_code, 405)
            actor.id = 2
            self.assertEqual(client.get(path).status_code, 403)
        self.assertEqual(before, self.snapshot())

    def test_seven_documents_in_three_files_remain_separate_proposals(self):
        self.seed_review(1, [
            'CMR\nDocument No: SYN-CMR-1\nIssue date: 2026-10-25',
            'Commercial Invoice\nInvoice No: SYN-INV-2\nIssue date: 2026-10-24',
            'Quality Certificate\nCertificate No: SYN-QUALITY-3',
            'СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ\nСертификат № SYN-ORIGIN-4',
            'Packing List\nDocument No: SYN-PACK-5',
            'Continued\nPage 2 of 2'])
        for identity, purpose in [(2, 'Export'), (3, 'Transit')]:
            self.fixture.add_document(identity, fixtures.pdf_bytes(2), filename=f'synthetic-{purpose}.pdf')
            self.seed_review(identity, [f'{purpose} Veterinary Certificate\nCertificate No: SYN-{purpose}-6',
                                        'Continued\nPage 2 of 2'])
        result = self.inspect()
        documents = [d for f in result['files'] for d in f['analysis']['documents']]
        self.assertEqual(len(documents), 7)
        self.assertEqual(len({d['candidate_id'] for d in documents}), 7)
        self.assertEqual([d['purpose'] for d in documents[-2:]], ['export', 'transit'])
        self.assertFalse(result['can_apply'])


if __name__ == '__main__':
    unittest.main()
