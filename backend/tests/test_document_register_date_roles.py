"""Date-role addition preserves historical requests and never invents issue dates."""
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
from app.domain.document_register import reviews, preview
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft
from app.models.document_ingest import DocumentIngest


class DocumentDateContractTests(unittest.TestCase):
    def row(self, **changes):
        return ReviewedDocument.model_validate(contract_fixtures.row(**changes))

    def validate(self, row, body='2026-10-09'):
        return validate_review_documents([row], contract_fixtures.source(body))

    def test_historical_serialized_shape_and_fixed_hash_are_unchanged(self):
        old=SaveReviewIn.model_validate(contract_fixtures.request()).model_dump(mode='json')
        doc=old['documents'][0]
        self.assertNotIn('document_date',doc);self.assertNotIn('document_date_role',doc)
        self.assertEqual(set(doc['field_provenance']),{'document_number','issue_date','issuer'})
        encoded=json.dumps(old,sort_keys=True,ensure_ascii=True,separators=(',',':'))
        self.assertEqual(hashlib.sha256(encoded.encode()).hexdigest(),'0733137867d95de66c54b26d3fe151e1dde17669cc6019b52d3808f085f94cd7')
        self.assertEqual(SaveReviewIn.model_validate_json(encoded).model_dump(mode='json'),old)

    def test_loading_date_needs_explicit_human_reason_even_when_cited(self):
        base={'document_date':'2026-10-09','document_date_role':'loading',
              'field_provenance':{'document_date':contract_fixtures.evidence('2026-10-09')}}
        for reason in (None,' x '):
            with self.subTest(reason=reason),self.assertRaisesRegex(ValueError,'loading_date_explicit_review_required'):
                self.validate(self.row(**base,manual_reason=reason))
        row=self.row(**base,manual_reason='Original checked: document reference date is its loading date')
        self.assertEqual(self.validate(row),[])
        self.assertIsNone(row.issue_date)

    def test_populated_reference_date_requires_known_role(self):
        for role in (None,'unknown'):
            with self.subTest(role=role),self.assertRaisesRegex(ValueError,'document_date_role_required'):
                self.validate(self.row(document_date='2026-10-09',document_date_role=role,manual_reason='Checked original'))
        for role in ('expiry','production','Loading',True,1):
            with self.subTest(role=role),self.assertRaises(ValidationError):
                self.row(document_date_role=role)

    def test_role_without_date_is_only_an_unconfirmed_todo(self):
        for role in ('unknown','issue','loading'):
            with self.subTest(role=role):
                self.assertEqual(self.validate(self.row(document_date_role=role)),[])
                with self.assertRaisesRegex(ValueError,'document_date_role_requires_value'):
                    self.validate(self.row(document_date_role=role,confirmed=True))
        with self.assertRaisesRegex(ValueError,'document_date_evidence_without_value'):
            self.validate(self.row(field_provenance={'document_date':contract_fixtures.evidence('2026-10-09')}))

    def test_issue_date_consistency_and_distinct_loading_date_are_preserved(self):
        issue=self.row(document_date='2026-10-09',document_date_role='issue',issue_date='2026-10-09',manual_reason='Checked both fields')
        self.assertEqual(self.validate(issue),[])
        with self.assertRaisesRegex(ValueError,'document_issue_date_conflict'):
            self.validate(self.row(document_date='2026-10-09',document_date_role='issue',issue_date='2026-10-27',manual_reason='Checked original'))
        loading=self.row(document_date='2026-10-09',document_date_role='loading',issue_date='2026-10-27',manual_reason='Different dates and roles verified')
        self.assertEqual(self.validate(loading),[])
        self.assertEqual(loading.issue_date,'2026-10-27')

    def test_document_date_reuses_strict_iso_and_ambiguous_printed_date_gate(self):
        for value in ('2026-02-30','09.10.2026','2026-1-01',1,'２０２６-10-09','2026-10-09\n'):
            with self.subTest(value=value),self.assertRaises(ValidationError):
                self.row(document_date=value,document_date_role='issue')
        cited={'document_date':contract_fixtures.evidence('09.10.2026')}
        with self.assertRaisesRegex(ValueError,'manual_reason_required'):
            self.validate(self.row(document_date='2026-10-09',document_date_role='issue',field_provenance=cited),'09.10.2026')
        row=self.row(document_date='2026-10-09',document_date_role='loading',field_provenance=cited,manual_reason='Original date and day/month order checked')
        self.assertEqual(self.validate(row,'09.10.2026'),[])

    def test_document_date_citation_cannot_be_forged_or_escape_document(self):
        for citation in (contract_fixtures.evidence('2026-10-08'),contract_fixtures.evidence('2026-10-09',start=1),
                         contract_fixtures.evidence('2026-10-09',page=2)):
            with self.subTest(citation=citation),self.assertRaises(ValueError):
                self.validate(self.row(document_date='2026-10-09',document_date_role='loading',
                    manual_reason='Checked loading date',field_provenance={'document_date':citation}))

    def test_unicode_codepoint_document_date_evidence_and_source_unchanged(self):
        files=contract_fixtures.source('😀 2026-10-09');before=deepcopy(files)
        row=self.row(document_date='2026-10-09',document_date_role='issue',
            field_provenance={'document_date':contract_fixtures.evidence('2026-10-09',start=2)})
        self.assertEqual(validate_review_documents([row],files),[]);self.assertEqual(files,before)
        self.assertEqual(row.model_dump(mode='json')['field_provenance']['document_date']['start'],2)


