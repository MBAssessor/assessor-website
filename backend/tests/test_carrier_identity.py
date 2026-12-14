from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4
import unittest
from sqlalchemy import select
from app.domain.document_register import carrier_identity as identity, carrier_decisions as decisions, carrier_preparation as prep
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft
from app.models.audit_log import AuditLog
import test_attachment_packages as fixtures

REF={'aliases':{'UZ':['Uzbekistan'],'LT':['Lithuania']}}
def observation(name='IBRATBEK EKO TRANS',country='UZBEKISTAN',address='Old street'):
    return {'fields':{k:{'value':v} for k,v in {'name':name,'country_name':country,'address':address}.items() if v}}
def official(name='IBRATBEK EKO TRANS',country='Uzbekistan',**kwargs):
    return {'results':[{'eori':'LTUZ0000000013933','tested':True,'passed':True,'stale':False,
       'receipt_id':'receipt','published_details':{'name':name,'country':country,'street':'New street'},**kwargs}]}
MATCH={'identification_number':'LTUZ0000000013933','party_snapshot':{'name':'IBRATBEK EKO TRANS'}}

class IdentityTests(unittest.TestCase):
 def compare(self,o=None,i=None): return identity.compare(o or observation(),MATCH,i or official(),REF)
 def test_changed_or_missing_address_passes_without_mutation(self):
  for fields in ({'street':'New street'},{}):
   i=official();i['results'][0]['published_details']={'name':'IBRATBEK EKO TRANS','country':'UZ',**fields}
   o=observation();before=deepcopy((o,i));r=self.compare(o,i)
   self.assertTrue(r['passed']);self.assertTrue(r['warnings']);self.assertFalse(r['address_blocks']);self.assertEqual((o,i),before)
 def test_only_case_and_punctuation_normalize(self):
  self.assertTrue(self.compare(observation(name='Ibratbek, EKO-TRANS.'))['passed'])
  for name in ('OTHER EKO TRANS','IBRATBEK TRANS','PE IBRATBEK EKO TRANS','IBRATBEK EKO TRANS 2'):
   self.assertFalse(self.compare(observation(name=name))['passed'])
 def test_missing_wrong_country_and_unpublished_name_require_operator(self):
  for o,i in [(observation(country=''),official()),(observation(country='LT'),official()),(observation(),official(name='')),(observation(),official(country=''))]:
   r=self.compare(o,i);self.assertFalse(r['passed']);self.assertTrue(r['requires_operator_confirmation'])
 def test_unavailable_stale_invalid_and_different_number_never_pass(self):
  for info in ({'results':[]},official(tested=False),official(stale=True),official(passed=False),{'results':[dict(official()['results'][0],eori='LTUZ0000000014710')]}):
   self.assertFalse(identity.compare(observation(),MATCH,info,REF)['passed'])
 def test_no_proposal_does_not_choose_a_valid_unrelated_official_result(self):
  self.assertFalse(identity.compare(observation(),None,official(),REF)['passed'])

def current():
 return {'scope_verified':True,'review_fingerprint':'a'*64,'source_document':{'document_id':1,'source_sha256':'b'*64,'page':1}}

