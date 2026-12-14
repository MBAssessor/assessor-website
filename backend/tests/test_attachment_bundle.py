from copy import deepcopy
from hashlib import sha256
from uuid import uuid4
import unittest
from unittest.mock import patch

from app.domain.document_register import attachment_bundle as bundle
from app.domain.declarations import attachment_packager as packages
from app.domain.declarations.attachment_schemas import AttachmentPlanIn
from app.models import OrderDraft, AuditLog
import test_attachment_packages as fixtures


class BundlePGTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.AttachmentPackageTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.fp='a'*64;self.data=b'%PDF-synthetic';self.job=str(uuid4())
        self.plan=AttachmentPlanIn.model_validate({'declaration_version':'same-record-v14','lrn':'TEST',
            'references':[{'kind':'supporting','logical_type':'INV','code':'N380','number':'INV-1',
                           'files':[{'document_id':1,'pages':[1]}]}]})
        self.entry={'job_id':self.job,'document_id':1,'source_sha256':'b'*64,'pages':[1],
            'source_current':True,'state':'needs_review','copy_profile':'page_parts_2500k_v1',
            'parts':[{'part_number':1,'part_count':1,'pages':[1],'size':len(self.data),'sha256':sha256(self.data).hexdigest()}]}
        self.observed={'record':{'record_id':1,'latest_dataset_id':14,'dataset_sha256':'c'*64,'latest_version_no':14,
                                'archived':False,'mrn':None,'status':'draft','lrn':'TEST'},
            'source_current':True,'source_fingerprint':'d'*64,'registry_revision':4,'registry_sha256':'e'*64,
            'policy':{'current':True,'plan_fingerprint':'f'*64},'copies':[self.entry],
            'xml':{'metadata_current':True,'xsd_valid':True,'xml_sha256':sha256(b'base').hexdigest()}}
        def context(db,draft_id,actor_id,record_id,**options):
            draft,docs,cid=packages._context(db,draft_id,actor_id,lock=options.get('lock_context',True))
            return draft,docs,cid,deepcopy(self.observed),self.fp,self.plan
        self.context=context
        self.enterContext(patch.object(bundle,'_context',side_effect=context))
        self.enterContext(patch.object(bundle,'load_bytes',return_value=(b'base',None,None)))
        self.read=self.enterContext(patch.object(bundle.jobs,'read_copy',return_value=(self.data,'test.pdf')))
        self.enterContext(patch.object(bundle.jobs,'_load',return_value={'jobs':[{'job_id':self.job}]}))
        self.enterContext(patch.object(bundle.jobs,'_read_output',return_value=self.data))
        self.enterContext(patch.object(bundle,'_assemble',side_effect=self.assemble))
        self.enterContext(patch.object(bundle.selection,'inspect_selection',return_value={
            'source_fingerprint':'d'*64,'registry_revision':4,'policy':{'plan_fingerprint':'f'*64},
            'documents':[{'proposed':'unknown','logical_id':'origin','document_id':1,'pages':[3],'reason':'unknown_code'}]}))

    def assemble(self,xml,plan,entries,read):
        self.assertEqual(read(entries[0]),self.data)
        return b'full synthetic package',{'schema_sha256':{'test':'a'*64}}

    def request(self):
        return {'request_id':str(uuid4()),'record_id':1,'expected_dataset_id':14,'expected_binding_fingerprint':self.fp}

    def state(self):
        with self.fx.sessions() as db:
            return deepcopy(db.get(OrderDraft,1).extracted_data),db.query(AuditLog).count()

    def test_persists_only_recipe_audit_and_replays_without_writes_or_new_AV_claim(self):
        old,count=self.state();request=self.request()
        result=bundle.prepare_bundle(1,1,request)
        self.assertTrue(result['changed'] and result['current'])
        self.assertFalse(result['can_send'] or result['approved'] or result['final_binding_persisted'] or result['bytes_reverified_now'])
        self.assertEqual(result['manifest']['dataset_id'],14)
        self.assertEqual(result['manifest']['unknown_documents'][0]['logical_id'],'origin')
        data,after_count=self.state();self.assertEqual(after_count,count+1)
        self.assertEqual({k:v for k,v in data.items() if k!=bundle.KEY},old)
        first_calls=self.read.call_count
        replay=bundle.prepare_bundle(1,1,request)
        self.assertTrue(replay['replayed']);self.assertFalse(replay['changed'])
        self.assertEqual(self.state(),(data,after_count));self.assertEqual(self.read.call_count,first_calls)
        new_request=self.request()
        self.assertTrue(bundle.prepare_bundle(1,1,new_request)['replayed'])
        self.assertEqual(self.state(),(data,after_count))

    def test_stale_context_and_foreign_actor_do_not_write(self):
        before=self.state();request=self.request();request['expected_dataset_id']=13
        with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle.prepare_bundle(1,1,request)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):bundle.prepare_bundle(1,2,self.request())
        self.assertEqual(self.state(),before)

    def test_UUID_reuse_with_other_intent_is_rejected(self):
        request=self.request();bundle.prepare_bundle(1,1,request);before=self.state()
        request['expected_dataset_id']=13
        with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle.prepare_bundle(1,1,request)
        self.assertEqual(self.state(),before)

    def test_currentness_changes_on_read_without_altering_history(self):
        bundle.prepare_bundle(1,1,self.request());before=self.state();self.fp='b'*64
        result=bundle.inspect_bundle(1,1,1)
        self.assertFalse(result['current'] or result['bytes_reverified_now'] or result['can_send'])
        self.assertEqual(self.state(),before)

    def test_AV_or_source_failure_never_publishes_partial_recipe(self):
        before=self.state()
        with patch.object(bundle.jobs,'read_copy',side_effect=packages.DeclarationAttachmentConflictError('AV failed')):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle.prepare_bundle(1,1,self.request())
        self.assertEqual(self.state(),before)

    def test_context_change_between_scan_and_commit_does_not_publish(self):
        before=self.state();calls=0
        def changed(*args):
            nonlocal calls
            calls+=1
            result=self.context(*args)
            if calls>1:return (*result[:4],'b'*64,result[5])
            return result
        with patch.object(bundle,'_context',side_effect=changed):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle.prepare_bundle(1,1,self.request())
        self.assertEqual(self.state(),before)

    def test_audit_failure_rolls_back_recipe(self):
        before=self.state()
        with patch.object(packages,'log_event_system',side_effect=RuntimeError('audit failed')):
            with self.assertRaises(RuntimeError):bundle.prepare_bundle(1,1,self.request())
        self.assertEqual(self.state(),before)

    def test_missing_part_and_coverage_error_fail_before_read(self):
        before=self.state();self.entry['parts'][0]['pages']=[2]
        with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle.prepare_bundle(1,1,self.request())
        self.assertEqual(self.state(),before);self.read.assert_not_called()

    def test_forged_approval_in_saved_ledger_is_rejected_even_with_digest(self):
        bundle.prepare_bundle(1,1,self.request())
        with self.fx.sessions() as db:
            draft=db.get(OrderDraft,1);data=deepcopy(draft.extracted_data)
            item=data[bundle.KEY]['items'][0];item['manifest']['approved']=True
            item['receipt_sha256']=packages._digest({k:v for k,v in item.items() if k!='receipt_sha256'})
            draft.extracted_data=data;db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle.inspect_bundle(1,1,1)


