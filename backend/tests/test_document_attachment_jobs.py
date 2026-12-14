"""Private synthetic durable queue, AV, source freshness and publication tests."""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import os
from uuid import uuid4
from unittest.mock import patch
import unittest

import test_document_register_preview as fixtures
from app.domain.document_register import attachment_jobs as jobs, preview
from app.domain.declarations import attachment_packager as packages
from app.models import User, OrderDraft
from app.models.document_ingest import DocumentIngest
from app.services.document_scanner import ScanVerdict
from sqlalchemy import select


class CleanScanner:
    def scan(self, data):
        return ScanVerdict('CLEAN', version='Synthetic local AV/1')


class DocumentAttachmentJobsTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DocumentRegisterPreviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.enterContext(patch.object(jobs, 'configured_scanner', return_value=CleanScanner()))

    def payload(self):
        return {'request_id': str(uuid4()), 'expected_source_fingerprint': preview.inspect_register(1, 1)['source_fingerprint']}

    def queue(self):
        return jobs.queue_jobs(1, 1, self.payload())

    def copy(self, data, sha, pages):
        output = fixtures.fixtures.pdf_bytes(len(pages))
        return {'state': 'candidate', 'data': output, 'manifest': {
            'source_sha256': sha, 'source_size': len(data), 'output_size': len(output),
            'output_sha256': hashlib.sha256(output).hexdigest(),
            'page_map': [{'source_page': page, 'output_page': i} for i, page in enumerate(pages, 1)],
            'quality': {'all_selected_pages_match': True}, 'antivirus_status': 'pending', 'can_send': False}}

    def work(self):
        return jobs.run_one(scanner=CleanScanner(), prepare_copy=self.copy)

    def test_queue_claim_publish_view_preserve_originals_and_no_tokens_or_paths(self):
        before = self.helper.snapshot()
        queued = self.queue()
        self.assertEqual(queued['queued_count'], 2)
        self.assertFalse(queued['can_send'])
        result = self.work()
        self.assertEqual(result['state'], 'needs_review')
        state = jobs.inspect_jobs(1, 1)
        ready = next(job for job in state['jobs'] if job['state'] == 'needs_review')
        self.assertTrue(ready['copy_available'])
        output, filename = jobs.read_copy(1, 1, ready['job_id'])
        self.assertTrue(output.startswith(b'%PDF-'))
        self.assertTrue(filename.endswith('.pdf'))
        public = json.dumps(state)
        self.assertNotIn('claim_token', public)
        self.assertNotIn('output.pdf', public)
        self.assertEqual(before[1:3], self.helper.snapshot()[1:3])
        self.assertEqual(before[0]['summary'], self.helper.snapshot()[0]['summary'])

    def test_uuid_replay_original_receipt_and_semantic_dedupe(self):
        payload = self.payload()
        first = jobs.queue_jobs(1, 1, payload)
        self.work()
        replay = jobs.queue_jobs(1, 1, payload)
        self.assertTrue(replay['replayed'])
        self.assertEqual(first['operation_receipt'], replay['operation_receipt'])
        other = jobs.queue_jobs(1, 1, dict(payload, request_id=str(uuid4())))
        self.assertEqual(len(other['jobs']), 2)
        self.assertEqual(first['operation_receipt']['job_ids'], other['operation_receipt']['job_ids'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            jobs.queue_jobs(1, 1, dict(payload, expected_source_fingerprint='0' * 64))

    def test_access_and_missing_candidates_fail_closed(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            jobs.queue_jobs(1, 2, self.payload())
        with self.fixture.sessions() as db:
            db.scalar(select(DocumentIngest)).scan_status = 'FAILED'
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.queue()

    def test_queue_audit_failure_rolls_back_without_jobs(self):
        payload = self.payload()
        before = self.helper.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=RuntimeError('Synthetic audit failure')):
            with self.assertRaises(RuntimeError):
                jobs.queue_jobs(1, 1, payload)
        self.assertEqual(before, self.helper.snapshot())

    def test_changed_source_before_claim_blocks_without_preparation(self):
        self.queue()
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.updated_at += timedelta(seconds=1)
            db.commit()
        with patch.object(jobs, 'prepare_pdf_copy', side_effect=AssertionError('stale preparation')):
            result = jobs.run_one(scanner=CleanScanner())
        self.assertEqual(result['state'], 'stale')
        self.assertFalse(any(j['copy_available'] for j in jobs.inspect_jobs(1, 1)['jobs']))

    def test_source_race_during_copy_prevents_publication(self):
        self.queue()
        def change(data, sha, pages):
            with self.fixture.sessions() as db:
                job = db.scalar(select(DocumentIngest))
                job.updated_at += timedelta(seconds=1)
                db.commit()
            return self.copy(data, sha, pages)
        result = jobs.run_one(scanner=CleanScanner(), prepare_copy=change)
        self.assertEqual(result['state'], 'stale')

    def test_infected_derivative_never_published(self):
        self.queue()
        scanner = type('Infected', (), {'scan': lambda self, data: ScanVerdict('INFECTED', version='Synthetic AV')})()
        result = jobs.run_one(scanner=scanner, prepare_copy=self.copy)
        self.assertEqual(result['state'], 'blocked')

    def test_expired_lease_is_blocked_never_requeued(self):
        self.queue()
        claim = jobs._claim()
        future = jobs._now() + timedelta(seconds=241)
        with patch.object(jobs, '_now', return_value=future):
            result = self.work()
        self.assertEqual(result['job_id'], claim['job']['job_id'])
        self.assertEqual(result['state'], 'blocked')
        state = jobs.inspect_jobs(1, 1)
        self.assertEqual(state['running_count'], 0)
        self.assertEqual(state['queued_count'], 1)

    def test_output_tamper_and_foreign_view_denied(self):
        queued = self.queue(); self.work()
        identity = queued['jobs'][0]['job_id']
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            jobs.read_copy(1, 2, identity)
        with self.fixture.sessions() as db:
            job = jobs._load(db.get(OrderDraft, 1))['jobs'][0]
        jobs._path(job).write_bytes(b'%PDF-tampered')
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            jobs.read_copy(1, 1, identity)

    def test_terminal_audit_failure_leaves_only_inert_file(self):
        queued = self.queue()
        original_audit = packages.log_event_system
        count = 0
        def audit(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise RuntimeError('Synthetic terminal audit failure')
            return original_audit(*args, **kwargs)
        with patch.object(packages, 'log_event_system', side_effect=audit):
            with self.assertRaisesRegex(RuntimeError, 'terminal audit'):
                self.work()
        state = jobs.inspect_jobs(1, 1)
        identity = queued['jobs'][0]['job_id']
        self.assertEqual(state['jobs'][0]['state'], 'running')
        self.assertFalse(state['jobs'][0]['copy_available'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            jobs.read_copy(1, 1, identity)

    def test_actor_revoked_after_queue_blocks_worker(self):
        self.queue()
        with self.fixture.sessions() as db:
            db.get(User, 1).is_active = False
            db.commit()
        self.assertEqual(self.work()['state'], 'blocked')

    def test_unknown_ai_proposal_remains_technical_copy(self):
        self.queue()
        class Adapter:
            identity = {'provider': 'synthetic_local', 'model': 'synthetic', 'version': '1'}
            def __call__(self, context):
                return {'identity': self.identity, 'input_sha256': context['input_sha256'], 'decisions': []}
        result = jobs.run_one(ai_adapter=Adapter(), scanner=CleanScanner(), prepare_copy=self.copy)
        self.assertEqual(result['state'], 'needs_review')
        item = next(j for j in jobs.inspect_jobs(1, 1)['jobs'] if j['state'] == 'needs_review')
        self.assertEqual(item['selection_proposal'], 'unknown')
        self.assertEqual(item['purpose'], 'review_copy')
        self.assertEqual(item['ai_assessment']['selection_status'], 'workflow_policy_missing')
        self.assertTrue(item['ai_assessment']['response_validated'])
        self.assertEqual(item['ai_assessment']['evidence_scope'], 'excerpt_only')
        self.assertEqual(item['review_scope'], 'technical_copy_quality_and_safety')
        self.assertFalse(item['can_send'])

    def test_hardlinked_output_is_denied(self):
        queued = self.queue(); self.work()
        with self.fixture.sessions() as db:
            job = jobs._load(db.get(OrderDraft, 1))['jobs'][0]
        path = jobs._path(job)
        try:
            os.link(path, path.with_name('extra-hardlink.pdf'))
        except OSError:
            self.skipTest('Hard links unavailable in synthetic test filesystem')
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            jobs.read_copy(1, 1, queued['jobs'][0]['job_id'])

    def test_read_source_freshness_and_view_audit_failure(self):
        queued = self.queue(); self.work()
        identity = queued['jobs'][0]['job_id']
        with patch.object(packages, 'log_event_system', side_effect=RuntimeError('Synthetic view audit failure')):
            with self.assertRaisesRegex(RuntimeError, 'view audit'):
                jobs.read_copy(1, 1, identity)
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.updated_at += timedelta(seconds=1)
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            jobs.read_copy(1, 1, identity)

    def test_lease_expiring_during_preparation_is_never_published(self):
        self.queue()
        future = jobs._now() + timedelta(seconds=241)
        def late(data, sha, pages):
            self.enterContext(patch.object(jobs, '_now', return_value=future))
            return self.copy(data, sha, pages)
        result = jobs.run_one(scanner=CleanScanner(), prepare_copy=late)
        self.assertEqual(result['state'], 'blocked')
        self.assertFalse(any(j['copy_available'] for j in jobs.inspect_jobs(1, 1)['jobs']))

    def test_replay_receipt_when_source_budget_unavailable(self):
        payload = self.payload()
        first = jobs.queue_jobs(1, 1, payload)
        with patch.object(jobs, '_source', side_effect=packages.DeclarationAttachmentValidationError(['synthetic_budget'])):
            result = jobs.queue_jobs(1, 1, payload)
        self.assertTrue(result['replayed'])
        self.assertEqual(first['operation_receipt'], result['operation_receipt'])
        self.assertTrue(all(not j['source_current'] for j in result['jobs']))

    def test_boolean_page_map_is_not_accepted_as_integer_proof(self):
        self.queue()
        def invalid(data, sha, pages):
            result = self.copy(data, sha, pages)
            result['manifest']['page_map'][0]['output_page'] = True
            return result
        result = jobs.run_one(scanner=CleanScanner(), prepare_copy=invalid)
        self.assertEqual(result['state'], 'blocked')

    def test_unavailable_lazy_model_does_not_block_safe_technical_copy(self):
        self.queue()
        class Unavailable:
            @property
            def identity(self):
                raise ValueError('Synthetic missing model configuration')
        result = jobs.run_one(ai_adapter=Unavailable(), scanner=CleanScanner(), prepare_copy=self.copy)
        self.assertEqual(result['state'], 'needs_review')
        item = next(j for j in jobs.inspect_jobs(1, 1)['jobs'] if j['state'] == 'needs_review')
        self.assertEqual(item['ai_status'], 'unavailable')
        self.assertEqual(item['selection_proposal'], 'unknown')

    def test_model_receives_bounded_authenticated_excerpt_not_public_response(self):
        self.queue()
        captured = []
        class Adapter:
            identity = {'provider': 'synthetic_local', 'model': 'synthetic', 'version': '1'}
            def __call__(self, context):
                captured.append(deepcopy(context))
                return {'identity': self.identity, 'input_sha256': context['input_sha256'], 'decisions': []}
        result = jobs.run_one(ai_adapter=Adapter(), scanner=CleanScanner(), prepare_copy=self.copy)
        self.assertEqual(result['state'], 'needs_review')
        evidence = captured[0]['documents'][0]['evidence']
        self.assertEqual(evidence['page'], 1)
        self.assertIn('CMR', evidence['excerpt'])
        self.assertLessEqual(len(evidence['excerpt'].encode('utf-8')), 480)
        self.assertTrue(evidence['excerpt_only'])
        self.assertFalse(evidence['full_page_provided'])
        public = json.dumps(jobs.inspect_jobs(1, 1))
        self.assertNotIn('"excerpt":', public)
        self.assertNotIn(evidence['excerpt'], public)


if __name__ == '__main__':
    unittest.main()
