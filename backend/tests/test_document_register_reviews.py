"""Local synthetic PG13-compatible decisions, replay, conflict and atomicity tests."""
from copy import deepcopy
from datetime import datetime, timedelta
from uuid import uuid4
from unittest.mock import patch
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm.attributes import flag_modified
import threading
import time

from app.api.v1.endpoints.document_register import router, original_router
from app.core.deps import get_current_user
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview, reviews
from app.domain.document_register import candidates
from app.models import User, OrderDraft, DraftDocument
from app.models.audit_log import AuditLog
from app.models.document_ingest import DocumentIngest
import test_document_register_preview as preview_fixtures


class DocumentRegisterReviewTests(unittest.TestCase):
    def setUp(self):
        self.helper = preview_fixtures.DocumentRegisterPreviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture

    def payload(self, *, revision=0):
        source = preview.inspect_register(1, 1)
        file = source['files'][0]
        documents = []
        for candidate in file['analysis']['documents']:
            values = {field: None for field in ('document_number', 'issue_date', 'issuer')}
            provenance = {field: None for field in values}
            for field in candidate['field_candidates']:
                if values[field['field_name']] is None and field['normalized_value'] is not None:
                    values[field['field_name']] = field['normalized_value']
                    provenance[field['field_name']] = {k:field[k] for k in ('page', 'start', 'end', 'raw_value')}
            documents.append(dict(logical_id=str(uuid4()), document_id=1,
                page_start=candidate['page_start'], page_end=candidate['page_end'],
                document_kind=candidate['document_kind'], purpose=candidate['purpose'],
                confirmed=True, field_provenance=provenance, manual_reason=None, **values))
        return {'request_id':str(uuid4()), 'expected_revision':revision,
                'expected_source_fingerprint':source['source_fingerprint'],
                'documents':documents, 'reason':'Synthetic source review', 'reviewed':True}

    def save(self, payload):
        return reviews.record_review(1, 1, payload)

    def apply_payload(self, saved):
        return {'request_id':str(uuid4()), 'expected_revision':saved['revision'],
                'expected_source_fingerprint':saved['source_fingerprint'],
                'logical_ids':[d['logical_id'] for d in saved['documents']], 'reviewed':True}

    def test_save_and_apply_preserve_old_fields_originals_and_write_one_audit_each(self):
        before = self.helper.snapshot()
        saved = self.save(self.payload())
        self.assertEqual(saved['revision'], 1)
        self.assertTrue(saved['source_current'])
        self.assertEqual(self.helper.snapshot()[0]['summary'], before[0]['summary'])
        result = reviews.apply_review(1, 1, self.apply_payload(saved))
        self.assertTrue(result['applied']['current'])
        self.assertFalse(result['ready_for_submission'] or result['handoff_available'])
        after = self.helper.snapshot()
        self.assertEqual(after[0]['summary']['invoice'], before[0]['summary']['invoice'])
        self.assertEqual(len(after[0]['summary']['document_register']['documents']), 2)
        self.assertEqual(after[1:3], before[1:3])
        self.assertEqual(after[3], before[3] + 2)

    def test_exact_replay_returns_original_receipt_even_after_a_later_review(self):
        first_payload = self.payload()
        first = self.save(first_payload)
        second_payload = deepcopy(first_payload)
        second_payload.update(request_id=str(uuid4()), expected_revision=1, reason='Second synthetic review')
        second = self.save(second_payload)
        before = self.helper.snapshot()
        replay = self.save(first_payload)
        self.assertEqual(replay['revision'], second['revision'])
        self.assertEqual(replay['operation_receipt'], first['operation_receipt'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(before, self.helper.snapshot())

    def test_reused_uuid_changed_intent_and_old_revision_conflict(self):
        payload = self.payload()
        self.save(payload)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.save(dict(payload, reason='Different intent'))
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.save(dict(payload, request_id=str(uuid4())))

    def test_audit_insert_failure_rolls_back_decisions_and_projection(self):
        saved = self.save(self.payload())
        before = self.helper.snapshot()
        def fail_audit(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().lower().startswith('insert into audit_log'):
                raise RuntimeError('Synthetic audit INSERT failure')
        event.listen(self.fixture.engine, 'before_cursor_execute', fail_audit)
        try:
            with self.assertRaisesRegex(RuntimeError, 'audit INSERT failure'):
                reviews.apply_review(1, 1, self.apply_payload(saved))
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', fail_audit)
        self.assertEqual(before, self.helper.snapshot())

    def test_null_reason_cannot_clear_an_existing_number_and_never_raises_500(self):
        payload = self.payload()
        self.save(payload)
        changed = deepcopy(payload)
        changed.update(request_id=str(uuid4()), expected_revision=1)
        changed['documents'][0]['document_number'] = None
        changed['documents'][0]['field_provenance']['document_number'] = None
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.save(changed)
        changed['documents'][0]['manual_reason'] = 'Explicitly cleared after synthetic review'
        result = self.save(changed)
        self.assertIsNone(result['documents'][0]['document_number'])

    def test_reprocessing_and_change_restore_preserve_history_but_revoke_apply(self):
        saved = self.save(self.payload())
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            old = job.updated_at
            job.updated_at = old + timedelta(seconds=1)
            db.commit()
        current = reviews.inspect_reviews(1, 1)
        self.assertFalse(current['source_current'])
        self.assertEqual(current['documents'], saved['documents'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            reviews.apply_review(1, 1, self.apply_payload(saved))
        # Current runtime timestamps are an observation, not a protected R2 ledger.
        self.assertEqual(len(current['history']), 1)

    def test_new_analyzer_rejects_old_ui_apply_and_preserves_saved_review_history(self):
        saved = self.save(self.payload())
        old_apply = self.apply_payload(saved)
        before = self.helper.snapshot()
        with patch.object(candidates, 'ANALYZER_VERSION', 'synthetic_next_rules_version'):
            current = reviews.inspect_reviews(1, 1)
            self.assertFalse(current['source_current'])
            self.assertEqual(current['documents'], saved['documents'])
            self.assertEqual(len(current['history']), 1)
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                reviews.apply_review(1, 1, old_apply)
        self.assertEqual(before, self.helper.snapshot())

    def test_rebuilt_or_tampered_projection_does_not_claim_applied_current(self):
        saved = self.save(self.payload())
        reviews.apply_review(1, 1, self.apply_payload(saved))
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data['summary'].pop('document_register')
            draft.extracted_data = data
            db.commit()
        self.assertFalse(reviews.inspect_reviews(1, 1)['applied']['current'])

    def test_projection_type_tamper_is_not_equal_to_the_confirmed_projection(self):
        saved = self.save(self.payload())
        reviews.apply_review(1, 1, self.apply_payload(saved))
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data['summary']['document_register']['documents'][0]['confirmed'] = 1
            draft.extracted_data = data
            # SQLAlchemy JSON equality also treats True == 1; force the malformed
            # persisted value to model an external write rather than a no-op.
            flag_modified(draft, 'extracted_data')
            db.commit()
        self.assertFalse(reviews.inspect_reviews(1, 1)['applied']['current'])

    def test_unconfirmed_row_cannot_be_applied(self):
        payload = self.payload()
        payload['documents'][0]['confirmed'] = False
        saved = self.save(payload)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            reviews.apply_review(1, 1, self.apply_payload(saved))

    def test_extraction_summary_rebuild_retains_staff_register_and_history(self):
        from app.domain.drafts.service import _build_draft_summary
        saved = self.save(self.payload())
        reviews.apply_review(1, 1, self.apply_payload(saved))
        before = self.helper.snapshot()[0]
        with self.fixture.sessions() as db:
            _build_draft_summary(db, draft_id=1, actor_user_id=1)
        after = self.helper.snapshot()[0]
        self.assertEqual(before['summary']['document_register'], after['summary']['document_register'])
        self.assertEqual(before[reviews.KEY], after[reviews.KEY])

    def test_history_checksum_tamper_is_rejected_without_repair(self):
        self.save(self.payload())
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data[reviews.KEY]['entries'][0]['actor_id'] = 2
            draft.extracted_data = data
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            reviews.inspect_reviews(1, 1)

    def test_review_only_does_not_change_attachment_source_snapshot(self):
        with self.fixture.sessions() as db:
            draft, docs, _ = packages._context(db, 1, 1)
            before = packages._digest(packages._snapshot(draft, docs))
        self.save(self.payload())
        with self.fixture.sessions() as db:
            draft, docs, _ = packages._context(db, 1, 1)
            self.assertEqual(before, packages._digest(packages._snapshot(draft, docs)))

    def _concurrent_reviews(self, same_request):
        if self.fixture.engine.dialect.name != 'postgresql':
            self.skipTest('Requires the isolated PG13 cluster')
        payload = self.payload()
        other = deepcopy(payload)
        if not same_request:
            other['request_id'] = str(uuid4())
        audit_entered, release = threading.Event(), threading.Event()
        pids, answers, errors = {}, {}, {}
        original = packages.log_event_system
        def audit(*args, **kwargs):
            if threading.current_thread().name == 'register-A':
                audit_entered.set()
                if not release.wait(8):raise RuntimeError('Synthetic concurrency timeout')
            return original(*args, **kwargs)
        def observe(connection, cursor, statement, parameters, context, executemany):
            name = threading.current_thread().name
            if name in {'register-A','register-B'} and name not in pids and 'from order_drafts' in statement.lower():
                cursor.execute('SELECT pg_backend_pid()')
                pids[name] = cursor.fetchone()[0]
        def run(name, body):
            try:answers[name] = self.save(body)
            except Exception as exc:errors[name] = exc
        first = threading.Thread(name='register-A',target=run,args=('A',payload))
        second = threading.Thread(name='register-B',target=run,args=('B',other))
        event.listen(self.fixture.engine,'before_cursor_execute',observe)
        blocked = False
        try:
            with patch.object(packages,'log_event_system',audit):
                first.start();self.assertTrue(audit_entered.wait(5));second.start()
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if 'register-B' in pids:
                        with self.fixture.engine.connect() as db:
                            blockers = db.execute(text('SELECT pg_blocking_pids(:pid)'),{'pid':pids['register-B']}).scalar_one()
                        if pids.get('register-A') in blockers:
                            blocked = True;break
                    time.sleep(.03)
                release.set();first.join(8);second.join(8)
        finally:
            release.set()
            if first.ident:first.join(8)
            if second.ident:second.join(8)
            event.remove(self.fixture.engine,'before_cursor_execute',observe)
        self.assertTrue(blocked,'PG observer did not prove the second connection waited on the draft row')
        self.assertNotIn('A',errors)
        if same_request:
            self.assertNotIn('B',errors)
            self.assertTrue(answers['B']['replayed'])
            self.assertEqual(answers['A']['operation_receipt'],answers['B']['operation_receipt'])
        else:
            self.assertIsInstance(errors.get('B'),packages.DeclarationAttachmentConflictError)
        self.assertEqual(reviews.inspect_reviews(1,1)['revision'],1)

    def test_pg_two_connections_distinct_requests_serialize_then_conflict(self):
        self._concurrent_reviews(False)

    def test_pg_two_connections_same_request_return_one_receipt(self):
        self._concurrent_reviews(True)

    def test_api_origin_validation_and_inline_pdf_same_client(self):
        app = FastAPI()
        app.include_router(router, prefix='/api/admin/order_drafts')
        app.include_router(original_router, prefix='/api/admin/draft_documents')
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1);doc.filename = 'synthetic.pdf';db.commit()
            actor = db.get(User, 1);_ = actor.role;db.expunge(actor)
        app.dependency_overrides[get_current_user] = lambda:actor
        with TestClient(app) as client:
            base = '/api/admin/order_drafts/1/document_register'
            payload = self.payload()
            self.assertEqual(client.post(base+'/reviews',json=payload).status_code,403)
            headers={'Origin':'http://testserver','X-Document-Register-Action':'review'}
            made=client.post(base+'/reviews',json=payload,headers=headers)
            self.assertEqual(made.status_code,200,made.text)
            self.assertEqual(made.json()['operation_receipt']['request_id'],payload['request_id'])
            with patch.object(reviews,'record_review',side_effect=SQLAlchemyError('Synthetic connection lost')):
                unknown=client.post(base+'/reviews',json=payload,headers=headers)
                self.assertEqual(unknown.status_code,503)
                self.assertEqual(unknown.json()['detail'],'document_register_outcome_unknown')
            original=client.get('/api/admin/draft_documents/1/register_original')
            self.assertEqual(original.status_code,200,original.text[:100])
            self.assertTrue(original.content.startswith(b'%PDF-'))
            self.assertIn('inline',original.headers['content-disposition'])
            self.assertEqual(original.headers['cache-control'],'no-store')
            actor.id=2
            self.assertEqual(client.get('/api/admin/draft_documents/1/register_original').status_code,403)


if __name__=='__main__':unittest.main()