class BundleAssemblyTests(unittest.TestCase):
    def test_source_plan_is_not_reordered_but_transport_INV_packing_certificates_are(self):
        specs=[('supporting','QUALITY_CERTIFICATE','N003'),('transport','PACKING','N271'),
               ('supporting','INV','N380'),('transport','CMR','N730'),('supporting','VETERINARY_CERTIFICATE','C657')]
        refs=[];copies=[]
        for index,(kind,logical,code) in enumerate(specs,1):
            refs.append({'kind':kind,'logical_type':logical,'code':code,'number':str(index),'files':[{'document_id':index,'pages':[1]}]})
            copies.append({'job_id':str(index),'document_id':index,'pages':[1],'source_current':True,'state':'needs_review',
                           'copy_profile':'page_parts_2500k_v1','source_sha256':'a'*64,
                           'parts':[{'part_number':1,'part_count':1,'pages':[1],'sha256':'b'*64,'size':100}]})
        plan=AttachmentPlanIn.model_validate({'declaration_version':'test','references':refs})
        before=plan.model_dump()
        result=bundle._parts(plan,{'copies':copies})
        self.assertEqual([r['document_id'] for r in result],[4,3,2,1,5])
        self.assertEqual([r['reference_indices'] for r in result],[[4],[3],[2],[1],[5]])
        self.assertEqual(plan.model_dump(),before)

    def test_changed_part_bytes_rejected_and_attachments_keep_order(self):
        plan=AttachmentPlanIn.model_validate({'declaration_version':'test','references':[
            {'kind':'supporting','logical_type':'INV','code':'N380','number':'INV',
             'files':[{'document_id':1,'pages':[1]}]}]})
        xml=b'<IE515><Declaration><SupportingDocument><type>N380</type><referenceNumber>INV</referenceNumber></SupportingDocument></Declaration></IE515>'
        data=b'%PDF-test';entry={'size':len(data),'sha256':sha256(data).hexdigest(),'name':'part-1.pdf'}
        with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle._assemble(xml,plan,[entry],lambda e:b'wrong')
        with patch.object(bundle,'check_attachment_package',return_value={'valid':True}) as check:
            full,_=bundle._assemble(xml,plan,[entry],lambda e:data)
        self.assertIn(b'<sequenceNumber>1</sequenceNumber>',full)
        self.assertIn(b'<name>part-1.pdf</name>',full);check.assert_called_once()
        self.assertIn(b'<mimeType>APPLICATION/PDF</mimeType>',full)

    def test_reference_mismatch_is_not_silently_repaired(self):
        plan=AttachmentPlanIn.model_validate({'declaration_version':'test','references':[
            {'kind':'supporting','logical_type':'INV','code':'N380','number':'MISSING','files':[{'document_id':1,'pages':[1]}]}]})
        with self.assertRaises(packages.DeclarationAttachmentConflictError):bundle._assemble(b'<IE515/>',plan,[],lambda e:b'')


