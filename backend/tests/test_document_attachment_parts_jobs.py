import hashlib,unittest
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4
from sqlalchemy import select
from app.domain.document_register import attachment_jobs as jobs
from app.domain.declarations import attachment_parts as parts
from app.models import OrderDraft
from app.models.document_ingest import DocumentIngest
from app.services.document_scanner import ScanVerdict
from test_document_attachment_jobs import DocumentAttachmentJobsTests,CleanScanner,fixtures


class DocumentAttachmentPartsJobsTests(unittest.TestCase):
    def setUp(self):
        self.base=DocumentAttachmentJobsTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fixture=self.base.fixture
        actual=jobs._candidates
        def candidates(source,docs):
            rows=actual(source,docs)
            return [{**rows[0],'pages':[1,2,3]}] if rows else []
        self.enterContext(patch.object(jobs,'_candidates',side_effect=candidates))
        self.enterContext(patch.object(parts,'prepare_document_parts',side_effect=self.prepare))

    def prepare(self,data,digest,pages,**kwargs):
        result=[]
        for index,page_group in enumerate(([1,2],[3]),1):
            raw=fixtures.fixtures.pdf_bytes(len(page_group))
            result.append({'data':raw,'manifest':{'profile_id':parts.PROFILE,'source_sha256':digest,
                'source_size':len(data),'part_number':index,'part_count':2,'output_size':len(raw),
                'output_sha256':hashlib.sha256(raw).hexdigest(),
                'page_map':[{'source_page':p,'output_page':n} for n,p in enumerate(page_group,1)],
                'quality':{'metrics_pass':True,'processing_revision':jobs.PARTS_PROCESSING_REVISION},'approved':False,'antivirus_status':'pending','can_send':False}})
        return {'state':'candidate_set','parts':result,'manifest':{'profile_id':parts.PROFILE,'source_sha256':digest,
            'source_size':len(data),'source_pages':pages,'part_count':2,'approved':False,'visual_review_required':True,'can_send':False}}

    def queue(self):
        payload={**self.base.payload(),'copy_profile':parts.PROFILE}
        return payload,jobs.queue_jobs(1,1,payload)

    def work(self,scanner=None):
        return jobs.run_one(scanner=scanner or CleanScanner())

    def test_publish_linked_numbered_parts_and_replay_without_duplicate(self):
        payload,queued=self.queue();result=self.work();self.assertEqual(result['state'],'needs_review')
        state=jobs.inspect_jobs(1,1);job=state['jobs'][0]
        self.assertEqual([p['pages'] for p in job['parts']],[[1,2],[3]])
        for number in (1,2):
            data,name=jobs.read_copy(1,1,job['job_id'],number)
            self.assertIn(f'part-{number}-of-2',name);self.assertLessEqual(len(data),2_500_000)
        self.assertTrue(jobs.queue_jobs(1,1,payload)['replayed'])
        self.assertEqual(len(jobs.queue_jobs(1,1,{**payload,'request_id':str(uuid4())})['jobs']),1)
        self.assertFalse(job['can_send'])
        with self.assertRaises(Exception):jobs.read_copy(1,1,job['job_id'])
        with self.assertRaises(Exception):jobs.read_copy(1,2,job['job_id'],1)

    def test_explicit_known_revision_creates_one_new_attempt_without_changing_old_receipts(self):
        old_payload,_=self.queue()
        infected=type('Scanner',(),{'scan':lambda _,data:ScanVerdict('INFECTED',version='Synthetic')})()
        self.assertEqual(self.work(infected)['state'],'blocked')
        with self.fixture.sessions() as db:
            old=deepcopy(jobs._load(db.get(OrderDraft,1)))
        payload={**old_payload,'request_id':str(uuid4()),'processing_revision':jobs.PARTS_PROCESSING_REVISION}
        queued=jobs.queue_jobs(1,1,payload)
        self.assertEqual(len(queued['jobs']),2)
        self.assertIsNone(queued['jobs'][0]['processing_revision'])
        self.assertTrue(queued['jobs'][0]['source_current'])
        self.assertEqual(queued['jobs'][0]['state'],'blocked')
        self.assertEqual(queued['jobs'][1]['processing_revision'],jobs.PARTS_PROCESSING_REVISION)
        self.assertTrue(jobs.queue_jobs(1,1,payload)['replayed'])
        again=jobs.queue_jobs(1,1,{**payload,'request_id':str(uuid4())})
        self.assertEqual(len(again['jobs']),2)
        self.assertEqual(queued['operation_receipt']['job_ids'],again['operation_receipt']['job_ids'])
        legacy=jobs.queue_jobs(1,1,old_payload)
        self.assertTrue(legacy['replayed'])
        self.assertEqual(legacy['operation_receipt'],old['requests'][0])
        with self.fixture.sessions() as db:
            after=jobs._load(db.get(OrderDraft,1))
            self.assertEqual(after['jobs'][:len(old['jobs'])],old['jobs'])
            self.assertEqual(after['events'][:len(old['events'])],old['events'])
            self.assertEqual(after['requests'][:len(old['requests'])],old['requests'])
        self.assertEqual(self.work()['state'],'needs_review')
        state=jobs.inspect_jobs(1,1)
        current=next(j for j in state['jobs'] if j['processing_revision']==jobs.PARTS_PROCESSING_REVISION)
        self.assertTrue(current['copy_available'])
        self.assertEqual([p['pages'] for p in current['parts']],[[1,2],[3]])

    def test_explicit_revision_cannot_cross_queued_or_running_previous_attempt(self):
        payload,_=self.queue()
        retry={**payload,'request_id':str(uuid4()),'processing_revision':jobs.PARTS_PROCESSING_REVISION}
        for phase in ['queued','running']:
            if phase=='running':self.assertIsNotNone(jobs._claim())
            with self.fixture.sessions() as db:before=deepcopy(jobs._load(db.get(OrderDraft,1)))
            with self.assertRaisesRegex(Exception,'attachment_job_previous_attempt_active'):
                jobs.queue_jobs(1,1,retry)
            with self.fixture.sessions() as db:self.assertEqual(before,jobs._load(db.get(OrderDraft,1)))
        actual=jobs._source
        def changed_source(*args,**kwargs):
            source,revision=actual(*args,**kwargs)
            source['source_fingerprint']='f'*64
            return source,revision
        with patch.object(jobs,'_source',side_effect=changed_source):
            with self.assertRaisesRegex(Exception,'attachment_job_previous_attempt_active'):
                jobs.queue_jobs(1,1,{**retry,'expected_source_fingerprint':'f'*64})

    def test_unknown_revision_and_revision_without_parts_profile_fail_before_database_access(self):
        payload=self.base.payload()
        with patch.object(jobs.packages,'SessionLocal',side_effect=AssertionError('no database access')):
            with self.assertRaises(ValueError):
                jobs.queue_jobs(1,1,{**payload,'copy_profile':parts.PROFILE,'processing_revision':'arbitrary_retry_999'})
            with self.assertRaisesRegex(Exception,'processing_revision_requires_parts_profile'):
                jobs.queue_jobs(1,1,{**payload,'processing_revision':jobs.PARTS_PROCESSING_REVISION})

    def test_new_revision_cannot_reuse_old_request_uuid_or_accept_unstamped_worker_output(self):
        payload,_=self.queue()
        with self.assertRaisesRegex(Exception,'attachment_jobs_request_reused'):
            jobs.queue_jobs(1,1,{**payload,'processing_revision':jobs.PARTS_PROCESSING_REVISION})
        infected=type('Scanner',(),{'scan':lambda _,data:ScanVerdict('INFECTED',version='Synthetic')})()
        self.work(infected)
        result=jobs.queue_jobs(1,1,{**payload,'request_id':str(uuid4()),'processing_revision':jobs.PARTS_PROCESSING_REVISION})
        target=result['operation_receipt']['job_ids'][0]
        actual=self.prepare
        def unstamped(*args,**kwargs):
            value=actual(*args,**kwargs)
            for part in value['parts']:part['manifest']['quality'].pop('processing_revision')
            return value
        with patch.object(parts,'prepare_document_parts',side_effect=unstamped):
            self.assertEqual(self.work()['state'],'blocked')
        self.assertFalse(next(j for j in jobs.inspect_jobs(1,1)['jobs'] if j['job_id']==target)['copy_available'])

    def test_existing_legacy_job_not_reused_for_new_profile(self):
        old=jobs.queue_jobs(1,1,self.base.payload())
        _,new=self.queue();self.assertEqual(len(new['jobs']),2)
        self.assertNotEqual(old['jobs'][0]['job_id'],new['operation_receipt']['job_ids'][0])

    def test_second_part_scan_failure_publishes_nothing(self):
        self.queue()
        scanner=type('Scanner',(),{'scan':lambda _,data:ScanVerdict('INFECTED',version='Synthetic')})()
        self.assertEqual(self.work(scanner)['state'],'blocked')
        self.assertFalse(jobs.inspect_jobs(1,1)['jobs'][0]['copy_available'])

    def test_incomplete_part_coverage_is_never_published(self):
        self.queue();original=self.prepare
        def broken(*a,**kw):
            result=original(*a,**kw);result['parts'][1]['manifest']['page_map'][0]['source_page']=2
            return result
        with patch.object(parts,'prepare_document_parts',side_effect=broken):self.assertEqual(self.work()['state'],'blocked')

    def test_partial_storage_failure_leaves_all_files_inert(self):
        self.queue();write=jobs._write_output
        def fail(job,data,part=None):
            if part==2:raise OSError('Synthetic second-file failure')
            return write(job,data,part)
        with patch.object(jobs,'_write_output',side_effect=fail):self.assertEqual(self.work()['state'],'blocked')
        job=jobs.inspect_jobs(1,1)['jobs'][0]
        self.assertFalse(job['copy_available'])
        with self.assertRaises(Exception):jobs.read_copy(1,1,job['job_id'],1)

    def test_changed_source_during_preparation_prevents_publication(self):
        self.queue();original=self.prepare
        def race(*a,**kw):
            from datetime import timedelta
            with self.fixture.sessions() as db:
                item=db.scalar(select(DocumentIngest));item.updated_at+=timedelta(seconds=1);db.commit()
            return original(*a,**kw)
        with patch.object(parts,'prepare_document_parts',side_effect=race):self.assertEqual(self.work()['state'],'stale')

    def test_tampered_other_part_blocks_read_and_originals_stay_unchanged(self):
        before=self.base.helper.snapshot();_,queued=self.queue();self.work()
        with self.fixture.sessions() as db:job=jobs._load(db.get(OrderDraft,1))['jobs'][0]
        jobs._path(job,part=2).write_bytes(b'%PDF-tampered')
        with self.assertRaises(Exception):jobs.read_copy(1,1,job['job_id'],1)
        self.assertEqual(before[1:3],self.base.helper.snapshot()[1:3])

    def test_confirmed_registry_boundaries_override_OCR_and_unknowns_not_selected(self):
        from types import SimpleNamespace
        source={'files':[{'document_id':1,'state':'available','sha256':'a'*64}],
            '_review_context':{'revision':4,'current':True,'documents':[
                {'logical_id':'registered','document_id':1,'confirmed':True,'document_kind':'packing_list','page_start':5,'page_end':6},
                {'logical_id':'unknown','document_id':1,'confirmed':False,'document_kind':'origin_certificate','page_start':3,'page_end':3}]}}
        with patch.object(jobs,'_candidates',side_effect=AssertionError('must use confirmed bounds')):
            result=jobs._job_candidates(source,[SimpleNamespace(id=1,filename='source.pdf',size_bytes=100)],parts.PROFILE)
        self.assertEqual(len(result),1);self.assertEqual(result[0]['pages'],[5,6])
        source['_review_context']['current']=False
        self.assertEqual(jobs._job_candidates(source,[],parts.PROFILE),[])


if __name__=='__main__':unittest.main()
