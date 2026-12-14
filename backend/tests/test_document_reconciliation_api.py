"""Session/origin/strict-body boundaries for durable review automation."""
import unittest
from uuid import uuid4
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.document_register import reconciliation_jobs as jobs
from app.models import User
import test_document_shipment as fixtures


class ReconciliationJobsApiTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.ShipmentTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.app=FastAPI();self.app.include_router(router,prefix='/api/admin/order_drafts')
        self.url='/api/admin/order_drafts/1/document_register/reconciliation/jobs'

    def actor(self, identity=1):
        with self.base.fx.sessions() as db:
            actor=db.get(User,identity);_=actor.role;db.expunge(actor)
        self.app.dependency_overrides[get_current_user]=lambda:actor

    def payload(self):
        current=jobs.inspect_jobs(1,1)
        return {'request_id':str(uuid4()),'enabled':True,
          **{'expected_'+name:current[name] for name in ['revision','registry_revision','goods_revision','source_fingerprint','proposal_fingerprint']}}

    def test_cookie_origin_action_and_no_store(self):
        body=self.payload();before=self.base.snapshot()
        with TestClient(self.app) as client:
            self.assertEqual(client.get(self.url).status_code,401)
            self.assertEqual(client.post(self.url,json=body).status_code,401)
            self.actor()
            for headers in ({},{'Origin':'http://foreign.test','X-Document-Register-Action':'reconciliation_jobs'},
                            {'Origin':'http://testserver','X-Document-Register-Action':'layout'}):
                response=client.post(self.url,json=body,headers=headers)
                self.assertEqual(response.status_code,403)
                self.assertEqual(response.headers['cache-control'],'no-store')
            response=client.get(self.url)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['cache-control'],'no-store')
            self.assertFalse(response.json()['enabled'])
        self.assertEqual(before,self.base.snapshot())

    def test_foreign_client_and_caller_config_path_are_refused(self):
        body=self.payload();before=self.base.snapshot()
        with TestClient(self.app) as client:
            self.actor(2)
            self.assertEqual(client.get(self.url).status_code,403)
            self.actor()
            for extra in ({'actor_id':2},{'client_id':2},{'path':'/private'},{'ocr_options':{}},{'enabled':'true'}):
                response=client.post(self.url,json={**body,**extra},headers={
                    'Origin':'http://testserver','X-Document-Register-Action':'reconciliation_jobs'})
                self.assertEqual(response.status_code,422)
                self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(before,self.base.snapshot())

    def test_explicit_enable_and_same_uuid_replay_have_one_receipt(self):
        body=self.payload()
        with TestClient(self.app) as client:
            self.actor()
            headers={'Origin':'http://testserver','X-Document-Register-Action':'reconciliation_jobs'}
            first=client.post(self.url,json=body,headers=headers)
            self.assertEqual(first.status_code,200,first.text)
            replay=client.post(self.url,json=body,headers=headers)
            self.assertEqual(replay.status_code,200,replay.text)
            self.assertTrue(replay.json()['replayed'])
            self.assertEqual(first.json()['revision'],replay.json()['revision'])
            self.assertFalse(first.json()['can_send'])
            self.assertFalse(first.json()['ready_for_submission'])
