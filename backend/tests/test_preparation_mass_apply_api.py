from copy import deepcopy
import os,unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user,get_db
from app.models import User
import test_preparation_mass_apply as fixtures


class MassApplyApiTests(unittest.TestCase):
    @unittest.skipIf(os.name=='nt','HTTP TestClient verified in local WSL')
    def test_http_apply_requires_explicit_review_and_replays_without_second_version(self):
        helper=fixtures.MassApplyTests();helper.setUp();self.addCleanup(helper.doCleanups)
        actor=[1]
        def user():
            with helper.fixture.sessions() as db:
                u=db.get(User,actor[0]);_=u.role;db.expunge(u);return u
        def database():
            with helper.fixture.sessions() as db:yield db
        app=FastAPI();app.include_router(order_drafts.router)
        app.dependency_overrides[get_current_user]=user;app.dependency_overrides[get_db]=database
        path=f'/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}/mass_proposal/apply'
        request=helper.request()
        with TestClient(app) as client:
            for value in (False,1,'true'):
                bad=deepcopy(request);bad['reviewed_placements']=value
                self.assertEqual(client.post(path,json=bad).status_code,422)
            response=client.post(path,json=request);self.assertEqual(response.status_code,200,response.text)
            self.assertTrue(response.json()['changed']);self.assertFalse(response.json()['ready_for_submission'])
            before=helper.snapshot()
            replay=client.post(path,json=request);self.assertEqual(replay.status_code,200,replay.text)
            self.assertTrue(replay.json()['replayed']);self.assertEqual(helper.snapshot(),before)
            bad=deepcopy(request);bad['placements'][0]['reason']='Changed explanation'
            self.assertEqual(client.post(path,json=bad).status_code,409)
            actor[0]=2;self.assertEqual(client.post(path,json=request).status_code,403)
