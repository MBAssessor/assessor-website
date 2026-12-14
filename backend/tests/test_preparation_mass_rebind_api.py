from copy import deepcopy
import os,unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user,get_db
from app.models import User
import test_preparation_mass_rebind as fixtures


class MassRebindApiTests(unittest.TestCase):
    @unittest.skipIf(os.name=='nt','HTTP TestClient verified in local WSL')
    def test_http_rebind_review_replay_and_operation_binding(self):
        helper=fixtures.MassRebindTests();helper.setUp();self.addCleanup(helper.doCleanups)
        helper.base.apply();request=helper.request();actor=[1]
        def user():
            with helper.fixture.sessions() as db:
                u=db.get(User,actor[0]);_=u.role;db.expunge(u);return u
        def database():
            with helper.fixture.sessions() as db:yield db
        app=FastAPI();app.include_router(order_drafts.router)
        app.dependency_overrides[get_current_user]=user;app.dependency_overrides[get_db]=database
        path=f'/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}/mass_proposal'
        with TestClient(app) as client:
            for value in (False,1,'true'):
                bad=deepcopy(request);bad['reviewed_placements']=value
                self.assertEqual(client.post(path+'/rebind',json=bad).status_code,422)
            first=client.post(path+'/rebind',json=request);self.assertEqual(first.status_code,200,first.text)
            before=helper.base.snapshot();replay=client.post(path+'/rebind',json=request)
            self.assertEqual(replay.status_code,200,replay.text);self.assertTrue(replay.json()['replayed'])
            self.assertEqual(helper.base.snapshot(),before)
            self.assertEqual(client.post(path+'/apply',json=request).status_code,409)
            actor[0]=2;self.assertEqual(client.post(path+'/rebind',json=request).status_code,403)
