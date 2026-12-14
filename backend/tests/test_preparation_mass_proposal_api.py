from copy import deepcopy
import os
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user, get_db
from app.models import User
import test_preparation_mass_proposal as fixtures


class MassProposalApiTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "HTTP TestClient verified in local WSL")
    def test_http_read_only_contract_stale_dto_and_tenant(self):
        helper = fixtures.MassProposalTests(); helper.setUp(); self.addCleanup(helper.doCleanups)
        actor = [1]
        def user():
            with helper.fixture.sessions() as db:
                value = db.get(User, actor[0]); _ = value.role; db.expunge(value); return value
        def database():
            with helper.fixture.sessions() as db: yield db
        app = FastAPI(); app.include_router(order_drafts.router)
        app.dependency_overrides[get_current_user] = user
        app.dependency_overrides[get_db] = database
        path = f"/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}/mass_proposal"
        payload = helper.payload()
        with TestClient(app) as client:
            response = client.post(path,json=payload)
            self.assertEqual(response.status_code,200,response.text)
            result = response.json(); self.assertEqual(result["state"],"proposed")
            self.assertFalse(result["changed"] or result["ready_for_submission"] or result["handoff_available"])
            bad = deepcopy(payload); bad["expected_line_choices_revision"] = 2
            self.assertEqual(client.post(path,json=bad).status_code,409)
            for value in (False,1,"true"):
                bad = deepcopy(payload); bad["placements"][0]["reviewed_correspondence"] = value
                self.assertEqual(client.post(path,json=bad).status_code,422)
            bad = deepcopy(payload); bad["placements"][0]["decimal_value"] = "99"
            self.assertEqual(client.post(path,json=bad).status_code,422)
            bad = deepcopy(payload); bad["placements"][0]["reason"] = "\ud800"
            self.assertEqual(client.post(path,content=__import__('json').dumps(bad),
                                         headers={"Content-Type":"application/json"}).status_code,422)
            actor[0] = 2
            self.assertEqual(client.post(path,json=payload).status_code,403)