class BundleRecordLockPGTests(unittest.TestCase):
    def test_record_lock_serializes_form_save_and_rejects_foreign_record(self):
        from sqlalchemy import text
        from sqlalchemy.exc import OperationalError
        fx=fixtures.AttachmentPackageTests();fx.setUp();self.addCleanup(fx.doCleanups)
        if fx.engine.dialect.name!='postgresql':self.skipTest('Private PG13 lock acceptance')
        with fx.engine.begin() as db:
            db.execute(text('CREATE TABLE records(id integer PRIMARY KEY,client_id integer NOT NULL)'))
            db.execute(text('INSERT INTO records(id,client_id) VALUES(1,1),(2,2)'))
        plan=AttachmentPlanIn.model_validate({'declaration_version':'test','references':[
            {'kind':'supporting','logical_type':'INV','code':'N380','number':'INV','files':[{'document_id':1,'pages':[1]}]}]})
        with patch.object(bundle.binding,'_observe',return_value={}),patch.object(packages,'_plan',return_value=({},plan)):
            with fx.sessions() as db:
                bundle._context(db,1,1,1)
                with fx.sessions() as other:
                    other.execute(text("SET LOCAL lock_timeout='150ms'"))
                    with self.assertRaises(OperationalError):
                        other.execute(text('UPDATE records SET client_id=1 WHERE id=1'))
            with fx.sessions() as db:
                with self.assertRaises(packages.DeclarationAttachmentAccessError):bundle._context(db,1,1,2)
