"""Authentication, CSRF, strict DTO and uncertain commit for answer linking."""
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.document_register import reconciliation_answers as answers
from app.models import User
import test_document_shipment as fixtures


class ReconciliationAnswersApiTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.ShipmentTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.app = FastAPI(); self.app.include_router(router, prefix='/api/admin/order_drafts')
        self.url = '/api/admin/order_drafts/1/document_register/reconciliation/answers'
        self.headers = {'Origin': 'http://testserver', 'X-Document-Register-Action': 'reconciliation_answers'}

    def actor(self, identity=1):
        with self.base.fx.sessions() as db:
            user = db.get(User, identity); _ = user.role; db.expunge(user)
        self.app.dependency_overrides[get_current_user] = lambda: user

    def payload(self):
        return {'request_id': str(uuid4()), 'action': 'answer', 'task_id': 'a'*64, 'line_id': str(uuid4()),
                'fields': ['origin'], 'same_item_reviewed': True, 'reason': 'Checked original',
                **{'expected_'+name: 0 for name in ['revision','automation_revision','registry_revision','goods_revision']},
                'expected_source_fingerprint': 'b'*64, 'expected_proposal_fingerprint': 'c'*64}

    def test_no_cookie_read_and_write_are_no_store(self):
        with TestClient(self.app) as client:
            for response in [client.get(self.url), client.post(self.url, json=self.payload(), headers=self.headers)]:
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers['cache-control'], 'no-store')
                self.assertEqual(response.headers['x-content-type-options'], 'nosniff')

    def test_get_is_read_only_same_client_and_origin_required(self):
        before = self.base.snapshot()
        with TestClient(self.app) as client:
            self.actor()
            response = client.get(self.url)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['scope'], 'document_reconciliation_answers')
            self.assertFalse(response.json()['can_apply'])
            for headers in [{}, {'Origin':'http://foreign.test', 'X-Document-Register-Action':'reconciliation_answers'},
                            {**self.headers, 'X-Document-Register-Action':'reconciliation_jobs'}]:
                response = client.post(self.url, json=self.payload(), headers=headers)
                self.assertEqual(response.status_code, 403, response.text)
                self.assertEqual(response.headers['cache-control'], 'no-store')
            self.actor(2)
            self.assertEqual(client.get(self.url).status_code, 403)
        self.assertEqual(before, self.base.snapshot())

    def test_unknown_fields_values_and_nonliteral_consent_are_rejected(self):
        before = self.base.snapshot()
        with TestClient(self.app) as client:
            self.actor()
            for extra in [{'values': {'origin':'LT'}}, {'actor_id':2}, {'client_id':2},
                          {'path':'/private'}, {'same_item_reviewed':False}, {'same_item_reviewed':'true'},
                          {'fields':['origin','origin']}, {'action':'close','fields':['origin']}]:
                response = client.post(self.url, json={**self.payload(), **extra}, headers=self.headers)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(before, self.base.snapshot())

    def test_unknown_commit_is_503_no_store_and_not_false_no_write(self):
        with TestClient(self.app) as client:
            self.actor()
            with patch.object(answers, 'record_answer', side_effect=SQLAlchemyError('private database details')):
                response = client.post(self.url, json=self.payload(), headers=self.headers)
            self.assertEqual(response.status_code, 503, response.text)
            self.assertEqual(response.json()['detail'], 'document_register_outcome_unknown')
            self.assertNotIn('private database', response.text)
            self.assertEqual(response.headers['cache-control'], 'no-store')
