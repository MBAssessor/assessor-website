from copy import deepcopy
from uuid import uuid4
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from sqlalchemy import text,event
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import mass_apply, mass_freshness, form_preflight, business_review
from app.models import DraftDocument,OrderDraft
import test_preparation_mass_apply as fixtures
import test_preparation_review_artifact as frozen_fixtures


class MassFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.MassApplyTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fixture=self.base.fixture;self.record_id=self.base.record_id

    def report(self):return self.base.base.helper.inspect()
    def apply(self):return self.base.apply()
    def version(self,change):
        with self.fixture.sessions() as db:
            n=db.execute(text('SELECT MAX(version_no) FROM record_datasets WHERE record_id=:id'),{'id':self.record_id}).scalar_one()+1
        self.base.base.helper.modify_latest(change,version=n)
    def item(self,data):
        from app.domain.preparation.mass_proposal import _targets
        return _targets(data['metadata']['declaration_template'])[0][1]

    def test_not_applicable_before_apply_current_after_and_no_writes_on_read(self):
        self.assertEqual(self.report()['mass_source_freshness']['state'],'not_applicable')
        self.apply();before=self.base.snapshot();writes=[]
        def capture(_c,_cur,s,_p,_ctx,_many):
            if s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','REPLACE')):writes.append(s)
        event.listen(self.fixture.engine,'before_cursor_execute',capture)
        try:first=self.report();second=self.report()
        finally:event.remove(self.fixture.engine,'before_cursor_execute',capture)
        self.assertEqual(first,second);self.assertEqual(writes,[]);self.assertEqual(before,self.base.snapshot())
        report=first['mass_source_freshness'];self.assertEqual(report['state'],'current')
        self.assertEqual(report['items'][0]['saved_literal'],'1.25');self.assertFalse(report['business_rules_checked'])
        self.assertNotIn('mass_sources_require_review',first['blockers'])

    def test_source_change_becomes_stale_and_blocks(self):
        self.apply();before=self.report()['fingerprint']
        with self.fixture.sessions() as db:db.get(DraftDocument,1).filename='changed-source.xlsx';db.commit()
        report=self.report();self.assertEqual(report['mass_source_freshness']['state'],'stale')
        self.assertIn('mass_sources_require_review',report['blockers']);self.assertNotEqual(before,report['fingerprint'])

    def test_header_change_retains_evidence_but_item_edit_and_restore_remain_stale(self):
        self.apply()
        self.version(lambda d:next(n for n in d['metadata']['declaration_template']['children'] if n['tag']=='invoiceCurrency').update(text='USD'))
        self.assertEqual(self.report()['mass_source_freshness']['state'],'current')
        original=deepcopy(self.base.snapshot()['datasets'][-1])
        self.version(lambda d:next(n for n in self.item(d)['children'] if n['tag']=='descriptionOfGoods').update(text='Changed item'))
        self.assertEqual(self.report()['mass_source_freshness']['state'],'stale')
        saved=form_preflight._dataset(original[2],original[3])
        old=next(n for n in self.item(saved)['children'] if n['tag']=='descriptionOfGoods')['text']
        self.version(lambda d:next(n for n in self.item(d)['children'] if n['tag']=='descriptionOfGoods').update(text=old))
        self.assertEqual(self.report()['mass_source_freshness']['state'],'stale')

    def test_metadata_goods_links_change_and_equal_literal_reformat_are_stale(self):
        self.apply()
        self.version(lambda d:d['metadata'].update(mif_item_invoice_v1=[{'goods_id':'synthetic','invoice_amount_text':'3'}]))
        self.assertEqual(self.report()['mass_source_freshness']['state'],'stale')
        self.version(lambda d:next(n for n in self.item(d)['children'] if n['tag']=='netMass').update(text='+01.2500'))
        self.assertIn('mass_sources_require_review',self.report()['blockers'])

    def test_stripped_current_marker_and_case_ledger_cannot_erase_history(self):
        self.apply()
        self.version(lambda d:d['metadata'].pop(mass_apply.PROOF_KEY))
        self.assertEqual(self.report()['mass_source_freshness']['state'],'unavailable')
        with self.fixture.sessions() as db:
            draft=db.get(OrderDraft,1);draft.extracted_data={k:v for k,v in draft.extracted_data.items() if k!=mass_apply.LEDGER_KEY};db.commit()
        report=self.report();self.assertEqual(report['mass_source_freshness']['state'],'unavailable')
        self.assertIn('mass_sources_require_review',report['blockers'])

    def test_mixed_apply_keeps_actual_equal_literal_and_all_effective_fields(self):
        from app.domain.preparation import invoice_lines,line_choices
        self.version(lambda d:next(n for n in self.item(d)['children'] if n['tag']=='netMass').update(text='+01.2500'))
        lines=invoice_lines.inspect_invoice_lines(1,1);c=lines['candidates'][0]
        o=next(o for o in c['value_proposals']['numeric_observations'] if o['field']=='gross_weight')
        journal=line_choices.record_line_choices(1,1,request_id=str(uuid4()),expected_revision=1,
            expected_line_evidence_fingerprint=lines['line_evidence_fingerprint'],reviewed_values=True,
            selections=[{'candidate_id':c['candidate_id'],'observation_id':o['id'],'notation':'decimal_dot','reason':'Reviewed gross source'}])
        payload=self.base.base.payload();payload['expected_line_choices_revision']=2
        receipt=journal['entries'][-1]['receipt']
        payload['placements'].append({**payload['placements'][0],'receipt_sha256':receipt['receipt_sha256'],
            'observation_id':o['id'],'reason':'Gross source belongs to this item'})
        preview=self.base.base.preview(payload)
        self.base.apply({**payload,'request_id':str(uuid4()),'expected_proposal_fingerprint':preview['proposal_fingerprint'],'reviewed_placements':True})
        report=self.report()['mass_source_freshness'];self.assertEqual(report['state'],'current')
        self.assertEqual({i['field'] for i in report['items']},{'net_weight','gross_weight'})
        self.assertEqual(next(i for i in report['items'] if i['field']=='net_weight')['saved_literal'],'+01.2500')
        # A later genuine header edit carries both proof and unchanged masses.
        self.version(lambda d:d['metadata'].update(source_name='header-only'))
        self.assertEqual(self.report()['mass_source_freshness']['state'],'current')

    def test_history_limit_and_tampered_historical_source_fail_closed(self):
        self.apply()
        with patch.object(mass_freshness,'MAX_VERSIONS',1):
            self.assertEqual(self.report()['mass_source_freshness']['state'],'unavailable')
        with self.fixture.sessions() as db:
            db.execute(text('UPDATE record_datasets SET dataset_sha256=:sha WHERE record_id=:rid AND version_no=2'),
                       {'sha':'a'*64,'rid':self.record_id});db.commit()
        self.assertEqual(self.report()['mass_source_freshness']['state'],'unavailable')

    def test_missing_history_and_marker_strip_restore_remain_unavailable(self):
        # Simulate an incomplete query result without deleting any DB record.
        fake=SimpleNamespace(execute=lambda *a,**k:SimpleNamespace(one=lambda:(4,100,5)))
        with self.assertRaises(mass_freshness._Problem):mass_freshness._history(fake,1,{'version_no':5})
        self.apply()
        last=self.base.snapshot()['datasets'][-1];data=form_preflight._dataset(last[2],last[3])
        proof=deepcopy(data['metadata'][mass_apply.PROOF_KEY])
        self.version(lambda d:d['metadata'].pop(mass_apply.PROOF_KEY))
        self.version(lambda d:d['metadata'].update({mass_apply.PROOF_KEY:proof}))
        self.assertEqual(self.report()['mass_source_freshness']['state'],'unavailable')

    def test_frozen_review_binds_mass_state_and_cannot_override_stale_evidence(self):
        helper=frozen_fixtures.PreparationReviewArtifactTests();helper.setUp();self.addCleanup(helper.doCleanups)
        stale={'contract_version':1,'scope':'mass_history_sources_and_structural_correspondence','state':'stale',
               'reasons':['mass_evidence_requires_review'],'items':[],'applies':1,'proof_sha256':'a'*64,
               'business_rules_checked':False,'ready_for_submission':False,'handoff_available':False}
        with patch.object(mass_freshness,'inspect_mass_freshness',return_value=stale):
            artifact=helper.build()
            self.assertIn('mass_sources_require_review',artifact['blockers'])
            self.assertEqual(artifact['binding']['mass_source_freshness'],stale)
            self.assertIn('mass_sources_require_review',business_review._inventory(artifact,1)['hard_blockers'])
