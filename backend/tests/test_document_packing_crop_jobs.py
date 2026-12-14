from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from sqlalchemy import select
from app.domain.document_register import reconciliation_jobs as jobs,reconciliation,reconciliation_layout,goods
from app.models.document_ingest import DocumentIngest
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft
from test_document_packing_unit_review import PackingUnitReviewTests as PackingFixture


class PackingCropJobsTests(TestCase):
    def setUp(self):
        self.base=PackingFixture();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fx=self.base.fixture
        self.enterContext(patch.object(jobs.settings,'D2_DOCUMENT_JOBS_ENABLED',True))
        reconciliation_layout._CACHE.clear()

    def refresh(self):
        response=reconciliation.inspect_reconciliation(1,1);state=jobs.inspect_jobs(1,1)
        return jobs.refresh_jobs(1,1,{'request_id':str(uuid4()),'expected_revision':state['revision'],
            'expected_registry_revision':response['registry_revision'],'expected_goods_revision':response['goods_revision'],
            'expected_source_fingerprint':response['source_fingerprint'],
            'expected_proposal_fingerprint':response['reconciliation']['proposal_fingerprint'],'enabled':True})

    def supplemental_layout(self):
        with self.fx.sessions() as db:
            layout=deepcopy(db.scalar(select(DocumentIngest)).extraction['layout_v1'])
        checks=[];sizes={p['page']:p for p in layout['page_sizes']}
        for w in layout['words']:
            if w['text']!='kr':continue
            s=sizes[w['page']]
            checks.append({'page':w['page'],'start':w['start'],'end':w['end'],
                'rect':[max(0,w['left']-3),max(0,w['top']-3),min(s['width'],w['left']+w['width']+3),min(s['height'],w['top']+w['height']+3)],
                'rotation':0,'scale':3,'border':15,'kind':'unit','language':'rus','crop_sha256':'c'*64,
                'reads':[{'psm':p,'text':'кг','minimum_confidence':75,'mean_confidence':80} for p in (7,8)]})
        layout['crop_checks']=checks;return layout

    def test_valid_primary_footer_gap_schedules_one_bounded_durable_crop_job(self):
        self.refresh();claim=jobs._claim(1)
        self.assertEqual(claim['job']['strategy'],jobs.CROP_STRATEGY)
        before=self.base.snapshot()
        with patch('app.domain.drafts.text_extract.recheck_clean_layout',return_value=self.supplemental_layout()) as crop:
            self.assertEqual(jobs._work(claim)['state'],'needs_review');crop.assert_called_once()
        reconciliation_layout._CACHE.clear()
        result=reconciliation.inspect_reconciliation(1,1)
        self.assertTrue(result['packing_reviews'][0]['ready_for_operator_assignment'])
        self.assertEqual(result['packing_reviews'][0]['totals']['mass_unit'],'kg')
        self.assertEqual(self.base.snapshot()[1:3],before[1:3])
        self.refresh()
        with self.fx.sessions() as db:self.assertEqual(len(jobs._load(db.get(OrderDraft,1),1)['jobs']),1)

    def test_previously_accepted_manual_packing_is_not_queued_again(self):
        goods.save_goods(1,1,self.base.payload());self.refresh()
        with self.fx.sessions() as db:self.assertEqual(jobs._load(db.get(OrderDraft,1),1)['jobs'],[])

    def test_manual_acceptance_while_job_queued_prevents_corroboration_publication(self):
        self.refresh();claim=jobs._claim(1)
        goods.save_goods(1,1,self.base.payload())
        with patch('app.domain.drafts.text_extract.recheck_clean_layout') as crop:
            self.assertEqual(jobs._work(claim)['state'],'stale');crop.assert_not_called()
        with self.fx.sessions() as db:
            draft,docs,client=packages._context(db,1,1)
            self.assertEqual(jobs.load_current_layouts(db,draft,docs,client),{})
