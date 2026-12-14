from copy import deepcopy
import hashlib,json,os,threading,unittest
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import event,text
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import mass_apply,mass_proposal,form_preflight,invoice_lines,line_choices
from app.models import DraftDocument
import test_preparation_mass_apply as fixtures


class MassRebindTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.MassApplyTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fixture=self.base.fixture;self.record_id=self.base.record_id

    def request(self,receipt=None,field='net_weight'):
        payload=self.base.base.payload()
        journal=line_choices.inspect_line_choices(1,1)
        payload['expected_line_choices_revision']=journal['revision']
        if receipt:
            choice=next(c for c in receipt['choices'] if c['field']==field)
            payload['placements']=[{**payload['placements'][0],'receipt_sha256':receipt['receipt_sha256'],
                'observation_id':choice['observation_id'],'reason':'Explicit current-source provenance review'}]
        preview=self.base.base.preview(payload)
        return {**payload,'request_id':str(uuid4()),'expected_proposal_fingerprint':preview['proposal_fingerprint'],'reviewed_placements':True}

    def rebind(self,request=None,actor=1):
        return mass_apply.rebind_mass_proposal(1,actor,self.record_id,**(request or self.request()))

    def report(self):return self.base.base.helper.inspect()
    def current_choices(self,fields):
        lines=invoice_lines.inspect_invoice_lines(1,1);candidate=lines['candidates'][0]
        selections=[]
        for field in fields:
            obs=next(o for o in candidate['value_proposals']['numeric_observations'] if o['field']==field)
            selections.append({'candidate_id':candidate['candidate_id'],'observation_id':obs['id'],
                'notation':'decimal_comma' if field=='net_weight' else 'decimal_dot','reason':'Current source explicitly reviewed'})
        state=line_choices.inspect_line_choices(1,1)
        journal=line_choices.record_line_choices(1,1,request_id=str(uuid4()),expected_revision=state['revision'],
            expected_line_evidence_fingerprint=lines['line_evidence_fingerprint'],reviewed_values=True,selections=selections)
        return journal['entries'][-1]['receipt']

    def rename(self):
        with self.fixture.sessions() as db:db.get(DraftDocument,1).filename='current-source-renamed.xlsx';db.commit()

    def test_equal_manual_literal_can_be_explicitly_bound_without_changing_tree(self):
        self.base.base.mutate_item(lambda ship,item:next(n for n in item['children'] if n['tag']=='netMass').update(text='+01.2500'))
        request=self.request();before=self.base.snapshot()
        self.assertFalse(self.base.apply(request)['changed']);self.assertEqual(self.base.snapshot(),before)
        result=self.rebind(request);after=self.base.snapshot();self.assertEqual(after['datasets'][:-1],before['datasets'])
        old=form_preflight._dataset(before['datasets'][-1][2],before['datasets'][-1][3])
        new=form_preflight._dataset(after['datasets'][-1][2],after['datasets'][-1][3])
        proof=new['metadata'].pop(mass_apply.PROOF_KEY);expected=deepcopy(old);expected['metadata']['template_review_required']=True
        self.assertEqual(new,expected);self.assertEqual(proof['scope'],'goods_item_mass_provenance_rebind_only')
        self.assertTrue(result['changed']);self.assertFalse(result['ready_for_submission'])
        self.assertEqual(self.report()['mass_source_freshness']['items'][0]['saved_literal'],'+01.2500')

    def test_stale_source_recovery_replay_and_cross_endpoint_uuid_binding(self):
        original=self.base.request();self.base.apply(original);self.rename()
        self.assertEqual(self.report()['mass_source_freshness']['state'],'stale')
        receipt=self.current_choices(['net_weight']);request=self.request(receipt);result=self.rebind(request)
        self.assertEqual(self.report()['mass_source_freshness']['state'],'current');before=self.base.snapshot()
        self.assertTrue(self.rebind(request)['replayed']);self.assertEqual(self.base.snapshot(),before)
        self.assertEqual(result['dataset_id'],self.rebind(request)['dataset_id'])
        for action,payload in [(self.base.apply,request),(self.rebind,original)]:
            with self.assertRaises(packages.DeclarationAttachmentConflictError):action(payload)
        changed=deepcopy(request);changed['placements'][0]['reason']='Different intent'
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.rebind(changed)

    def test_partial_rebind_keeps_unselected_stale_mass_and_blocker(self):
        receipt=self.current_choices(['net_weight','gross_weight']);request=self.request(receipt)
        gross=next(c for c in receipt['choices'] if c['field']=='gross_weight')
        request['placements'].append({**request['placements'][0],'observation_id':gross['observation_id']})
        preview=self.base.base.preview({k:v for k,v in request.items() if k not in {'request_id','expected_proposal_fingerprint','reviewed_placements'}})
        request['expected_proposal_fingerprint']=preview['proposal_fingerprint'];self.base.apply(request)
        self.rename();receipt=self.current_choices(['net_weight','gross_weight'])
        self.rebind(self.request(receipt));report=self.report();items={i['field']:i for i in report['mass_source_freshness']['items']}
        self.assertEqual(items['net_weight']['state'],'current');self.assertEqual(items['gross_weight']['state'],'stale')
        self.assertIn('mass_sources_require_review',report['blockers'])
        self.rebind(self.request(receipt,'gross_weight'));self.assertEqual(self.report()['mass_source_freshness']['state'],'current')

    def test_proposed_or_mixed_values_are_never_rebound(self):
        before=self.base.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.rebind()
        self.assertEqual(self.base.snapshot(),before)

    def test_audit_insert_failure_rolls_back_provenance_and_version_then_retry(self):
        self.base.apply();request=self.request();before=self.base.snapshot()
        def fail(_c,_cur,s,_p,_ctx,_many):
            if s.lstrip().upper().startswith('INSERT INTO AUDIT_LOG'):raise RuntimeError('synthetic rebind audit failure')
        event.listen(self.fixture.engine,'before_cursor_execute',fail)
        try:
            with self.assertRaisesRegex(RuntimeError,'synthetic rebind'):self.rebind(request)
        finally:event.remove(self.fixture.engine,'before_cursor_execute',fail)
        self.assertEqual(self.base.snapshot(),before);self.assertTrue(self.rebind(request)['changed'])

    def test_source_drift_after_insert_and_foreign_actor_reject_without_writes(self):
        self.base.apply();request=self.request();before=self.base.snapshot();real=mass_apply._fresh_sources
        def drift(db,*args,**kwargs):
            db.get(DraftDocument,1).filename='changed-inside-transaction.xlsx';db.flush();return real(db,*args,**kwargs)
        with patch.object(mass_apply,'_fresh_sources',side_effect=drift):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.rebind(request)
        self.assertEqual(self.base.snapshot(),before)
        with patch.object(mass_proposal,'_preview_in_session',side_effect=AssertionError('source read')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):self.rebind(request,actor=2)

    def test_invalid_historical_metadata_is_unavailable_not_exception_and_cannot_rebind(self):
        self.base.apply();request=self.request()
        with self.fixture.sessions() as db:
            row=db.execute(text('SELECT id,dataset_json FROM record_datasets WHERE record_id=:rid AND version_no=2'),{'rid':self.record_id}).one()
            original=json.loads(row[1]);original['metadata']=[];encoded=json.dumps(original,ensure_ascii=False,sort_keys=True)
            db.execute(text('UPDATE record_datasets SET dataset_json=:data,dataset_sha256=:sha WHERE id=:id'),
                {'data':encoded,'sha':hashlib.sha256(encoded.encode()).hexdigest(),'id':row[0]});db.commit()
        self.assertEqual(self.report()['mass_source_freshness']['state'],'unavailable')
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.rebind(request)

    @unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'),'private PostgreSQL row-lock test')
    def test_concurrent_rebind_requests_create_only_one_version(self):
        self.base.apply();request=self.request();second={**request,'request_id':str(uuid4())}
        barrier=threading.Barrier(2);results=[];conflicts=[];errors=[]
        def run(payload):
            try:barrier.wait(timeout=5);results.append(self.rebind(payload))
            except packages.DeclarationAttachmentConflictError as exc:conflicts.append(str(exc))
            except Exception as exc:errors.append(exc)
        threads=[threading.Thread(target=run,args=(p,)) for p in (request,second)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(25)
        self.assertFalse(any(t.is_alive() for t in threads))
        if errors:raise errors[0]
        self.assertEqual((len(results),len(conflicts)),(1,1));self.assertEqual(len(self.base.snapshot()['datasets']),4)
