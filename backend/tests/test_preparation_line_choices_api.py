"""Local synthetic HTTP contract; Windows TestClient is intentionally excluded."""
from copy import deepcopy
import os
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user, get_db
from app.models import User
import test_preparation_line_choices as fixtures


class LineChoiceApiTests(unittest.TestCase):
    @unittest.skipIf(os.name == 'nt', 'HTTP TestClient verified in local WSL')
    def test_http_revision_explicit_review_replay_and_tenant_boundary(self):
        helper = fixtures.LineChoiceTests(); helper.setUp(); self.addCleanup(helper.doCleanups)
        actor = [1]
        def user():
            with helper.fixture.sessions() as db:
                value = db.get(User, actor[0]); _ = value.role; db.expunge(value); return value
        def database():
            with helper.fixture.sessions() as db: yield db
        app = FastAPI(); app.include_router(order_drafts.router)
        app.dependency_overrides[get_current_user] = user
        app.dependency_overrides[get_db] = database
        path = '/admin/order_drafts/1/preparation/line_choices'
        request = helper.request()
        with TestClient(app) as client:
            before = client.get(path); self.assertEqual(before.status_code, 200)
            self.assertEqual(before.json()['revision'], 0)
            for reviewed in [False, 1, 1.0, 'true']:
                invalid = {**request, 'reviewed_values': reviewed}
                self.assertEqual(client.post(path, json=invalid).status_code, 422)
            invalid = deepcopy(request); invalid['selections'][0]['decimal_value'] = '99999'
            self.assertEqual(client.post(path, json=invalid).status_code, 422)
            self.assertEqual(client.get(path).json()['revision'], 0)
            response = client.post(path, json=request); self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.json()['changed']); self.assertEqual(response.json()['revision'], 1)
            self.assertFalse(response.json()['ready_for_submission'] or response.json()['handoff_available'])
            replay = client.post(path, json=request); self.assertEqual(replay.status_code, 200)
            self.assertTrue(replay.json()['idempotent']); self.assertFalse(replay.json()['changed'])
            invalid = deepcopy(request); invalid['selections'][0]['reason'] = 'Changed explanation'
            self.assertEqual(client.post(path, json=invalid).status_code, 409)
            actor[0] = 2
            self.assertEqual(client.get(path).status_code, 403)
            self.assertEqual(client.post(path, json=request).status_code, 403)
            actor[0] = 1
            self.assertEqual(client.get(path).json()['revision'], 1)
