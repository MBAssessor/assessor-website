"""Private PostgreSQL v3 review journal; no source history or approval attestation."""
import os
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from types import SimpleNamespace
import time
from uuid import uuid4
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from sqlalchemy import text, event
from sqlalchemy.orm import sessionmaker
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_context_reviews as reviews
from app.domain.preparation import description_sources as sources
import test_preparation_description_context_links as fixtures


class ControlKeyTests(unittest.TestCase):
    def test_both_journals_are_context_control_keys(self):
        self.assertIn('_preparation_description_reviews_v1', packages.CONTROL_KEYS)
        self.assertIn('_preparation_description_reviews_v2', packages.CONTROL_KEYS)
        self.assertIn('_preparation_description_reviews_v3', packages.CONTROL_KEYS)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class RevisionReviewTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.ContextLinkTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.base.fixture
        self.record_id = self.helper.record_id
        with self.helper.base.engine.begin() as c:
            c.exec_driver_sql(f'GRANT INSERT ON audit_log TO "{self.helper.base.app}"')
            c.exec_driver_sql(f'GRANT USAGE ON SEQUENCE audit_log_id_seq TO "{self.helper.base.app}"')
        self.sessions = sessionmaker(bind=self.helper.base.app_engine)
        with self.fixture.sessions() as db:
            self.ingest_id=db.execute(text('SELECT id FROM document_ingests WHERE draft_document_id=3')).scalar_one()
        self.payload = dict(request_id=str(uuid4()), expected_revision=0,
            expected_link_fingerprint=self.helper.preview()['fingerprint'], link=deepcopy(self.helper.payload),
            reviewed_correspondence=True, correspondence_reason='Exact synthetic item correspondence checked',
            reviewed_source_role=True, source_role_reason='Synthetic document author checked separately',
            reviewed_property=True, property_reason='Quoted material applies to this exact item')

    def save(self, payload=None, actor=1):
        with patch.object(packages, 'SessionLocal', self.sessions):
            return reviews.record_description_context_review(self.helper.schema, 1, actor, self.record_id,
                self.payload if payload is None else payload)

    def inspect(self):
        with patch.object(packages, 'SessionLocal', self.sessions):
            return reviews.inspect_description_context_reviews(self.helper.schema, 1, 1)

    def freshness(self, receipt):
        with patch.object(packages, 'SessionLocal', self.sessions):
            return reviews.inspect_description_context_review_freshness(self.helper.schema, 1, 1, receipt)

    def test_append_retains_exact_revision_receipt_and_retry_has_single_audit(self):
        preview = self.helper.preview()
        first, retry = self.save(), self.save()
        self.assertTrue(first['changed'])
        self.assertTrue(retry['replayed'])
        self.assertEqual(first['entries'], retry['entries'])
        entry = first['entries'][0]
        self.assertEqual(entry['link_receipt'], preview)
        self.assertEqual(self.helper.preview(), preview)
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log WHERE event_type='preparation_description_context_review_recorded'")).scalar_one(), 1)
        for key in ('approved', 'eligible_for_mapping', 'business_rules_checked', 'ready_for_submission', 'handoff_available'):
            self.assertFalse(first[key])

    def test_changed_intent_stale_revision_and_stale_link_never_append(self):
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.save({**self.payload, 'expected_link_fingerprint':'a'*64})
        self.save()
        for change in ({'property_reason':'Different synthetic review'}, {'request_id':str(uuid4())}):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.save({**self.payload, **change})
        self.assertEqual(self.inspect()['revision'], 1)

    def test_separate_reasons_explicit_checks_and_v2_contract_required(self):
        for key in ('correspondence_reason', 'source_role_reason', 'property_reason'):
            with self.assertRaises(ValidationError):
                self.save({**self.payload, key:' '})
        for key in ('reviewed_correspondence', 'reviewed_source_role', 'reviewed_property'):
            with self.assertRaises(ValidationError):
                self.save({**self.payload, key:False})
        old = deepcopy(self.payload)
        old['link'].pop('contract_version')
        old['link'].pop('expected_revision_receipt_sha256')
        old['link'].pop('expected_context_receipt_sha256')
        with self.assertRaises(ValidationError):
            self.save(old)
        self.assertEqual(self.inspect()['revision'], 0)

    def test_source_change_restore_invalidates_freshness_but_retry_is_historical(self):
        first = self.save()
        receipt = first['entries'][0]['receipt_sha256']
        fresh = self.freshness(receipt)
        self.assertEqual(fresh['dataset_history']['state'], 'unchanged_in_retained_versions')
        self.assertNotIn('stale', fresh['state'])
        for value in ('synthetic-modification', None):
            with self.helper.base.app_engine.begin() as c:
                c.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                    {'v':value, 'id':self.ingest_id})
        self.assertIn('stale', self.freshness(receipt)['state'])
        self.assertEqual(self.save()['entries'], first['entries'])
        self.assertFalse(self.freshness(receipt)['source_change_history_verified'])

    def test_context_change_restore_invalidates_review_and_preserves_exact_retry(self):
        first=self.save()
        receipt=first['entries'][0]['receipt_sha256']
        for value in ('synthetic-change','context.txt'):
            with self.helper.base.app_engine.begin() as c:
                c.execute(text('UPDATE order_documents SET filename_original=:v WHERE id=1'),{'v':value})
        self.assertIn('stale',self.freshness(receipt)['state'])
        self.assertEqual(self.save()['entries'],first['entries'])
        self.assertFalse(self.freshness(receipt)['context_change_history_verified'])

    def test_real_audit_insert_failure_rolls_back_entire_append(self):
        def fail(_c, _cur, sql, _p, _ctx, _many):
            if sql.lstrip().upper().startswith('INSERT INTO AUDIT_LOG'):
                raise RuntimeError('synthetic audit SQL failure')
        event.listen(self.helper.base.app_engine, 'before_cursor_execute', fail)
        try:
            with self.assertRaises(RuntimeError):
                self.save()
        finally:
            event.remove(self.helper.base.app_engine, 'before_cursor_execute', fail)
        self.assertEqual(self.inspect()['revision'], 0)
        self.assertTrue(self.save()['changed'])

    def test_auth_before_original_and_old_v1_history_is_preserved(self):
        with patch.object(sources, 'verified_bytes') as original:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.save(actor=2)
            original.assert_not_called()
        with self.fixture.sessions() as db:
            from app.models import OrderDraft
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = {**draft.extracted_data, '_preparation_description_reviews_v1':{'legacy':'retained'}}
            db.commit()
        self.save()
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(OrderDraft, 1).extracted_data['_preparation_description_reviews_v1'], {'legacy':'retained'})

    def test_corrupted_receipt_rejected_without_replacing_history(self):
        first = self.save()
        baseline = first['entries'][0]
        cases = [('content', 'approved', True), ('content', 'source_evidence_verified', True),
            ('content', 'client_id', 999), ('content', 'document_id', 999), ('content', 'literal', 'plastic'),
            ('content', 'location', {'kind':'extraction_text','start':999,'end':1000}),
            ('binding', 'revision', None), ('binding', 'revision', -1),
            ('binding', 'insertion_revision', 2**62), ('binding', 'ingest_id', 999),
            ('binding', 'schema_oid', True), ('binding', 'database_oid', 0),
            ('binding', 'source_relation_oid', -1), ('binding', 'token', 'bad'), ('binding', 'epoch', 'bad'),
            ('context','approved',True),('context','context_change_history_verified',True),
            ('context_binding','schema_oid',True),('context_binding','database_oid',0),
            ('links','client_id',999),('links','document_id',999),('links','inbound_linked_document_id',999),
            ('observation','source_id',999),('observation','revision',None),('observation','epoch','bad'),
            ('observation','approved',True),('observation','state','legacy_history_unavailable')]
        for section, field, value in cases:
            entry = deepcopy(baseline)
            preview = entry['link_receipt']
            revision = preview['content_revision']
            context=preview['content_context']
            targets={'content':preview['content'],'binding':revision['binding'],'context':context,
                'context_binding':context['binding'],'links':context['binding']['links'],
                'observation':context['binding']['context_observations'][0]}
            target=targets[section]
            target[field] = value
            content = preview['content']
            content['receipt_sha256'] = sources.artifact_digest({k:v for k,v in content.items() if k!='receipt_sha256'})
            revision['content'] = deepcopy(content)
            revision['binding']['content_receipt_sha256'] = content['receipt_sha256']
            preview['content_revision_sha256'] = sources.artifact_digest(revision)
            context['content']=deepcopy(content)
            preview['content_context_sha256']=sources.artifact_digest(context)
            entry['request']['link']['expected_content_receipt_sha256'] = content['receipt_sha256']
            entry['request']['link']['expected_revision_receipt_sha256'] = preview['content_revision_sha256']
            entry['request']['link']['expected_context_receipt_sha256']=preview['content_context_sha256']
            preview['fingerprint'] = sources.artifact_digest({k:v for k,v in preview.items() if k!='fingerprint'})
            entry['request']['expected_link_fingerprint'] = preview['fingerprint']
            entry['intent_sha256'] = reviews._intent(self.helper.schema, 1, entry['client_id'], 1, self.record_id, entry['request'])
            entry['link_receipt_sha256'] = sources.artifact_digest(preview)
            entry['receipt_sha256'] = sources.artifact_digest({k:v for k,v in entry.items() if k!='receipt_sha256'})
            draft = SimpleNamespace(id=1, extracted_data={reviews.KEY:{'version':3,'revision':1,'entries':[entry]}})
            with self.subTest(section=section, field=field), self.assertRaises(packages.DeclarationAttachmentConflictError):
                reviews._ledger(draft, baseline['client_id'], self.helper.schema)
        with self.fixture.sessions() as db:
            from app.models import OrderDraft
            draft = db.get(OrderDraft, 1)
            value = deepcopy(draft.extracted_data)
            value[reviews.KEY]['entries'][0]['link_receipt']['approved'] = True
            draft.extracted_data = value
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.inspect()

    def test_concurrent_distinct_requests_have_one_revision_winner(self):
        other = {**self.payload, 'request_id':str(uuid4())}
        entered, release, counter_lock = Event(), Event(), Lock()
        count = 0
        real = reviews.context_links.preview_context_description_link_in_session
        def pause_first(*args, **kwargs):
            nonlocal count
            with counter_lock:
                count += 1
                first = count == 1
            if first:
                entered.set()
                if not release.wait(6):
                    raise AssertionError('synthetic writer gate timed out')
            return real(*args, **kwargs)
        def attempt(payload):
            try:
                return reviews.record_description_context_review(self.helper.schema, 1, 1, self.record_id, payload)['changed']
            except packages.DeclarationAttachmentConflictError:
                return False
        with patch.object(packages, 'SessionLocal', self.sessions), patch.object(reviews.context_links,
                'preview_context_description_link_in_session', side_effect=pause_first), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(attempt, self.payload)
            try:
                self.assertTrue(entered.wait(3))
                second = pool.submit(attempt, other)
                blocked = False
                deadline = time.monotonic()+2
                while time.monotonic() < deadline:
                    with self.helper.base.engine.connect() as c:
                        blocked = c.execute(text('SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_stat_activity '
                            'WHERE usename=:role AND cardinality(pg_catalog.pg_blocking_pids(pid))>0)'),
                            {'role':self.helper.base.app}).scalar_one()
                    if blocked:
                        break
                    time.sleep(.03)
                self.assertTrue(blocked, 'second writer must actually wait for first draft lock')
            finally:
                release.set()
            outcomes = [first.result(), second.result()]
        self.assertEqual(sorted(outcomes), [False, True])
        self.assertEqual(self.inspect()['revision'], 1)
