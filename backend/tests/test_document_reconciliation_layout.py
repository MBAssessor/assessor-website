"""Computational OCR endpoint preserves original source/review and staff data."""
from hashlib import sha256
import re
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.document_register import reconciliation_layout as subject, preview
from app.domain.declarations import attachment_packager as packages
from app.models import User
import test_document_shipment as fixtures


class ReconciliationLayoutTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.ShipmentTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        subject._CACHE.clear()
        with self.base.fx.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1)
            self.doc = next(doc for doc in docs if doc.id == self.base.invoice['document_id'])
            self.review, _ = preview._source(db, draft, self.doc, client)
        self.request = {'document_id': self.doc.id,
            'expected_registry_revision': self.base.base.saved['revision'],
            'expected_source_fingerprint': self.base.saved_goods['source_fingerprint']}

    def test_wrong_client_and_stale_fingerprint_do_not_run_ocr(self):
        before = self.base.snapshot()
        with patch.object(subject, 'extract_clean_document', side_effect=AssertionError('must not run')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                subject.compute_layout(1, 2, self.request)
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                subject.compute_layout(1, 1, {**self.request, 'expected_source_fingerprint': '0' * 64})
        self.assertEqual(self.base.snapshot(), before)

    def test_unavailable_or_changed_text_is_not_published(self):
        before = self.base.snapshot()
        for result in ({'text': '', 'warnings': ['dependency missing']},
                       {'text': self.review['text'] + 'changed', 'layout_v1': {}}):
            with self.subTest(result=result), patch.object(subject, 'extract_clean_document', return_value=result):
                with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'layout_unavailable'):
                    subject.compute_layout(1, 1, self.request)
        self.assertFalse(subject._CACHE)
        self.assertEqual(self.base.snapshot(), before)

    def test_busy_has_no_ocr_or_data_changes(self):
        before = self.base.snapshot()
        self.assertTrue(subject._SLOT.acquire(blocking=False))
        try:
            with patch.object(subject, 'extract_clean_document', side_effect=AssertionError('must not run')):
                with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'layout_busy'):
                    subject.compute_layout(1, 1, self.request)
        finally:
            subject._SLOT.release()
        self.assertEqual(self.base.snapshot(), before)

    def test_exact_bound_layout_is_cached_without_replacing_review(self):
        words, sizes = [], []
        for page in self.review['pages']:
            for index, match in enumerate(re.finditer(r'\S+', self.review['text'][page['start']:page['end']])):
                words.append({'text': match.group(), 'start': page['start'] + match.start(),
                    'end': page['start'] + match.end(), 'page': page['page'], 'left': 10,
                    'top': 10 + index * 20, 'width': max(10, len(match.group()) * 10),
                    'height': 15, 'confidence': 90})
            sizes.append({'page': page['page'], 'width': 4000, 'height': 4000, 'rotation_degrees': 0})
        layout = {'version': 1, 'source_sha256': self.doc.sha256,
            'text_sha256': sha256(self.review['text'].encode()).hexdigest(),
            'coordinate_space': 'ocr_oriented_pixels', 'words': words, 'page_sizes': sizes}
        before = self.base.snapshot()
        with patch.object(subject, 'extract_clean_document', return_value={'text': '', 'review': self.review, 'layout_v1': layout}) as worker:
            first = subject.compute_layout(1, 1, self.request)
            second = subject.compute_layout(1, 1, self.request)
            self.assertEqual(worker.call_count, 1)
        self.assertEqual(first, second)
        self.assertFalse(first['changed'] or first['can_apply'])
        self.assertEqual(self.base.snapshot(), before)

    def test_http_cookie_origin_and_action_header(self):
        app = FastAPI(); app.include_router(router, prefix='/api/admin/order_drafts')
        url = '/api/admin/order_drafts/1/document_register/reconciliation/layout'
        with TestClient(app) as client:
            self.assertEqual(client.post(url, json=self.request).status_code, 401)
            with self.base.fx.sessions() as db:
                actor = db.get(User, 1); _ = actor.role; db.expunge(actor)
            app.dependency_overrides[get_current_user] = lambda: actor
            self.assertEqual(client.post(url, json=self.request).status_code, 403)
            with patch.object(subject, 'extract_clean_document', return_value={'text': ''}):
                result = client.post(url, json=self.request, headers={'Origin': 'http://testserver', 'X-Document-Register-Action': 'layout'})
            self.assertEqual(result.status_code, 409)
            self.assertEqual(result.headers['cache-control'], 'no-store')


if __name__ == '__main__': unittest.main()
