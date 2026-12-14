"""B/N is an explicit original-document review, never an OCR fallback."""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import os
from uuid import uuid4
import unittest

from pydantic import ValidationError
from sqlalchemy import select

import test_document_register_contracts as contract_fixtures
import test_document_register_reviews as review_fixtures
from app.domain.document_register.contracts import ReviewedDocument, SaveReviewIn, validate_review_documents
from app.domain.document_register import reviews, preview, goods
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft
from app.models.document_ingest import DocumentIngest


class NumberlessContractTests(unittest.TestCase):
    def document(self, **updates):
        return ReviewedDocument.model_validate(contract_fixtures.row(document_kind='cmr', document_number='B/N',
            number_absence_confirmed=True, manual_reason='Staff checked that the original has no number', **updates))

    def validate(self, row):
        return validate_review_documents([row], contract_fixtures.source('CMR original without a document number'))

    def test_explicit_numberless_all_known_document_kinds(self):
        for kind in ('cmr','awb','invoice','proforma_invoice','packing_list','quality_certificate','origin_certificate','veterinary_certificate','statement','letter'):
            with self.subTest(kind=kind):
                row=ReviewedDocument.model_validate(contract_fixtures.row(document_kind=kind,document_number='B/N',number_absence_confirmed=True,manual_reason='Original checked: number absent'))
                self.assertEqual(self.validate(row),[])
                self.assertIs(row.model_dump(mode='json')['number_absence_confirmed'],True)

    def test_ocr_missing_number_stays_unknown_without_attestation(self):
        row=ReviewedDocument.model_validate(contract_fixtures.row(document_number=None))
        self.assertEqual(self.validate(row),[]);self.assertIsNone(row.document_number)
        self.assertNotIn('number_absence_confirmed',row.model_dump(mode='json'))

    def test_canonical_bn_requires_explicit_true_known_kind_and_reason(self):
        base=contract_fixtures.row(document_kind='cmr',document_number='B/N',number_absence_confirmed=True,manual_reason='Checked original')
        for change in ({'number_absence_confirmed':None},{'number_absence_confirmed':False},{'document_kind':'other'},
                       {'manual_reason':None},{'manual_reason':' x '}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.validate(ReviewedDocument.model_validate({**base,**change}))

    def test_attestation_cannot_replace_a_present_or_unknown_number(self):
        for number in (None,'INV-001'):
            with self.subTest(number=number),self.assertRaises(ValueError):
                self.validate(ReviewedDocument.model_validate(contract_fixtures.row(document_number=number,number_absence_confirmed=True,manual_reason='Checked original')))

    def test_noncanonical_aliases_are_never_automatically_normalised(self):
        for number in ('b/n','BN',' B/N ','B / N','B\\N','B.N.','B-N','б/н','Ｂ／Ｎ',
                       'B/N (be numerio)','B/N extra','B / N papildomas tekstas','б/н (без номера)'):
            with self.subTest(number=number),self.assertRaises(ValueError):
                self.validate(ReviewedDocument.model_validate(contract_fixtures.row(document_number=number,number_absence_confirmed=True,manual_reason='Checked original')))

    def test_literal_number_series_with_bn_prefix_remains_a_number(self):
        for number in ('BN-2026-001','B/N-123'):
            with self.subTest(number=number):
                row=ReviewedDocument.model_validate(contract_fixtures.row(document_number=number,manual_reason='Read actual printed number'))
                self.assertEqual(self.validate(row),[])

    def test_described_legacy_marker_is_readable_but_not_a_new_write(self):
        row=ReviewedDocument.model_validate(contract_fixtures.row(document_number='B/N (be numerio)',manual_reason='Historical reviewed value'))
        serialized=row.model_dump(mode='json')
        self.assertEqual(serialized['document_number'],'B/N (be numerio)')
        self.assertNotIn('number_absence_confirmed',serialized)
        self.assertEqual(ReviewedDocument.model_validate(serialized).model_dump(mode='json'),serialized)
        with self.assertRaises(ValueError):self.validate(row)

    def test_number_absence_is_not_number_evidence_even_when_bn_is_printed(self):
        row=ReviewedDocument.model_validate(contract_fixtures.row(document_kind='cmr',document_number='B/N',number_absence_confirmed=True,
            manual_reason='Original checked',field_provenance={'document_number':contract_fixtures.evidence('B/N')}))
        with self.assertRaises(ValueError):validate_review_documents([row],contract_fixtures.source('B/N'))

    def test_strict_boolean_only_and_legacy_serialization_exact(self):
        for value in (1,0,'true','false'):
            with self.subTest(value=value),self.assertRaises(ValidationError):
                ReviewedDocument.model_validate(contract_fixtures.row(number_absence_confirmed=value))
        old=SaveReviewIn.model_validate(contract_fixtures.request()).model_dump(mode='json')
        self.assertNotIn('number_absence_confirmed',old['documents'][0])
        encoded=json.dumps(old,sort_keys=True,ensure_ascii=True,separators=(',',':'))
        # Captured from the actual pre-change contracts.py and these anonymous
        # fixed UUID fixtures; not recomputed by the new DTO implementation.
        self.assertEqual(hashlib.sha256(encoded.encode()).hexdigest(),'0733137867d95de66c54b26d3fe151e1dde17669cc6019b52d3808f085f94cd7')
        again=SaveReviewIn.model_validate(old).model_dump(mode='json')
        self.assertEqual(json.dumps(again,sort_keys=True,ensure_ascii=True,separators=(',',':')),encoded)
        self.assertEqual(hashlib.sha256(encoded.encode()).hexdigest(),hashlib.sha256(json.dumps(again,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest())


class NumberlessPGTests(unittest.TestCase):
    def setUp(self):
        if not os.getenv('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            raise RuntimeError('The isolated synthetic PG13 fixture is required; no production/SQLite fallback')
        self.base=review_fixtures.DocumentRegisterReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fx=self.base.fixture;self.helper=self.base.helper

    def payload(self, kind='cmr'):
        body=self.base.payload();body['documents']=body['documents'][:1]
        body['documents'][0].update(document_kind=kind,document_number='B/N',number_absence_confirmed=True,
            manual_reason='Staff checked the original: this document has no assigned number')
        body['documents'][0]['field_provenance']['document_number']=None
        return body

    def original_hashes(self):
        return {str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in self.fx.root.rglob('original')}

    def legacy(self, *, applied=False, numbered=False):
        # Synthetic seed models an already persisted pre-feature ledger. It
        # deliberately bypasses new-write validation, never touches real data.
        body=self.base.payload() if numbered else self.payload()
        for row in body['documents']:row.pop('number_absence_confirmed',None)
        request=SaveReviewIn.model_validate(body).model_dump(mode='json')
        with self.fx.sessions() as db:
            draft,_,cid=packages._context(db,1,1)
            ledger,entry=reviews._append(draft,cid,1,reviews._ledger(draft,cid),'review',request)
            apply=None
            if applied:
                source=preview.inspect_register_in_session(db,draft_id=1,actor_user_id=1)
                files={file['document_id']:file for file in source['files'] if file['state']=='available'}
                data=deepcopy(draft.extracted_data)
                data['summary']['document_register']=reviews._projection(entry,request['documents'],files,source['source_fingerprint'])
                draft.extracted_data=data
                apply=self.base.apply_payload({'revision':1,'documents':request['documents'],'source_fingerprint':source['source_fingerprint']})
                reviews._append(draft,cid,1,ledger,'apply',apply)
            db.commit()
        return body,apply

    def test_bn_save_apply_preserves_originals_existing_summary_and_draft_status(self):
        before=self.helper.snapshot();originals=self.original_hashes()
        saved=reviews.record_review(1,1,self.payload())
        applied=reviews.apply_review(1,1,self.base.apply_payload(saved))
        self.assertTrue(applied['applied']['current'])
        after=self.helper.snapshot();row=after[0]['summary']['document_register']['documents'][0]
        self.assertEqual(row['document_number'],'B/N');self.assertIs(row['number_absence_confirmed'],True)
        self.assertEqual(row['manual_reason'],saved['documents'][0]['manual_reason'])
        self.assertEqual(after[0]['summary']['invoice'],before[0]['summary']['invoice']);self.assertEqual(after[1:3],before[1:3])
        self.assertEqual(self.original_hashes(),originals)
        self.assertFalse(applied['ready_for_submission'] or applied['handoff_available'])
        with self.fx.sessions() as db:self.assertEqual(db.get(OrderDraft,1).status,'draft')

    def test_proforma_is_preserved_but_not_a_commercial_invoice_for_goods(self):
        saved=reviews.record_review(1,1,self.payload('proforma_invoice'))
        self.assertEqual(saved['documents'][0]['document_kind'],'proforma_invoice')
        reviews.apply_review(1,1,self.base.apply_payload(saved))
        self.assertEqual(goods.inspect_goods(1,1)['confirmed_invoices'],[])

    def test_statement_and_letter_numberless_apply_are_explicit_and_do_not_become_invoices(self):
        revision=0;originals=self.original_hashes()
        for kind in ('statement','letter'):
            with self.subTest(kind=kind):
                body=self.payload(kind);body['expected_revision']=revision
                saved=reviews.record_review(1,1,body)
                result=reviews.apply_review(1,1,self.base.apply_payload(saved));revision=result['revision']
                row=self.helper.snapshot()[0]['summary']['document_register']['documents'][0]
                self.assertEqual(row['document_kind'],kind);self.assertEqual(row['document_number'],'B/N')
                self.assertIs(row['number_absence_confirmed'],True)
                self.assertEqual(goods.inspect_goods(1,1)['confirmed_invoices'],[])
        self.assertEqual(self.original_hashes(),originals)

    def test_old_ledger_read_and_exact_uuid_replay_preserve_every_hash(self):
        body,_=self.legacy(numbered=True);before=self.helper.snapshot()
        inspected=reviews.inspect_reviews(1,1);replay=reviews.record_review(1,1,body)
        self.assertTrue(replay['replayed']);self.assertEqual(self.helper.snapshot(),before)
        self.assertEqual(inspected['history'],replay['history'])
        self.assertTrue(all('number_absence_confirmed' not in row for row in inspected['documents']))

    def test_legacy_bn_remains_readable_replayable_but_new_apply_is_blocked(self):
        body,_=self.legacy();before=self.helper.snapshot()
        state=reviews.inspect_reviews(1,1);self.assertFalse(state['can_apply'])
        self.assertTrue(reviews.record_review(1,1,body)['replayed'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError) as exc:
            reviews.apply_review(1,1,self.base.apply_payload(state))
        self.assertEqual(str(exc.exception),'document_register_number_absence_unconfirmed')
        self.assertEqual(self.helper.snapshot(),before)

    def test_historical_bn_apply_replay_does_not_rewrite_its_projection(self):
        _,apply=self.legacy(applied=True);before=self.helper.snapshot()
        result=reviews.apply_review(1,1,apply)
        self.assertTrue(result['replayed']);self.assertEqual(self.helper.snapshot(),before)

    def test_confirming_legacy_bn_adds_new_review_only_leaves_old_entry_intact(self):
        self.legacy();before=self.helper.snapshot()[0][reviews.KEY]['entries'][0]
        body=self.payload();body.update(expected_revision=1)
        body['documents'][0]['logical_id']=before['request']['documents'][0]['logical_id']
        saved=reviews.record_review(1,1,body)
        self.assertTrue(saved['can_apply']);self.assertEqual(saved['revision'],2)
        self.assertEqual(self.helper.snapshot()[0][reviews.KEY]['entries'][0],before)

    def test_bn_new_intent_reuses_uuid_or_stale_revision_cannot_overwrite(self):
        body=self.payload();reviews.record_review(1,1,body);before=self.helper.snapshot()
        changed=deepcopy(body);changed['documents'][0]['manual_reason']='A different staff explanation'
        with self.assertRaises(packages.DeclarationAttachmentConflictError):reviews.record_review(1,1,changed)
        changed['request_id']=str(uuid4())
        with self.assertRaises(packages.DeclarationAttachmentConflictError):reviews.record_review(1,1,changed)
        self.assertEqual(self.helper.snapshot(),before)

    def test_source_change_blocks_bn_apply_without_changing_review(self):
        saved=reviews.record_review(1,1,self.payload())
        with self.fx.sessions() as db:
            job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==1))
            job.updated_at=job.updated_at+timedelta(seconds=1);db.commit()
        before=self.helper.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):reviews.apply_review(1,1,self.base.apply_payload(saved))
        self.assertEqual(self.helper.snapshot(),before)


if __name__=='__main__':unittest.main()
