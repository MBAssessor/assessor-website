"""Authenticated preview integration, using isolated synthetic fixture only."""
from copy import deepcopy
import hashlib
import unittest
from unittest.mock import patch
from sqlalchemy import select
import test_document_register_preview as fixtures
from test_document_issuer_candidates import line
from test_document_layout_tables import context
from app.domain.document_register import preview,issuer_candidates
from app.models import DraftDocument
from app.models.document_ingest import DocumentIngest


class IssuerPreviewTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.DocumentRegisterPreviewTests();self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        groups=[line('Seller',20,20),line('AB EXAMPLE',20,40),line('INVOICE AVP No.18',20,100),
                line('Currency: EUR',20,120),line('Total Amount EUR 100.00',20,140)]
        specs=[w for group in groups for w in group]
        review,_,layout=context([specs],width=1000,height=800)
        review['text']='\n'.join(' '.join(w[0] for w in group) for group in groups)
        layout['text_sha256']=hashlib.sha256(review['text'].encode()).hexdigest()
        with self.helper.fixture.sessions() as db:
            doc=db.get(DraftDocument,1)
            job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==1))
            review.update(version=1,source_sha256=doc.sha256,complete=True,requires_review=True)
            review['pages'][0].update(mean_confidence=95,minimum_confidence=95)
            layout['source_sha256']=doc.sha256
            job.extraction={'text':'','review':deepcopy(review),'method':'tesseract_local','layout_v1':layout}
            doc.extracted_fields={'_source':{'ingest_id':job.id,'sha256':doc.sha256,'review':deepcopy(review)}}
            db.commit()

    def test_preview_merges_exact_source_proposal_without_writes(self):
        before=self.helper.snapshot();result=self.helper.inspect()
        candidates=result['files'][0]['analysis']['documents']
        found=[f for c in candidates for f in c['field_candidates'] if f['field_name']=='issuer']
        self.assertEqual([f['normalized_value'] for f in found],['AB EXAMPLE'])
        self.assertEqual(found[0]['source']['document_id'],1)
        self.assertEqual(result['issuer_analyzer_version'],issuer_candidates.VERSION)
        self.assertEqual(result['files'][0]['analysis']['issuer_analyzer_version'],issuer_candidates.VERSION)
        self.assertFalse(result['can_apply']);self.assertEqual(before,self.helper.snapshot())

    def test_issuer_version_changes_fingerprint_without_data_write(self):
        before=self.helper.snapshot();first=self.helper.inspect()
        with patch.object(issuer_candidates,'VERSION','issuer_test_next'):
            second=self.helper.inspect()
        self.assertNotEqual(first['source_fingerprint'],second['source_fingerprint'])
        self.assertEqual(first['analyzer_version'],second['analyzer_version'])
        self.assertEqual(before,self.helper.snapshot())

    def test_existing_explicit_issuer_wins(self):
        old={'field_name':'issuer','normalized_value':'Explicit authority','uncertainties':[]}
        candidate={'document_kind':'invoice','field_candidates':[old]}
        preview._merge_issuers(candidate,[{'field_name':'issuer','normalized_value':'Different seller'}])
        self.assertEqual(candidate['field_candidates'],[old])

    def test_only_overlapping_same_name_origin_logo_can_be_replaced(self):
        old={'field_name':'issuer','normalized_value':'AB EXAMPLE (5','page':1,'start':0,'end':14,'uncertainties':['letterhead_issuer_requires_review']}
        new={'field_name':'issuer','normalized_value':'AB EXAMPLE','page':1,'start':0,'end':10}
        candidate={'document_kind':'origin_certificate','field_candidates':[deepcopy(old)]}
        preview._merge_issuers(candidate,[new]);self.assertEqual(candidate['field_candidates'],[new])
        for changed in ({**new,'normalized_value':'AB OTHER'}, {**new,'page':2}, {**new,'start':50,'end':60}):
            candidate={'document_kind':'origin_certificate','field_candidates':[deepcopy(old)]}
            preview._merge_issuers(candidate,[changed]);self.assertEqual(candidate['field_candidates'],[old])


if __name__=='__main__': unittest.main()
