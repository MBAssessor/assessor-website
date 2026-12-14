"""Document presence must use current page decisions, never approval shortcuts."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from app.domain.document_register import checklist, reviews, preview
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft
import test_document_register_reviews as fixtures


class RegistryChecklistTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.DocumentRegisterReviewTests();self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.helper.helper.seed_review(1,[
            'Commercial Invoice\nInvoice No: INV-002\nIssue date: 2026-10-24',
            'Packing List\nDocument No: PACK-003\nIssue date: 2026-10-24'])

    def inspect(self,actor=1):
        with self.helper.fixture.sessions() as db:
            return checklist.inspect_checklist(db,db.get(OrderDraft,1),actor,{'missing':['PACKING']})

    def test_mixed_pdf_confirmed_pages_satisfy_presence_without_changing_data(self):
        payload=self.helper.payload()
        self.assertEqual({r['document_kind'] for r in payload['documents']},{'invoice','packing_list'})
        self.helper.save(payload)
        before=self.helper.helper.snapshot()
        result=self.inspect()
        self.assertEqual(result['missing'],[])
        self.assertEqual(result['present'],['INV','PACKING'])
        self.assertEqual([(r['page_start'],r['page_end']) for r in result['documents']],[(1,1),(2,2)])
        self.assertFalse(result['ready_for_submission'])
        self.assertEqual(before,self.helper.helper.snapshot())

    def test_unconfirmed_packing_remains_missing(self):
        payload=self.helper.payload()
        next(r for r in payload['documents'] if r['document_kind']=='packing_list')['confirmed']=False
        self.helper.save(payload)
        self.assertEqual(self.inspect()['missing'],['PACKING'])

    def test_source_change_does_not_revive_old_confirmations(self):
        self.helper.save(self.helper.payload())
        self.helper.helper.seed_review(1,['Changed invoice text','Changed packing text'])
        result=self.inspect()
        self.assertEqual(result['state'],'review_required')
        self.assertEqual(result['present'],[])
        self.assertFalse(result['ready_for_submission'])

    def test_other_client_denied_before_original_bytes(self):
        self.helper.save(self.helper.payload())
        with patch.object(preview,'verified_bytes',side_effect=AssertionError('private original')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):self.inspect(2)

    def test_no_registry_keeps_legacy_status_and_never_marks_ready(self):
        result=self.inspect()
        self.assertEqual(result['state'],'legacy')
        self.assertEqual(result['missing'],['PACKING'])
        self.assertFalse(result['ready_for_submission'])

    def test_unavailable_original_never_counts_even_with_current_flag(self):
        source={'files':[{'document_id':1,'state':'unavailable'}]}
        registry={'source_current':True,'revision':1,'documents':[{'confirmed':True,'document_id':1,'document_kind':'invoice'}]}
        self.assertEqual(checklist.from_registry(registry,source,None)['present'],[])

    def test_corrupt_history_is_not_silently_replaced_by_legacy(self):
        self.helper.save(self.helper.payload())
        with self.helper.fixture.sessions() as db:
            draft=db.get(OrderDraft,1);data=deepcopy(draft.extracted_data)
            data[reviews.KEY]['entries'][0]['actor_id']=999
            draft.extracted_data=data;db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.inspect()
