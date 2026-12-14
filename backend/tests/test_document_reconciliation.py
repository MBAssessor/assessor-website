"""Source-authenticated, read-only reconciliation and unsaved editor imports."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.document_register import reconciliation as subject
from app.domain.declarations import attachment_packager as packages
from app.models import User
import test_document_shipment as fixtures


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.ShipmentTests(); self.base.setUp()
        self.addCleanup(self.base.doCleanups)

    def test_read_only_current_source_and_existing_goods(self):
        before = self.base.snapshot()
        result = subject.inspect_reconciliation(1, 1)
        self.assertEqual(result['scope'], 'document_register_reconciliation')
        self.assertTrue(result['source_current'])
        self.assertEqual(result['saved_goods']['revision'], 1)
        self.assertEqual(self.base.snapshot(), before)
        self.assertFalse(result['changed'] or result['can_apply'] or result['can_send'])
        self.assertFalse(result['fallback']['clarification_auto_send'])

    def test_foreign_actor_denied_before_source_io(self):
        with patch.object(subject.preview, '_source', side_effect=AssertionError('no I/O')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                subject.inspect_reconciliation(1, 2)

    def test_changed_source_during_read_rejected(self):
        original = subject.preview.inspect_register_in_session
        calls = 0
        def changed(*args, **kwargs):
            nonlocal calls
            value = original(*args, **kwargs); calls += 1
            if calls == 2: value['source_fingerprint'] = '0' * 64
            return value
        before = self.base.snapshot()
        with patch.object(subject.preview, 'inspect_register_in_session', side_effect=changed):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                subject.inspect_reconciliation(1, 1)
        self.assertEqual(self.base.snapshot(), before)

    def test_http_roles_and_no_store(self):
        app = FastAPI(); app.include_router(router, prefix='/api/admin/order_drafts')
        url = '/api/admin/order_drafts/1/document_register/reconciliation'
        with TestClient(app) as client:
            self.assertEqual(client.get(url).status_code, 401)
            with self.base.fx.sessions() as db:
                actor = db.get(User, 1); _ = actor.role; db.expunge(actor)
            app.dependency_overrides[get_current_user] = lambda: actor
            result = client.get(url)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.headers['cache-control'], 'no-store')
            self.assertEqual(result.headers['x-content-type-options'], 'nosniff')

    def test_suggestions_never_invent_required_commercial_fields(self):
        result = {'goods': [{'invoice_line_id': 'source:1', 'logical_document_id': self.base.invoice['logical_id'],
                    'fields': {'description': {'state': 'proposed', 'value': 'One item', 'observations': []}}}],
                  'original_documents': []}
        self.assertEqual(subject._suggestions(result, {'lines': []}, {}), ([], []))

    def test_suggestions_keep_conflicts_unknown(self):
        observations = lambda value: {'state': 'proposed', 'value': value, 'observations': []}
        fields = {key: observations(value) for key, value in
                  [('description', 'One item'), ('line_amount', '1'), ('currency', 'EUR')]}
        fields['origin'] = {'state': 'conflict', 'value': None, 'observations': []}
        fields['gross_weight'] = observations('2')
        data = {'goods': [{'invoice_line_id': 'source:1', 'logical_document_id': self.base.invoice['logical_id'], 'fields': fields}], 'original_documents': []}
        lines, _ = subject._suggestions(data, {'lines': []}, {})
        self.assertEqual(len(lines), 1)
        self.assertIsNone(lines[0]['origin'])
        self.assertIsNone(lines[0]['quantity'])
        self.assertIsNone(lines[0]['manual_reason'])
        self.assertIsNone(lines[0].get('gross_weight'))


if __name__ == '__main__':
    unittest.main()
