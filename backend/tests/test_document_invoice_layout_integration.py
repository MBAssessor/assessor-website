"""Source-authenticated invoice geometry integration on isolated DB fixtures.

DOCUMENT_PIPELINE_TEST_PG_DSN activates the established private PG13 fixture;
without it this suite uses only an isolated in-memory test database.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import re
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select

import test_document_register_preview as fixtures
from test_document_invoice_layout import fixture as geometry_fixture
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview, reconciliation, reviews
from app.models import DraftDocument
from app.models.document_ingest import DocumentIngest


def seed_geometry(helper):
    """Create explicit synthetic source geometry, not a mocked reconciliation."""
    review, _, layout = geometry_fixture()
    prefix = 'Commercial Invoice\nInvoice No: SYN-GEOM-1\nIssue date: 2026-10-29\nCurrency: EUR\n'
    review['text'] = prefix + review['text']
    for word in layout['words']:
        word['start'] += len(prefix)
        word['end'] += len(prefix)
        word['top'] += 100
    for index, match in enumerate(re.finditer(r'\S+', prefix)):
        layout['words'].append({'text':match.group(),'left':10+index*65,'top':5,'width':60,'height':10,
                               'confidence':95,'page':1,'start':match.start(),'end':match.end()})
    with helper.fixture.sessions() as db:
        document = db.get(DraftDocument, 1)
        job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == 1))
        review.update(version=1, source_sha256=document.sha256, complete=True, requires_review=True)
        review['pages'] = [{'page':1,'start':0,'end':len(review['text']),'method':'tesseract_local',
            'mean_confidence':95,'minimum_confidence':80,'uncertain':True,'text_available':True}]
        layout.update(source_sha256=document.sha256,text_sha256=sha256(review['text'].encode()).hexdigest())
        job.extraction = {'text':'','review':deepcopy(review),'layout_v1':deepcopy(layout),'method':'tesseract_local'}
        document.extracted_fields = {'_source':{'ingest_id':job.id,'sha256':document.sha256,'review':deepcopy(review)}}
        db.commit()
    source = preview.inspect_register(1,1)
    if source['files'][0]['state'] != 'available':
        raise AssertionError('Synthetic geometry original was not source-authenticated')
    saved = reviews.record_review(1,1,{'request_id':str(uuid4()),'expected_revision':0,
        'expected_source_fingerprint':source['source_fingerprint'],'reviewed':True,
        'reason':'Synthetic invoice original examined', 'documents':[{
            'logical_id':str(uuid4()),'document_id':1,'page_start':1,'page_end':1,'document_kind':'invoice',
            'purpose':'unknown','document_number':'SYN-GEOM-1','issue_date':'2026-10-29','issuer':None,
            'confirmed':True,'field_provenance':{},'manual_reason':'Synthetic original verified manually'}]})
    return review, layout, saved


class InvoiceLayoutIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DocumentRegisterPreviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.review, self.layout, self.saved = seed_geometry(self.helper)

    def test_current_authenticated_source_produces_one_item_question_and_no_writes(self):
        before = self.helper.snapshot()
        result = reconciliation.inspect_reconciliation(1,1)
        repeated = reconciliation.inspect_reconciliation(1,1)
        self.assertEqual(result,repeated)
        self.assertTrue(result['source_current'])
        self.assertEqual(len(result['reconciliation']['goods']),1)
        self.assertEqual(len(result['suggested_lines']),1)
        row = result['suggested_lines'][0]
        self.assertEqual((row['quantity'],row['unit_price'],row['line_amount'],row['currency']),
                         ('20700',None,'6831','EUR'))
        self.assertIsNone(row['origin'])
        self.assertIsNone(row.get('net_weight'))
        self.assertIsNone(row.get('gross_weight'))
        questions = result['export_origin_questions']['questions']
        self.assertEqual(len(questions),1)
        self.assertEqual(questions[0]['invoice_number'],'SYN-GEOM-1')
        self.assertIsNone(questions[0]['origin'])
        self.assertTrue(questions[0]['requires_export_confirmation'])
        self.assertFalse(result['changed'] or result['can_send'] or result['can_apply'])
        self.assertEqual(before,self.helper.snapshot())
        for line in result['reconciliation']['original_lines']:
            for observation in line['fields'].values():
                evidence = observation['evidence']
                self.assertEqual(self.review['text'][evidence['start']:evidence['end']],evidence['raw_value'])

    def test_foreign_actor_denied_before_source_or_geometry_access(self):
        with patch.object(preview,'_source',side_effect=AssertionError('must not read private source')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                reconciliation.inspect_reconciliation(1,2)

    def test_changed_original_never_produces_item_or_question(self):
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==1))
            path = Path(job.storage_path)
        path.write_bytes(b'changed synthetic test-only source')
        before = self.helper.snapshot()
        result = reconciliation.inspect_reconciliation(1,1)
        self.assertFalse(result['source_current'])
        self.assertEqual(result['reconciliation']['goods'],[])
        self.assertIsNone(result['export_origin_questions'])
        self.assertEqual(before,self.helper.snapshot())

    def test_forged_layout_has_no_item_or_question_and_does_not_rewrite_review(self):
        forged = deepcopy(self.layout)
        forged['text_sha256'] = 'b'*64
        before = self.helper.snapshot()
        result = reconciliation.inspect_reconciliation(1,1,layouts={1:forged})
        self.assertEqual(result['reconciliation']['goods'],[])
        self.assertEqual(result['export_origin_questions']['questions'],[])
        self.assertIn('layout_source_binding_invalid',[w['code'] for w in result['warnings']])
        self.assertEqual(before,self.helper.snapshot())

    def test_source_changed_during_read_rejected_without_writes(self):
        before=self.helper.snapshot()
        original=preview.inspect_register_in_session
        calls=0
        def changed(*args,**kwargs):
            nonlocal calls
            result=original(*args,**kwargs);calls+=1
            if calls==2:
                result['source_fingerprint']='b'*64
            return result
        with patch.object(preview,'inspect_register_in_session',side_effect=changed):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                reconciliation.inspect_reconciliation(1,1)
        self.assertEqual(before,self.helper.snapshot())