class DocumentDatePGTests(unittest.TestCase):
    def setUp(self):
        if not os.getenv('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            raise RuntimeError('Isolated synthetic PG13 fixture required; never production or SQLite fallback')
        self.base=review_fixtures.DocumentRegisterReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fx=self.base.fixture;self.helper=self.base.helper

    def payload(self):
        body=self.base.payload();body['documents']=body['documents'][:1]
        row=body['documents'][0]
        row.update(document_kind='origin_certificate',issue_date=None,document_date='2026-10-09',document_date_role='loading',
                   issuer='JOINT STOCK COMPANY EXAMPLE',manual_reason='Original checked: loading date selected as document reference date')
        row['field_provenance']['issue_date']=None
        return body

    def original_hashes(self):
        return {str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in self.fx.root.rglob('original')}

    def test_loading_date_save_apply_keeps_role_without_rewriting_old_summary(self):
        before=self.helper.snapshot();originals=self.original_hashes();body=self.payload()
        saved=reviews.record_review(1,1,body);result=reviews.apply_review(1,1,self.base.apply_payload(saved))
        self.assertTrue(result['applied']['current'])
        after=self.helper.snapshot();row=after[0]['summary']['document_register']['documents'][0]
        self.assertEqual(row['document_date'],'2026-10-09');self.assertEqual(row['document_date_role'],'loading')
        self.assertIsNone(row['issue_date']);self.assertEqual(row['issuer'],'JOINT STOCK COMPANY EXAMPLE')
        self.assertEqual(after[0]['summary']['invoice'],before[0]['summary']['invoice']);self.assertEqual(after[1:3],before[1:3])
        self.assertEqual(self.original_hashes(),originals);self.assertFalse(result['ready_for_submission'] or result['handoff_available'])
        with self.fx.sessions() as db:self.assertEqual(db.get(OrderDraft,1).status,'draft')

    def test_date_review_and_apply_exact_replays_do_not_duplicate_history(self):
        body=self.payload();saved=reviews.record_review(1,1,body);apply=self.base.apply_payload(saved)
        reviews.apply_review(1,1,apply);before=self.helper.snapshot()
        self.assertTrue(reviews.record_review(1,1,body)['replayed']);self.assertTrue(reviews.apply_review(1,1,apply)['replayed'])
        self.assertEqual(self.helper.snapshot(),before)

    def test_legacy_review_replay_and_new_additive_review_preserve_old_receipt(self):
        body=self.base.payload();first=reviews.record_review(1,1,body);before=self.helper.snapshot()
        self.assertTrue(reviews.record_review(1,1,body)['replayed']);self.assertEqual(self.helper.snapshot(),before)
        new=deepcopy(body);new.update(request_id=str(uuid4()),expected_revision=1)
        new['documents'][0].update(document_date='2026-10-09',document_date_role='loading',manual_reason='Loading date separately checked')
        saved=reviews.record_review(1,1,new);after=self.helper.snapshot()[0][reviews.KEY]['entries']
        self.assertEqual(saved['revision'],2);self.assertEqual(after[0],before[0][reviews.KEY]['entries'][0])
        self.assertEqual(first['history'][0]['receipt_sha256'],after[0]['receipt_sha256'])

    def test_changed_date_role_requires_reason_and_uuid_cas(self):
        body=self.payload();saved=reviews.record_review(1,1,body);before=self.helper.snapshot()
        changed=deepcopy(body);changed['documents'][0]['document_date']='2026-10-10'
        with self.assertRaises(packages.DeclarationAttachmentConflictError):reviews.record_review(1,1,changed)
        changed.update(request_id=str(uuid4()),expected_revision=saved['revision'])
        changed['documents'][0].update(document_date_role='issue',manual_reason=None)
        with self.assertRaisesRegex(ValueError,'manual_reason_required'):reviews.record_review(1,1,changed)
        self.assertEqual(self.helper.snapshot(),before)

    def test_invalid_new_date_role_rejected_without_any_database_mutation(self):
        for change in ({'document_date_role':'unknown'},{'manual_reason':None},
                       {'document_date':None},{'document_date_role':'issue','issue_date':'2026-10-27'}):
            body=self.payload();body['documents'][0].update(change);before=self.helper.snapshot()
            with self.subTest(change=change),self.assertRaises(ValueError):reviews.record_review(1,1,body)
            self.assertEqual(self.helper.snapshot(),before)

    def test_invalid_historical_date_stays_replayable_but_new_apply_is_blocked(self):
        body=self.payload();body['documents'][0]['document_date_role']='unknown'
        request=SaveReviewIn.model_validate(body).model_dump(mode='json')
        with self.fx.sessions() as db:
            draft,_,cid=packages._context(db,1,1)
            reviews._append(draft,cid,1,reviews._ledger(draft,cid),'review',request);db.commit()
        before=self.helper.snapshot();state=reviews.inspect_reviews(1,1)
        self.assertFalse(state['can_apply']);self.assertTrue(reviews.record_review(1,1,body)['replayed'])
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError,'document_register_date_role_unconfirmed'):
            reviews.apply_review(1,1,self.base.apply_payload(state))
        self.assertEqual(self.helper.snapshot(),before)

    def test_source_change_blocks_date_apply_preserving_all_decisions(self):
        saved=reviews.record_review(1,1,self.payload())
        with self.fx.sessions() as db:
            job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==1))
            job.updated_at=job.updated_at+timedelta(seconds=1);db.commit()
        before=self.helper.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):reviews.apply_review(1,1,self.base.apply_payload(saved))
        self.assertEqual(self.helper.snapshot(),before)


if __name__=='__main__':unittest.main()
