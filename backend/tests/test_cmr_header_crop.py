from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from app.domain.document_register.layout_tables import validate_layout
from app.domain.document_register.document_layout_facts import extract_document_layout_facts
from app.domain.document_register.reconciliation_layout import select_layout
from app.domain.drafts.document_text_worker import _cmr_header_anchors
from test_document_layout_tables import context,word

def fixture(extra=None):
    review,doc,layout=context([[word('CMR',800,100,70,20,96),word('damaged',640,610,80,18,35),
        word('02071410',650,650,100,20,96)]+(extra or [])],width=1000,height=1400)
    doc['document_kind']='cmr'
    w=next(v for v in layout['words'] if v['text']=='02071410')
    layout['crop_checks']=[{'page':1,'start':w['start'],'end':w['end'],'rect':[610,590,790,647],
        'rotation':0,'scale':3,'border':15,'language':'eng','kind':'cmr_header','crop_sha256':'b'*64,
        'reads':[{'psm':p,'text':'10 Statistical No','minimum_confidence':91,'mean_confidence':94} for p in (6,11)]}]
    return review,doc,layout

class CmrHeaderCropTests(TestCase):
    def test_exact_header_receipt_enables_original_code_without_mutation(self):
        r,d,l=fixture();old=deepcopy((r,d,l));v=extract_document_layout_facts(r,d,l)
        self.assertEqual(v['fields']['hs_code']['value'],'02071410')
        self.assertEqual(v['fields']['hs_code']['evidence']['raw_value'],'02071410')
        self.assertEqual(v['proposals'][0]['layout_evidence']['header_crop_check'],l['crop_checks'][0])
        self.assertEqual((r,d,l),old);self.assertFalse(v['can_apply'])

    def test_wrong_crop_label_modes_and_low_confidence_cannot_assert_column(self):
        mutations=[lambda c:c.update(rect=[611,590,790,647]),lambda c:c.update(rect=[610.0,590,790,647]),lambda c:c.update(rotation=180),
            lambda c:c.update(language='rus'),lambda c:c['reads'][0].update(text='11 Gross weight'),
            lambda c:c['reads'][1].update(psm=6),lambda c:c['reads'][0].update(minimum_confidence=84.99)]
        for change in mutations:
            r,d,l=fixture();change(l['crop_checks'][0])
            with self.assertRaises(ValueError):validate_layout(r,l,source_sha256=d['source_sha256'])

    def test_missing_original_identity_or_rotated_form_is_rejected(self):
        for key,value in [('confidence',84),('left',200),('text','1234567890123')]:
            r,d,l=fixture();next(w for w in l['words'] if w['text']=='02071410')[key]=value
            with self.assertRaises(ValueError):validate_layout(r,l,source_sha256=d['source_sha256'])
        r,d,l=fixture();next(w for w in l['words'] if w['text']=='CMR')['confidence']=0
        with self.assertRaises(ValueError):validate_layout(r,l,source_sha256=d['source_sha256'])

    def test_multiple_codes_in_body_remain_ambiguous(self):
        r,d,l=fixture([word('02071470',650,700,100,20,96)])
        self.assertEqual(extract_document_layout_facts(r,d,l)['fields'],{})

    def test_native_anchor_selection_is_exact_and_requires_two_roles(self):
        self.assertIsNotNone(_cmr_header_anchors([('1',92),('0',96),('Statistinis',95),('Nr.',95),('Statistical',94),('No',96)]))
        self.assertIsNotNone(_cmr_header_anchors([('10',96),('Statistical',94),('No',96)]))
        for tokens in [[('11',96),('Statistical',94),('No',96)],[('10',96),('Statistica1',94),('No',96)],
                       [('10',96),('Statistical',84),('No',96)],[('10',96),('10',96),('Statistical',94),('No',96)]]:
            self.assertIsNone(_cmr_header_anchors(tokens))

    def test_enhanced_valid_layout_outranks_previous_packing_sidecar(self):
        r,d,l=fixture();old=deepcopy(l);old['crop_checks']=[]
        self.assertEqual(select_layout(r,d['source_sha256'],old,l),l)

    def test_new_header_strategy_has_separate_source_budget_without_resetting_old_job(self):
        from app.domain.document_register import reconciliation_jobs as jobs
        old={'document_id':67,'source_sha256':'a'*64,'review_sha256':'b'*64,'strategy':jobs.CROP_STRATEGY}
        fresh={**old,'strategy':jobs.CMR_STRATEGY}
        self.assertNotEqual(jobs._budget(old),jobs._budget(fresh))
        self.assertEqual(jobs._budget(old),jobs._budget({**old,'goods_revision':99}))


class CmrHeaderJobUpgradeTests(TestCase):
    def test_unchanged_snapshot_queues_new_eligible_budget_only_once(self):
        from test_document_packing_crop_jobs import PackingCropJobsTests
        from app.domain.document_register import reconciliation_jobs as jobs
        helper=PackingCropJobsTests();helper.setUp();self.addCleanup(helper.doCleanups)
        with patch.object(jobs,'_eligible',return_value=[]):
            first=helper.refresh()
        self.assertEqual(first['jobs'],[])
        second=helper.refresh()
        self.assertEqual(len(second['jobs']),1)
        self.assertTrue(second['changed'])
        third=helper.refresh()
        self.assertTrue(third['replayed']);self.assertEqual(len(third['jobs']),1)
