from copy import deepcopy
import os
import threading
from uuid import uuid4
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import event,text
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import mass_apply, mass_proposal, form_preflight
from app.models import DraftDocument,OrderDraft
import test_preparation_mass_proposal as fixtures


class MassApplyTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.MassProposalTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fixture=self.base.fixture;self.record_id=self.base.record_id

    def request(self):
        payload=self.base.payload();preview=self.base.preview(payload)
        return {**payload,"request_id":str(uuid4()),"expected_proposal_fingerprint":preview["proposal_fingerprint"],"reviewed_placements":True}

    def apply(self,payload=None,actor=1):
        return mass_apply.apply_mass_proposal(1,actor,self.record_id,**(payload or self.request()))

    def snapshot(self):
        with self.fixture.sessions() as db:
            return {"datasets":[tuple(x) for x in db.execute(text('SELECT id,version_no,dataset_json,dataset_sha256 FROM record_datasets ORDER BY id'))],
                    "audit":db.execute(text('SELECT COUNT(*) FROM audit_log')).scalar_one(),
                    "draft":deepcopy(db.get(OrderDraft,1).extracted_data)}

    def test_new_version_preserves_old_source_and_unrelated_fields_and_records_proof(self):
        request=self.request();before=self.snapshot();result=self.apply(request);after=self.snapshot()
        self.assertEqual(after["datasets"][:-1],before["datasets"])
        self.assertEqual(len(after["datasets"]),len(before["datasets"])+1)
        self.assertEqual(after["audit"],before["audit"]+1)
        old=form_preflight._dataset(before["datasets"][-1][2],before["datasets"][-1][3])
        new=form_preflight._dataset(after["datasets"][-1][2],after["datasets"][-1][3])
        expected=deepcopy(old)
        nodes,_=mass_proposal._targets(expected["metadata"]["declaration_template"])
        leaf=next((n for n in nodes[1]["children"] if n["tag"]=="netMass"),None)
        if leaf is None:nodes[1]["children"].append({"tag":"netMass","text":"1.25","children":[]})
        else:leaf["text"]="1.25"
        expected["metadata"]["template_review_required"]=True
        proof=new["metadata"].pop(mass_apply.PROOF_KEY)
        self.assertEqual(new,expected)
        self.assertEqual(proof["source_dataset_id"],request["expected_dataset_id"])
        self.assertEqual(proof["placements"][0]["source"]["raw_value"],"1,25")
        self.assertEqual(proof["placements"][0]["source"]["coordinate"],"D2")
        self.assertEqual(proof["placements"][0]["reason"],request["placements"][0]["reason"])
        self.assertEqual({k:v for k,v in after["draft"].items() if k!=mass_apply.LEDGER_KEY},before["draft"])
        self.assertTrue(result["changed"]);self.assertEqual(result["version_no"],3)
        for key in ("replayed","business_rules_checked","ready_for_submission","handoff_available"):
            self.assertIs(result[key],False)

    def test_exact_replay_read_only_changed_uuid_intent_and_later_version_rejected(self):
        request=self.request();first=self.apply(request);before=self.snapshot()
        replay=self.apply(request);self.assertTrue(replay["replayed"]);self.assertFalse(replay["changed"])
        self.assertEqual(replay["dataset_id"],first["dataset_id"]);self.assertEqual(self.snapshot(),before)
        bad=deepcopy(request);bad["placements"][0]["reason"]="Changed intent"
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(bad)
        bad=deepcopy(request);bad["request_id"]=str(uuid4())
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(bad)
        self.base.helper.modify_latest(lambda d:d["metadata"].update(unrelated="new"),version=4)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(request)

    def test_actual_audit_insert_failure_rolls_back_version_receipt_and_retry(self):
        request=self.request();before=self.snapshot()
        def fail(_c,_cur,statement,_p,_ctx,_many):
            if statement.lstrip().upper().startswith('INSERT INTO AUDIT_LOG'):
                raise RuntimeError('synthetic mass audit failure')
        event.listen(self.fixture.engine,'before_cursor_execute',fail)
        try:
            with self.assertRaisesRegex(RuntimeError,'synthetic mass audit'):self.apply(request)
        finally:event.remove(self.fixture.engine,'before_cursor_execute',fail)
        self.assertEqual(self.snapshot(),before)
        self.assertTrue(self.apply(request)["changed"])

    def test_source_drift_after_insert_rolls_back_everything(self):
        request=self.request();before=self.snapshot();real=mass_apply._fresh_sources
        def drift(db,*args,**kwargs):
            doc=db.get(DraftDocument,1);doc.filename='changed-inside-transaction.xlsx';db.flush()
            return real(db,*args,**kwargs)
        with patch.object(mass_apply,'_fresh_sources',side_effect=drift):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(request)
        self.assertEqual(self.snapshot(),before)

    def test_stale_preview_and_explicit_review_are_required(self):
        request=self.request();before=self.snapshot()
        for key,value in [('expected_proposal_fingerprint','a'*64),('expected_line_choices_revision',2),('expected_dataset_sha256','a'*64)]:
            bad=deepcopy(request);bad[key]=value
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(bad)
        for value in [False,1,'true']:
            bad=deepcopy(request);bad['reviewed_placements']=value
            with self.assertRaises(ValidationError):mass_apply.MassApplyIn.model_validate(bad)
        self.assertEqual(self.snapshot(),before)
        with patch.object(mass_proposal,'_preview_in_session',side_effect=AssertionError('source read')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):self.apply(request,actor=2)

    def test_noop_equal_mass_keeps_original_literal_and_creates_no_receipt(self):
        def equal(ship,item):
            node=next(n for n in item['children'] if n['tag']=='netMass');node['text']='+01.2500'
        self.base.mutate_item(equal)
        request=self.request();before=self.snapshot();result=self.apply(request)
        self.assertFalse(result['changed'] or result['replayed']);self.assertEqual(self.snapshot(),before)

    def test_corrupt_apply_receipt_or_source_on_replay_fails_closed(self):
        request=self.request();self.apply(request)
        before=self.snapshot()['draft']
        with self.fixture.sessions() as db:
            draft=db.get(OrderDraft,1);data=deepcopy(before)
            item=data[mass_apply.LEDGER_KEY]['entries'][0];item['contract_version']=True
            item['receipt_sha256']=packages._digest({k:v for k,v in item.items() if k!='receipt_sha256'})
            draft.extracted_data=data;db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(request)
        with self.fixture.sessions() as db:
            draft=db.get(OrderDraft,1);data=deepcopy(before)
            data[mass_apply.LEDGER_KEY]['entries'][0]['proof']['actor_id']=999
            item=data[mass_apply.LEDGER_KEY]['entries'][0]
            item['receipt_sha256']=packages._digest({k:v for k,v in item.items() if k!='receipt_sha256'})
            draft.extracted_data=data;db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(request)

    def test_replay_rechecks_source_and_does_not_create_any_version(self):
        request=self.request();self.apply(request)
        with self.fixture.sessions() as db:
            db.get(DraftDocument,1).filename='changed-on-replay.xlsx';db.commit()
        before=self.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(request)
        self.assertEqual(self.snapshot(),before)

    @unittest.skipIf(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'),'PostgreSQL retains record lock; SQLite late-state regression')
    def test_replay_final_source_refresh_cannot_return_archived_record(self):
        request=self.request();self.apply(request);real=mass_apply._fresh_sources;calls=[0]
        def archive(db,*args,**kwargs):
            value=real(db,*args,**kwargs);calls[0]+=1
            if calls[0]==2:
                with self.fixture.sessions() as other:
                    other.execute(text('UPDATE records SET is_archived=:v WHERE id=:id'),{'v':True,'id':self.record_id})
                    other.commit()
            return value
        with patch.object(mass_apply,'_fresh_sources',side_effect=archive):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.apply(request)

    def test_mixed_net_and_gross_changes_only_selected_fields(self):
        from app.domain.preparation import invoice_lines,line_choices
        lines=invoice_lines.inspect_invoice_lines(1,1);c=lines['candidates'][0]
        o=next(o for o in c['value_proposals']['numeric_observations'] if o['field']=='gross_weight')
        journal=line_choices.record_line_choices(1,1,request_id=str(uuid4()),expected_revision=1,
            expected_line_evidence_fingerprint=lines['line_evidence_fingerprint'],reviewed_values=True,
            selections=[{'candidate_id':c['candidate_id'],'observation_id':o['id'],'notation':'decimal_dot','reason':'Reviewed gross source'}])
        payload=self.base.payload();payload['expected_line_choices_revision']=2
        receipt=journal['entries'][-1]['receipt']
        payload['placements'].append({**payload['placements'][0],'receipt_sha256':receipt['receipt_sha256'],
            'observation_id':o['id'],'reason':'Gross source matches the same item'})
        preview=self.base.preview(payload)
        request={**payload,'request_id':str(uuid4()),'expected_proposal_fingerprint':preview['proposal_fingerprint'],'reviewed_placements':True}
        self.assertTrue(self.apply(request)['changed'])
        last=self.snapshot()['datasets'][-1];data=form_preflight._dataset(last[2],last[3])
        nodes,_=mass_proposal._targets(data['metadata']['declaration_template'])
        self.assertEqual(form_preflight._leaf(nodes[1],('netMass',),'GoodsItem'),'1.25')
        self.assertEqual(form_preflight._leaf(nodes[1],('grossMass',),'GoodsItem'),'2.50')
        self.assertEqual(data['goods_items'],[])

    @unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'),'private PostgreSQL row-lock test')
    def test_two_concurrent_different_requests_cannot_create_two_versions(self):
        request=self.request();second={**request,'request_id':str(uuid4())}
        barrier=threading.Barrier(2);results=[];conflicts=[];errors=[]
        def run(payload):
            try:barrier.wait(timeout=5);results.append(self.apply(payload))
            except packages.DeclarationAttachmentConflictError as exc:conflicts.append(str(exc))
            except Exception as exc:errors.append(exc)
        threads=[threading.Thread(target=run,args=(p,)) for p in (request,second)]
        for t in threads:t.start()
        for t in threads:t.join(25)
        self.assertFalse(any(t.is_alive() for t in threads))
        if errors:raise errors[0]
        self.assertEqual(len(results),1);self.assertEqual(len(conflicts),1)
        self.assertEqual(len(self.snapshot()['datasets']),3)
