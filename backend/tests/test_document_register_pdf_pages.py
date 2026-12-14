"""Static original-page rendering: real PDF renderer and private DB fixture."""
from hashlib import sha256
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1.endpoints import document_register as endpoint
from app.core.deps import get_current_user
from app.models import DraftDocument, User
from app.models.document_ingest import DocumentIngest
from app.services import em_message_originals
import test_document_register_preview as source_fixtures


class DocumentRegisterPdfPageTests(unittest.TestCase):
    def setUp(self):
        source = source_fixtures.DocumentRegisterPreviewTests()
        source.setUp()
        self.addCleanup(source.doCleanups)
        self.fixture = source.fixture
        self.source = source
        with self.fixture.sessions() as db:
            actor = db.get(User, 1)
            _ = actor.role
            db.expunge(actor)
            self.actor = actor
            self.digest = db.get(DraftDocument, 1).sha256
        app = FastAPI()
        app.include_router(endpoint.original_router, prefix='/api/admin/draft_documents')
        app.dependency_overrides[get_current_user] = lambda: self.actor
        self.app = app
        self.client = self.enterContext(TestClient(app))

    def page(self, number=1, digest=None):
        return self.client.get('/api/admin/draft_documents/1/register_original/page/'
                               f'{number}?expected_sha256={self.digest if digest is None else digest}')

    def test_real_renderer_returns_bounded_png_without_changing_original_or_review(self):
        before = self.source.snapshot()[:3]
        result = self.page(2)
        self.assertEqual(result.status_code, 200, result.text[:200] if result.status_code != 200 else '')
        self.assertTrue(result.content.startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertLess(len(result.content), 4 * 1024 * 1024)
        self.assertEqual(result.headers['content-type'], 'image/png')
        self.assertEqual(result.headers['cache-control'], 'private, no-store')
        self.assertEqual(result.headers['x-content-type-options'], 'nosniff')
        self.assertEqual(result.headers['x-document-source-sha256'], self.digest)
        self.assertEqual(result.headers['x-document-page-number'], '2')
        self.assertEqual(result.headers['x-document-page-count'], '6')
        self.assertEqual(before, self.source.snapshot()[:3])

    def test_source_sha_mismatch_is_409_before_rendering(self):
        with patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            result = self.page(digest='0' * 64)
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.json()['detail'], 'document_register_source_changed')
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_other_client_denied_before_source_read_or_render(self):
        self.actor.id = 2
        with patch.object(endpoint.preview, 'verified_bytes', side_effect=AssertionError('source forbidden')), \
                patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            result = self.page()
        self.assertEqual(result.status_code, 403)
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_validation_failures_have_no_store_and_never_render(self):
        prefix = '/api/admin/draft_documents/1/register_original/page/'
        with patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            for suffix in ('0?expected_sha256=' + self.digest, '201?expected_sha256=' + self.digest,
                           '1', '1?expected_sha256=invalid', '1?expected_sha256=' + self.digest.upper()):
                with self.subTest(suffix=suffix):
                    result = self.client.get(prefix + suffix)
                    self.assertEqual(result.status_code, 422)
                    self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_anonymous_dependency_failure_has_no_store(self):
        def unauthenticated():
            raise HTTPException(401, 'Not authenticated')
        self.app.dependency_overrides[get_current_user] = unauthenticated
        with patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            result = self.page()
        self.assertEqual(result.status_code, 401)
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_non_clean_source_is_denied_before_render(self):
        with self.fixture.sessions() as db:
            db.scalar(select(DocumentIngest)).scan_status = 'FAILED'
            db.commit()
        with patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            result = self.page()
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_changed_original_is_denied_before_render(self):
        with self.fixture.sessions() as db:
            from pathlib import Path
            path = Path(db.scalar(select(DocumentIngest)).storage_path)
        path.write_bytes(b'%PDF- changed bytes')
        with patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            result = self.page()
        self.assertEqual(result.status_code, 409)
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_non_pdf_name_is_not_exposed(self):
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).filename = 'not-pdf.txt'
            db.commit()
        with patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            result = self.page()
        self.assertEqual(result.status_code, 404)

    def test_page_beyond_actual_pdf_length_has_no_store(self):
        result = self.page(7)
        self.assertEqual(result.status_code, 404)
        self.assertEqual(result.json()['detail'], 'pdf_page_not_found')
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_busy_renderer_fails_closed_with_no_store(self):
        with patch.object(em_message_originals, '_pdf_page', side_effect=HTTPException(429, 'pdf_renderer_busy')):
            result = self.page()
        self.assertEqual(result.status_code, 429)
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_oversized_pdf_not_sent_to_subprocess(self):
        data = b'%PDF-' + b'0' * em_message_originals.MAX_BYTES
        with patch.object(endpoint, '_original', return_value=(data, 'synthetic.pdf')), \
                patch.object(em_message_originals, '_pdf_page', side_effect=AssertionError('render forbidden')):
            result = self.page(digest=sha256(data).hexdigest())
        self.assertEqual(result.status_code, 413)
        self.assertEqual(result.headers['cache-control'], 'no-store')


if __name__ == '__main__':
    unittest.main()
