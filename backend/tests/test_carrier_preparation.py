from copy import deepcopy
from unittest.mock import patch
import unittest
from sqlalchemy import select
from app.domain.document_register import carrier_preparation as c
from app.domain.declarations import attachment_packager as packages
from app.models.order_draft import OrderDraft
from app.models.audit_log import AuditLog
import test_attachment_packages as fixtures

def tree(eori='',name=''):
 return {'tag':'Declaration','children':[{'tag':'GoodsShipment','children':[{'tag':'Consignment','children':[{'tag':'Carrier','children':[{'tag':'identificationNumber','children':[],'text':eori},{'tag':'name','children':[],'text':name}]}]}]}]}
def report(state='matched'):
 r={'version':'carrier_preparation_v1','report_fingerprint':'a'*64,'binding':{'shipment_revision':2},'state':state,'reason':'test','question_draft':None,'resolution':None}
 if state=='matched':r['resolution']={'proposal':{'identification_number':'PL123456789','party_snapshot':{'name':'Synthetic Carrier'}}}
 if state=='not_found':r['question_draft']={'text':'Prašome pateikti vežėjo EORI. Šaltinis CMR TEST.', 'requested_fields':['carrier_eori']}
 return r
class ProjectionTests(unittest.TestCase):
 def test_matched_is_only_carrier_never_exporter_or_declarant(self):
  original={'declaration':tree(),'other':{'preserved':True}};before=deepcopy(original)
  spec=tree();
  def mark(n):
   n['system']=False
   for ch in n['children']:mark(ch)
  mark(spec)
  with patch.object(c,'profile',return_value={'tree':spec}),patch.object(c,'inspect',return_value={'partial':True}):r=c.apply_to_proposal(original,report())
  self.assertEqual(original,before);self.assertEqual(c._node(r['declaration'],c.PATH)[0]['text'],'PL123456789')
  self.assertEqual(r['other'],before['other']);self.assertIn('projected_fields',r['carrier_preparation'])
 def test_different_existing_carrier_preserved(self):
  for key in ('eori','name'):
   original={'declaration':tree(**{key:'OTHER'})};r=c.apply_to_proposal(original,report())
   self.assertEqual(r['declaration'],original['declaration']);self.assertEqual(r['carrier_preparation']['state'],'conflict')
 def test_duplicate_carrier_group_never_overwrites(self):
  original={'declaration':tree()};con=c._node(original['declaration'],c.PATH[:-2])[0];con['children'].append(deepcopy(con['children'][0]))
  self.assertEqual(c.apply_to_proposal(original,report())['carrier_preparation']['state'],'conflict')
 def test_missing_or_unavailable_never_creates_carrier(self):
  for state in ('not_found','ambiguous','registry_unavailable','source_unavailable'):
   original={'declaration':tree()};self.assertEqual(c.apply_to_proposal(original,report(state))['declaration'],original['declaration'])
 def test_prepare_closed_dto(self):
  valid={'expected_report_fingerprint':'a'*64,'expected_shipment_revision':2};c.CarrierPrepareIn.model_validate(valid)
  for changes in ({'client_id':99},{'question':'injected'},{'expected_shipment_revision':True},{'expected_report_fingerprint':'x'}):
   with self.assertRaises(ValueError):c.CarrierPrepareIn.model_validate({**valid,**changes})
