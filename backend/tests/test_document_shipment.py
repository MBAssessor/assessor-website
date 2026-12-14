"""Selected reviewed shipment API and transactional regressions; private test DB only."""
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
import unittest
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select,event

from app.domain.document_register import shipment,goods,reviews,preview
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft,User
from app.models.document_ingest import DocumentIngest
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
import test_document_register_goods as fixtures


class ShipmentTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.DocumentRegisterGoodsTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fx=self.base.helper.fixture
        self.base.saved=reviews.apply_review(1,1,self.base.helper.apply_payload(self.base.saved))
        self.saved_goods=goods.save_goods(1,1,self.base.payload())
        self.invoice=next(d for d in self.base.saved['documents'] if d['document_kind']=='invoice')

    def payload(self,**updates):
        fields=[{'field':name,'value':value,'logical_document_id':self.invoice['logical_id'],'page':2,
                 'reason':'Synthetic original reviewed explicitly'} for name,value in
                [('currency','EUR'),('total_amount','0.3'),('gross_weight','3'),('net_weight','2.5'),('package_count','3')]]
        result={'request_id':str(uuid4()),'expected_revision':0,
            'expected_registry_revision':self.base.saved['revision'],'expected_goods_revision':self.saved_goods['revision'],
            'expected_source_fingerprint':self.saved_goods['source_fingerprint'],
            'line_ids':[d['line_id'] for d in self.saved_goods['lines']],
            'fields':fields,'reviewed':True,'reason':'Synthetic shipment scope checked'}
        result.update(updates);return result

    def snapshot(self):
        return self.base.helper.helper.snapshot()

    def test_additive_apply_preserves_every_other_key_and_originals(self):
        before=self.snapshot();state=shipment.apply_shipment(1,1,self.payload());after=self.snapshot()
        self.assertTrue(state['current']);self.assertEqual(state['revision'],1)
        self.assertEqual(len(state['applied']['lines']),1)
        self.assertFalse(state['ready_for_submission'] or state['handoff_available'])
        self.assertFalse(state['applied']['independently_verified'])
        data=deepcopy(after[0]);data.pop(shipment.KEY);data['summary'].pop('document_shipment')
        self.assertEqual(data,before[0]);self.assertEqual(before[1:3],after[1:3]);self.assertEqual(before[3]+1,after[3])

    def test_exact_replay_and_changed_intent_uuid(self):
        body=self.payload();first=shipment.apply_shipment(1,1,body);before=self.snapshot()
        replay=shipment.apply_shipment(1,1,body)
        self.assertTrue(replay['replayed']);self.assertEqual(first['operation_receipt'],replay['operation_receipt'])
        self.assertEqual(before,self.snapshot())
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            shipment.apply_shipment(1,1,{**body,'reason':'Another selected intent'})
        self.assertEqual(before,self.snapshot())

    def test_wrong_expected_revisions_rejected_without_write(self):
        before=self.snapshot()
        for change in ({'expected_revision':1},{'expected_goods_revision':2},
                       {'expected_registry_revision':1},{'expected_source_fingerprint':'0'*64}):
            with self.subTest(change=change),self.assertRaises(packages.DeclarationAttachmentConflictError):
                shipment.apply_shipment(1,1,self.payload(**change))
            self.assertEqual(before,self.snapshot())

    def test_strict_contract_no_approval_boolean_alias_or_duplicate_selection(self):
        body=self.payload()
        for update in ({'reviewed':False},{'reviewed':1},{'expected_revision':True},
                       {'fields':[body['fields'][0]]*2},{'line_ids':body['line_ids']*2},
                       {'ready_for_submission':True}):
            with self.subTest(update=update),self.assertRaises(ValidationError):
                shipment.ShipmentApplyIn.model_validate({**body,**update})
        for value in ('1,234','NaN','-1','1e3'):
            bad=deepcopy(body);bad['fields'][1]['value']=value
            with self.assertRaises(ValidationError):shipment.ShipmentApplyIn.model_validate(bad)

    def test_manual_source_page_and_confirmation_verified(self):
        before=self.snapshot()
        for change in ({'logical_document_id':str(uuid4())},{'page':1}):
            bad=self.payload();bad['fields'][0].update(change)
            with self.assertRaises(packages.DeclarationAttachmentConflictError):shipment.apply_shipment(1,1,bad)
            self.assertEqual(before,self.snapshot())

    def test_currency_total_and_masses_cannot_be_overridden_by_review(self):
        before=self.snapshot()
        for name,value in [('currency','USD'),('total_amount','0.4'),('gross_weight','2'),('net_weight','2.4')]:
            bad=self.payload();next(f for f in bad['fields'] if f['field']==name)['value']=value
            with self.subTest(name=name),self.assertRaises(packages.DeclarationAttachmentConflictError):
                shipment.apply_shipment(1,1,bad)
            self.assertEqual(before,self.snapshot())

    def test_other_scope_summary_not_overwritten(self):
        with self.fx.sessions() as db:
            d=db.get(OrderDraft,1);data=deepcopy(d.extracted_data);data['summary']['document_shipment']={'scope':'another_module'}
            d.extracted_data=data;db.commit()
        before=self.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):shipment.apply_shipment(1,1,self.payload())
        self.assertEqual(before,self.snapshot())

    def test_audit_failure_rolls_back_projection_and_history(self):
        before=self.snapshot()
        def fail(conn,cursor,statement,parameters,context,executemany):
            if statement.lstrip().lower().startswith('insert into audit_log'):raise RuntimeError('shipment audit failure')
        event.listen(self.fx.engine,'before_cursor_execute',fail)
        try:
            with self.assertRaisesRegex(RuntimeError,'shipment audit failure'):
                shipment.apply_shipment(1,1,self.payload())
        finally:event.remove(self.fx.engine,'before_cursor_execute',fail)
        self.assertEqual(before,self.snapshot())

    def test_goods_change_preserves_old_projection_and_revokes_current(self):
        body=self.payload();shipment.apply_shipment(1,1,body)
        original=self.snapshot()[0]['summary']['document_shipment']
        goods.save_goods(1,1,self.base.payload(expected_revision=1))
        state=shipment.inspect_shipment(1,1);self.assertFalse(state['current'])
        self.assertEqual(original,self.snapshot()[0]['summary']['document_shipment'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            shipment.build_shipment_proposal(1,1,{'expected_revision':1,'reviewed':True})
        replay=shipment.apply_shipment(1,1,body);self.assertTrue(replay['replayed']);self.assertFalse(replay['current'])

    def test_replay_receipt_survives_current_source_failure(self):
        body=self.payload();first=shipment.apply_shipment(1,1,body);before=self.snapshot()
        with patch.object(preview,'inspect_register_in_session',side_effect=packages.DeclarationAttachmentConflictError('source failed')):
            result=shipment.apply_shipment(1,1,body)
        self.assertTrue(result['replayed']);self.assertFalse(result['current'])
        self.assertEqual(result['operation_receipt'],first['operation_receipt']);self.assertEqual(before,self.snapshot())

    def test_projection_tamper_is_stale_not_repaired(self):
        shipment.apply_shipment(1,1,self.payload())
        with self.fx.sessions() as db:
            d=db.get(OrderDraft,1);data=deepcopy(d.extracted_data)
            data['summary']['document_shipment']['fields']['gross_weight']['value']='999';d.extracted_data=data;db.commit()
        before=self.snapshot();self.assertFalse(shipment.inspect_shipment(1,1)['current'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            shipment.build_shipment_proposal(1,1,{'expected_revision':1,'reviewed':True})
        self.assertEqual(before,self.snapshot())

    def test_actual_catalog_proposal_is_stable_and_no_db_write(self):
        shipment.apply_shipment(1,1,self.payload());before=self.snapshot()
        body={'expected_revision':1,'reviewed':True}
        first=shipment.build_shipment_proposal(1,1,body)
        self.assertEqual(first,shipment.build_shipment_proposal(1,1,body))
        self.assertEqual(before,self.snapshot());self.assertFalse(first['ready_for_submission'])
        self.assertEqual(first['initial_goods_identity'][0]['goods_id'],self.saved_goods['lines'][0]['line_id'])

    def test_summary_rebuild_preserves_reviewed_shipment_and_history(self):
        from app.domain.drafts.service import _build_draft_summary
        shipment.apply_shipment(1,1,self.payload());before=self.snapshot()[0]
        with self.fx.sessions() as db:_build_draft_summary(db,draft_id=1,actor_user_id=1)
        after=self.snapshot()[0]
        self.assertEqual(before['summary']['document_shipment'],after['summary']['document_shipment'])
        self.assertEqual(before[shipment.KEY],after[shipment.KEY])

    def test_same_uuid_concurrency_one_commit_one_replay_private_pg(self):
        if self.fx.engine.dialect.name!='postgresql':self.skipTest('Private PostgreSQL row-lock acceptance')
        body=self.payload();before=self.snapshot();barrier=threading.Barrier(2);results=[];errors=[]
        def work():
            try:
                barrier.wait(timeout=10);results.append(shipment.apply_shipment(1,1,deepcopy(body)))
            except Exception as exc:errors.append(exc)
        threads=[threading.Thread(target=work) for _ in range(2)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(timeout=25)
        self.assertTrue(all(not t.is_alive() for t in threads));self.assertEqual(errors,[])
        self.assertEqual(sorted(r['replayed'] for r in results),[False,True]);self.assertEqual(self.snapshot()[3],before[3]+1)

    def test_distinct_requests_same_revision_conflict_private_pg(self):
        if self.fx.engine.dialect.name!='postgresql':self.skipTest('Private PostgreSQL row-lock acceptance')
        first=self.payload();second={**deepcopy(first),'request_id':str(uuid4())};barrier=threading.Barrier(2);results=[]
        def work(body):
            try:
                barrier.wait(timeout=10);shipment.apply_shipment(1,1,body);results.append('success')
            except packages.DeclarationAttachmentConflictError:results.append('conflict')
        threads=[threading.Thread(target=work,args=(body,)) for body in (first,second)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(timeout=25)
        self.assertTrue(all(not t.is_alive() for t in threads));self.assertEqual(sorted(results),['conflict','success'])

    def test_wrong_client_refused_before_private_original_io(self):
        before=self.snapshot()
        with patch.object(preview,'verified_bytes',side_effect=AssertionError('private IO')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):shipment.apply_shipment(1,2,self.payload())
        self.assertEqual(before,self.snapshot())

    def test_http_origin_headers_receipt_and_session_checks(self):
        app=FastAPI();app.include_router(router,prefix='/api/admin/order_drafts')
        with self.fx.sessions() as db:
            actor=db.get(User,1);_=actor.role;db.expunge(actor)
        app.dependency_overrides[get_current_user]=lambda:actor
        url='/api/admin/order_drafts/1/document_register/shipment'
        with TestClient(app,base_url='http://testserver') as client:
            body=self.payload();self.assertEqual(client.post(url+'/apply',json=body).status_code,403)
            response=client.post(url+'/apply',json=body,headers={'Origin':'http://testserver','X-Document-Register-Action':'shipment'})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()['operation_receipt']['operation'],'shipment')
            self.assertEqual(response.headers['cache-control'],'no-store')
            p=client.post(url+'/proposal',json={'expected_revision':1,'reviewed':True},headers={'Origin':'http://testserver','X-Document-Register-Action':'shipment_proposal'})
            self.assertEqual(p.status_code,200,p.text)
            self.assertFalse(p.json()['ready_for_submission'])


if __name__=='__main__':unittest.main()