class DecisionsTests(unittest.TestCase):
 def setUp(self):
  self.fx=fixtures.AttachmentPackageTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
  self.enterContext(patch.object(prep,'current_report',return_value=current()))
  self.enterContext(patch('app.domain.document_register.shipment_countries.reference',return_value=REF))
  self.body={'request_id':str(uuid4()),'action':'confirm','expected_revision':0,'expected_review_fingerprint':'a'*64,
      'reviewed':True,'name':'IBRATBEK EKO TRANS','country':'UZ','eori':'LTUZ0000000013933','reason':'Read original stamp'}
 def record(self,**changes):return decisions.record(1,1,{**self.body,**changes})
 def state(self):
  with self.fx.sessions() as db:
   d=db.get(OrderDraft,1);return deepcopy(d.extracted_data),len(list(db.scalars(select(AuditLog).where(AuditLog.event_type=='document_register.carrier.operator_decision'))))
 def test_save_repeat_and_history_preserve_source_snapshot_and_old_data(self):
  before,_=self.state();a=self.record();b=self.record();after,count=self.state()
  self.assertEqual(count,1);self.assertEqual(a['receipt_sha256'],b['receipt_sha256']);self.assertTrue(b['replayed'])
  self.assertEqual({k:v for k,v in after.items() if k!=decisions.KEY},before)
  with self.fx.sessions() as db:self.assertEqual(decisions.load(db.get(OrderDraft,1),1)['revision'],1)
 def test_cross_tenant_stale_revision_and_source_change_do_not_write(self):
  for changes in ({'expected_revision':1},{'expected_review_fingerprint':'c'*64}):
   with self.assertRaises(packages.DeclarationAttachmentConflictError):self.record(**changes)
  with self.assertRaises(packages.DeclarationAttachmentAccessError):decisions.record(1,2,self.body)
  self.assertEqual(self.state()[1],0)
 def test_reused_uuid_different_value_is_rejected(self):
  self.record()
  with self.assertRaises(packages.DeclarationAttachmentConflictError):self.record(name='Other carrier')
  self.assertEqual(self.state()[1],1)
 def test_audit_failure_rolls_back_entire_decision(self):
  before=self.state()
  with patch('app.services.audit.log_event_system',side_effect=RuntimeError('audit fail')),self.assertRaises(RuntimeError):self.record()
  self.assertEqual(self.state(),before)
 def test_missing_scope_invalid_country_and_revoke_without_decision_fail_closed(self):
  for changes in ({'country':'XX'},{'action':'revoke'},{'eori':'LT999999999999999'}):
   with self.assertRaises(packages.DeclarationAttachmentConflictError):self.record(**changes)
  with patch.object(prep,'current_report',return_value={**current(),'scope_verified':False}),self.assertRaises(packages.DeclarationAttachmentConflictError):self.record()
  self.assertEqual(self.state()[1],0)
 def test_decision_does_not_change_original_attachment_fingerprint(self):
  with self.fx.sessions() as db:
   d,docs,_=packages._context(db,1,1);before=packages._digest(packages._snapshot(d,docs))
  self.record()
  with self.fx.sessions() as db:
   d,docs,_=packages._context(db,1,1);self.assertEqual(packages._digest(packages._snapshot(d,docs)),before)
 def test_current_confirmation_is_separate_from_pass_and_source_change_invalidates(self):
  self.record()
  base={'source_document':current()['source_document'],'scope_verified':True,'resolution':None,'observation':None,'state':'source_unavailable','draft_id':1}
  with self.fx.sessions() as db,patch('app.services.eori_automation.inspect_information',return_value={'results':[]}):
   draft=db.get(OrderDraft,1)
   r=decisions.decorate(db,draft,1,deepcopy(base));fingerprint=r['review_fingerprint']
   # Construct a second real operator decision bound to the computed context.
  with patch.object(prep,'current_report',return_value={**current(),'review_fingerprint':fingerprint}):
   self.record(request_id=str(uuid4()),expected_revision=1,expected_review_fingerprint=fingerprint)
  with self.fx.sessions() as db,patch('app.services.eori_automation.inspect_information',return_value={'results':[]}):
   draft=db.get(OrderDraft,1);r=decisions.decorate(db,draft,1,deepcopy(base))
   self.assertEqual(r['state'],'operator_confirmed');self.assertFalse(r['identity_check']['passed'])
   changed=deepcopy(base);changed['source_document']['source_sha256']='d'*64
   r=decisions.decorate(db,draft,1,changed);self.assertEqual(r['state'],'requires_operator_confirmation');self.assertFalse(r['operator_decision']['current'])
 def test_tampered_history_is_not_trusted(self):
  self.record()
  with self.fx.sessions() as db:
   d=db.get(OrderDraft,1);v=deepcopy(d.extracted_data);v[decisions.KEY]['entries'][0]['request']['name']='FORGED';d.extracted_data=v;db.commit()
  with self.fx.sessions() as db,self.assertRaises(packages.DeclarationAttachmentConflictError):decisions.load(db.get(OrderDraft,1),1)
 def test_closed_payload_requires_real_explicit_review(self):
  for changes in ({'reviewed':False},{'expected_revision':True},{'automatic':True},{'name':'line\nbreak'}):
   with self.assertRaises(ValueError):decisions.DecisionIn.model_validate({**self.body,**changes})

 def test_revoke_retains_prior_decision_and_rejects_other_employee_stale_revision(self):
  self.record()
  with self.assertRaises(packages.DeclarationAttachmentConflictError):self.record(request_id=str(uuid4()))
  self.record(request_id=str(uuid4()),action='revoke',expected_revision=1)
  with self.fx.sessions() as db:
   history=decisions.load(db.get(OrderDraft,1),1)
   self.assertEqual([e['request']['action'] for e in history['entries']],['confirm','revoke'])
  self.assertEqual(self.state()[1],2)

class DecisionRouteTests(unittest.TestCase):
 def setUp(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from app.api.v1.endpoints import document_register as routes
  from app.core.deps import get_current_user
  from types import SimpleNamespace
  self.app=FastAPI();self.app.include_router(routes.router,prefix='/api/admin/order_drafts')
  self.app.dependency_overrides[get_current_user]=lambda:SimpleNamespace(id=1,client_id=1,role=SimpleNamespace(name='admin'))
  self.client=TestClient(self.app)
  self.body={'request_id':str(uuid4()),'action':'confirm','expected_revision':0,'expected_review_fingerprint':'a'*64,'reviewed':True,
      'name':'Synthetic Carrier','country':'UZ','eori':'LTUZ0000000013933','reason':'Read stamp'}
 def test_bad_origin_action_and_payload_rejected_before_write(self):
  with patch.object(decisions,'record') as writer:
   for headers in ({},{'Origin':'https://other.invalid','X-Document-Register-Action':'carrier_decision'},{'Origin':'http://testserver'}):
    r=self.client.post('/api/admin/order_drafts/1/document_register/carrier/decision',json=self.body,headers=headers)
    self.assertEqual(r.status_code,403);self.assertEqual(r.headers.get('cache-control'),'no-store')
   r=self.client.post('/api/admin/order_drafts/1/document_register/carrier/decision',json={**self.body,'client_id':2},headers={'Origin':'http://testserver','X-Document-Register-Action':'carrier_decision'})
   self.assertEqual(r.status_code,422);writer.assert_not_called()
 def test_authenticated_route_keeps_no_store_and_actor_identity(self):
  with patch.object(decisions,'record',return_value={'saved':True,'receipt_sha256':'d'*64}) as writer:
   r=self.client.post('/api/admin/order_drafts/1/document_register/carrier/decision',json=self.body,headers={'Origin':'http://testserver','X-Document-Register-Action':'carrier_decision'})
   self.assertEqual(r.status_code,200);self.assertEqual(r.headers.get('cache-control'),'no-store');self.assertEqual(writer.call_args.args[:2],(1,1))
 def test_get_uses_read_only_inspector_and_no_store(self):
  with patch.object(decisions,'inspect_case',return_value={'draft_id':1,'state':'requires_operator_confirmation'}) as reader:
   r=self.client.get('/api/admin/order_drafts/1/document_register/carrier')
   self.assertEqual(r.status_code,200);self.assertEqual(r.headers.get('cache-control'),'no-store');reader.assert_called_once_with(1,1)

if __name__=='__main__':unittest.main()