class QuestionTransactionTests(unittest.TestCase):
 def setUp(self):
  self.fx=fixtures.AttachmentPackageTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
  self.request={'expected_report_fingerprint':'a'*64,'expected_shipment_revision':2}
 def count(self):
  with self.fx.sessions() as db:return len(list(db.scalars(select(AuditLog).where(AuditLog.event_type=='preparation_clarification_created'))))
 def test_question_saved_once_and_duplicate_retains_history(self):
  with patch.object(c,'current_report',return_value=report('not_found')):
   a=c.prepare_question(1,1,self.request);b=c.prepare_question(1,1,self.request)
  self.assertFalse(a['sent']);self.assertEqual(a,b);self.assertEqual(a['question']['revision'],1);self.assertEqual(self.count(),1)
  with self.fx.sessions() as db:
   data=db.get(OrderDraft,1).extracted_data
   self.assertEqual(data['summary']['invoice']['total_amount'],'1.00');self.assertEqual(len(data['_preparation_clarifications']['items']),1)
 def test_stale_report_and_final_race_do_not_write(self):
  for sequence in ([report('not_found')], [report('not_found'),{**report('not_found'),'report_fingerprint':'b'*64}]):
   request=self.request if len(sequence)>1 else {**self.request,'expected_shipment_revision':1}
   with patch.object(c,'current_report',side_effect=sequence),self.assertRaises(packages.DeclarationAttachmentConflictError):c.prepare_question(1,1,request)
  self.assertEqual(self.count(),0)
 def test_registry_unavailable_does_not_create_question(self):
  with patch.object(c,'current_report',return_value=report('registry_unavailable')):r=c.prepare_question(1,1,self.request)
  self.assertIsNone(r['question']);self.assertEqual(self.count(),0)
 def test_wrong_tenant_denied_before_report(self):
  with patch.object(c,'current_report') as lookup,self.assertRaises(packages.DeclarationAttachmentAccessError):c.prepare_question(1,2,self.request)
  lookup.assert_not_called();self.assertEqual(self.count(),0)
 def test_audit_failure_rolls_back_internal_task(self):
  with patch.object(c,'current_report',return_value=report('not_found')),patch('app.domain.preparation.clarifications.packages.log_event_system',side_effect=RuntimeError('audit unavailable')),self.assertRaises(RuntimeError):c.prepare_question(1,1,self.request)
  with self.fx.sessions() as db:self.assertNotIn('_preparation_clarifications',db.get(OrderDraft,1).extracted_data)

class RouteTests(unittest.TestCase):
 def setUp(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from app.api.v1.endpoints import document_register as routes
  from app.core.deps import get_current_user
  from types import SimpleNamespace
  self.app=FastAPI();self.app.include_router(routes.router,prefix='/api/admin/order_drafts')
  self.app.dependency_overrides[get_current_user]=lambda:SimpleNamespace(id=1,client_id=1,role=SimpleNamespace(name='admin'))
  self.client=TestClient(self.app)
  self.headers={'Origin':'http://testserver','X-Document-Register-Action':'carrier_prepare'}
  self.body={'expected_report_fingerprint':'a'*64,'expected_shipment_revision':2}
 def test_origin_and_action_required_before_calling_writer(self):
  with patch.object(c,'prepare_question') as writer:
   for headers in ({},{'Origin':'https://outside.invalid','X-Document-Register-Action':'carrier_prepare'},{'Origin':'http://testserver'}):
    response=self.client.post('/api/admin/order_drafts/1/document_register/carrier/prepare',json=self.body,headers=headers)
    self.assertEqual(response.status_code,403);self.assertEqual(response.headers.get('cache-control'),'no-store')
   writer.assert_not_called()
 def test_unknown_payload_never_reaches_writer(self):
  with patch.object(c,'prepare_question') as writer:
   response=self.client.post('/api/admin/order_drafts/1/document_register/carrier/prepare',json={**self.body,'eori':'PL123'},headers=self.headers)
   self.assertEqual(response.status_code,422);self.assertEqual(response.headers.get('cache-control'),'no-store');writer.assert_not_called()
 def test_authorized_internal_prepare_has_no_store_response(self):
  with patch.object(c,'prepare_question',return_value={'sent':False,'question':None}) as writer:
   response=self.client.post('/api/admin/order_drafts/1/document_register/carrier/prepare',json=self.body,headers=self.headers)
   self.assertEqual(response.status_code,200);self.assertFalse(response.json()['sent']);writer.assert_called_once()
   self.assertEqual(response.headers.get('cache-control'),'no-store')
