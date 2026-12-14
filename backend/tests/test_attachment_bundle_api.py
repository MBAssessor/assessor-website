from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch
import unittest
from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from app.api.v1.endpoints import document_register as routes
from app.core.deps import get_current_user


class BundleAPITests(unittest.TestCase):
    def setUp(self):
        self.app=FastAPI();self.app.include_router(routes._attachment_bundle_router,prefix='/drafts')
        self.user=SimpleNamespace(id=1,role=SimpleNamespace(name='admin'))
        self.app.dependency_overrides[get_current_user]=lambda:self.user
        self.client=TestClient(self.app,base_url='http://testserver');self.addCleanup(self.client.close)
        self.path='/drafts/22/document_register/attachment_bundle'
        self.payload={'request_id':str(uuid4()),'record_id':1,'expected_dataset_id':14,'expected_binding_fingerprint':'a'*64}
        self.headers={'Origin':'http://testserver','X-Document-Register-Action':'attachment_bundle'}

    def test_origin_and_disabled_gate_reject_without_preparation(self):
        with patch.object(routes.attachment_bundle,'prepare_bundle') as prepare:
            self.assertEqual(self.client.post(self.path,json=self.payload).status_code,403)
            with patch.object(routes.settings,'D2_DOCUMENT_JOBS_ENABLED',False):
                response=self.client.post(self.path,json=self.payload,headers=self.headers)
                self.assertEqual(response.status_code,503);self.assertEqual(response.headers['cache-control'],'no-store')
            prepare.assert_not_called()

    def test_staff_route_and_service_result_preserve_no_send(self):
        result={'current':True,'can_send':False,'approved':False,'manifest':{'dataset_id':14}}
        with patch.object(routes.attachment_bundle,'prepare_bundle',return_value=result) as prepare, \
             patch.object(routes.settings,'D2_DOCUMENT_JOBS_ENABLED',True):
            response=self.client.post(self.path,json=self.payload,headers=self.headers)
        self.assertEqual(response.status_code,200);self.assertFalse(response.json()['can_send'])
        self.assertEqual(response.headers['x-content-type-options'],'nosniff')
        self.assertEqual(prepare.call_args.args[:2],(22,1))

    def test_malformed_request_foreign_role_and_invalid_record_are_no_store(self):
        response=self.client.post(self.path,json={**self.payload,'approved':True},headers=self.headers)
        self.assertEqual(response.status_code,422);self.assertEqual(response.headers['cache-control'],'no-store')
        response=self.client.get(self.path+'?record_id=0')
        self.assertEqual(response.status_code,422)
        self.user.role.name='client'
        response=self.client.get(self.path+'?record_id=1')
        self.assertEqual(response.status_code,403);self.assertEqual(response.headers['cache-control'],'no-store')

    def test_state_read_is_metadata_only(self):
        with patch.object(routes.attachment_bundle,'inspect_bundle',return_value={'current':False,'can_send':False}) as read, \
             patch.object(routes.attachment_bundle,'prepare_bundle') as prepare:
            response=self.client.get(self.path+'?record_id=1')
        self.assertEqual(response.status_code,200);self.assertFalse(response.json()['current'])
        read.assert_called_once_with(22,1,1);prepare.assert_not_called()
