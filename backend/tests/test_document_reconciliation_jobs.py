"""Opt-in follow-up, immutable inputs, bounded retry and durable geometry tests."""
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import threading
import time
from uuid import uuid4
import unittest
from unittest.mock import patch

from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError

import test_document_shipment as fixtures
from app.domain.document_register import reconciliation_jobs as jobs, reconciliation, reconciliation_layout
from app.domain.document_register import reconciliation_artifacts as artifacts
from app.domain.document_register import preview
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft, User
from app.models.audit_log import AuditLog


class ReconciliationJobsTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.ShipmentTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fx
        self.enterContext(patch.object(jobs.settings, 'D2_DOCUMENT_JOBS_ENABLED', True))
        reconciliation_layout._CACHE.clear()
        with self.fx.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1)
            self.doc = next(doc for doc in docs if doc.id == self.base.invoice['document_id'])
            self.review, _ = preview._source(db, draft, self.doc, client)
        self.originals = {str(path): sha256(path.read_bytes()).hexdigest() for path in self.fx.root.rglob('original')}

    def payload(self, **updates):
        result = reconciliation.inspect_reconciliation(1, 1)
        state = jobs.inspect_jobs(1, 1)
        request = {'request_id': str(uuid4()), 'expected_revision': state['revision'],
            'expected_registry_revision': result['registry_revision'], 'expected_goods_revision': result['goods_revision'],
            'expected_source_fingerprint': result['source_fingerprint'],
            'expected_proposal_fingerprint': result['reconciliation']['proposal_fingerprint'], 'enabled': True}
        request.update(updates)
        return request

    def enable(self):
        return jobs.refresh_jobs(1, 1, self.payload())

    def ledger(self):
        with self.fx.sessions() as db:
            draft = db.get(OrderDraft, 1)
            return jobs._load(draft, 1)

    def snapshot(self):
        return self.base.snapshot()

    def unchanged_inputs(self, before):
        after = self.snapshot()
        data = deepcopy(after[0]); data.pop(jobs.KEY, None)
        old = deepcopy(before[0]); old.pop(jobs.KEY, None)
        self.assertEqual(old, data)
        self.assertEqual(before[1:3], after[1:3])
        for path, digest in self.originals.items():
            self.assertEqual(sha256(Path(path).read_bytes()).hexdigest(), digest)

    def layout(self):
        words, sizes = [], []
        for page in self.review['pages']:
            for index, match in enumerate(re.finditer(r'\S+', self.review['text'][page['start']:page['end']])):
                words.append({'text': match.group(), 'start': page['start'] + match.start(),
                    'end': page['start'] + match.end(), 'page': page['page'], 'left': 10,
                    'top': 10 + index * 20, 'width': max(10, len(match.group()) * 10), 'height': 15, 'confidence': 90})
            sizes.append({'page': page['page'], 'width': 4000, 'height': 4000, 'rotation_degrees': 0})
        return {'version': 1, 'source_sha256': self.doc.sha256, 'text_sha256': sha256(self.review['text'].encode()).hexdigest(),
            'coordinate_space': 'ocr_oriented_pixels', 'words': words, 'page_sizes': sizes}

    def result(self):
        return {'text': '', 'review': deepcopy(self.review), 'layout_v1': self.layout(), 'warnings': []}

    def test_default_is_disabled_and_get_does_not_write_or_schedule(self):
        before = self.snapshot(); state = jobs.inspect_jobs(1, 1)
        self.assertFalse(state['enabled']); self.assertEqual(state['revision'], 0)
        self.assertEqual(state['tasks'], []); self.assertEqual(state['jobs'], [])
        self.assertRegex(state['proposal_fingerprint'], r'^[0-9a-f]{64}$')
        self.assertEqual(before, self.snapshot())
        with patch.object(jobs, '_extract', side_effect=AssertionError('not opted in')):
            self.assertFalse(jobs.run_one()['worked'])

    def test_enable_preserves_originals_ledgers_and_exposes_no_runtime_tokens_or_paths(self):
        before = self.snapshot(); state = self.enable()
        self.assertTrue(state['enabled'] and state['changed'] and state['request_consumed'])
        self.assertTrue(state['tasks']); self.assertEqual(len(state['jobs']), 1)
        self.assertEqual(state['jobs'][0]['attempt_count'], 0)
        self.assertFalse(state['can_send'] or state['ready_for_submission'])
        raw = json.dumps(state)
        self.assertNotIn('claim_token', raw); self.assertNotIn(str(self.fx.root), raw)
        self.assertNotIn('layout.json', raw)
        self.unchanged_inputs(before)
        self.assertEqual(before[3] + 1, self.snapshot()[3])

    def test_exact_uuid_replay_and_changed_intent_are_reconciled_without_more_audits(self):
        body = self.payload(); first = jobs.refresh_jobs(1, 1, body); before = self.snapshot()
        second = jobs.refresh_jobs(1, 1, body)
        self.assertTrue(second['replayed']); self.assertEqual(first['operation_receipt'], second['operation_receipt'])
        self.assertEqual(before, self.snapshot())
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'request_reused'):
            jobs.refresh_jobs(1, 1, {**body, 'enabled': False})
        self.assertEqual(before, self.snapshot())

    def test_new_uuid_semantic_noop_returns_canonical_unconsumed_receipt(self):
        first = self.enable(); before = self.snapshot()
        second = jobs.refresh_jobs(1, 1, self.payload())
        self.assertFalse(second['changed'] or second['request_consumed'])
        self.assertTrue(second['replayed']); self.assertEqual(first['operation_receipt'], second['operation_receipt'])
        self.assertEqual(before, self.snapshot())

    def test_stale_expected_binding_and_foreign_actor_fail_before_writes(self):
        body = self.payload(); before = self.snapshot()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            jobs.refresh_jobs(1, 2, body)
        for field in ('expected_source_fingerprint', 'expected_proposal_fingerprint'):
            with self.subTest(field=field), self.assertRaises(packages.DeclarationAttachmentConflictError):
                jobs.refresh_jobs(1, 1, {**body, field: '0' * 64})
        self.assertEqual(before, self.snapshot())

    def test_queue_audit_failure_rolls_back_entire_opt_in_and_tasks(self):
        before = self.snapshot(); body = self.payload()
        with patch.object(packages, 'log_event_system', side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):
                jobs.refresh_jobs(1, 1, body)
        self.assertEqual(before, self.snapshot())

    def test_success_persists_only_separate_geometry_and_survives_process_cache_clear(self):
        before = self.snapshot(); self.enable()
        with patch.object(jobs, '_extract', return_value=self.result()) as extract:
            result = jobs.run_one()
        self.assertEqual(result['state'], 'needs_review'); self.assertEqual(extract.call_count, 1)
        state = jobs.inspect_jobs(1, 1)
        self.assertTrue(state['jobs'][0]['layout_available']); self.assertEqual(state['jobs'][0]['attempt_count'], 1)
        reconciliation_layout._CACHE.clear()
        with self.fx.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1)
            loaded = jobs.load_current_layouts(db, draft, docs, client)
        self.assertEqual(loaded[self.doc.id], self.layout())
        self.unchanged_inputs(before)
        event = jobs._latest(self.ledger(), state['jobs'][0]['job_id'])
        path = artifacts._path(self.ledger()['jobs'][0])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(event['details']['artifact']['sha256'], sha256(path.read_bytes()).hexdigest())

    def test_changed_ocr_text_does_not_replace_review_or_publish_layout(self):
        before = self.snapshot(); self.enable(); result = self.result(); result['review']['text'] += ' changed'
        with patch.object(jobs, '_extract', return_value=result):
            self.assertEqual(jobs.run_one()['state'], 'needs_review')
        state = jobs.inspect_jobs(1, 1)
        self.assertEqual(state['jobs'][0]['reason'], 'ocr_text_changed_requires_separate_review')
        self.assertFalse(state['jobs'][0]['layout_available'])
        self.unchanged_inputs(before)

    def test_only_real_timeout_retries_once_after_backoff_and_never_third_call(self):
        self.enable()
        timeout = {'method': 'unavailable', 'failure_code': 'document_worker_timeout', 'warnings': []}
        with patch.object(jobs, '_extract', return_value=timeout) as extract:
            self.assertEqual(jobs.run_one()['state'], 'queued')
            self.assertFalse(jobs.run_one()['worked'])
            future = jobs._now() + timedelta(seconds=31)
            with patch.object(jobs, '_now', return_value=future):
                self.assertEqual(jobs.run_one()['state'], 'needs_review')
            self.assertFalse(jobs.run_one()['worked'])
            jobs.refresh_jobs(1, 1, self.payload())
            self.assertFalse(jobs.run_one()['worked'])
            self.assertEqual(extract.call_count, 2)
        state = jobs.inspect_jobs(1, 1)
        self.assertEqual(state['jobs'][0]['attempt_count'], 2)
        self.assertEqual(state['jobs'][0]['reason'], 'bounded_ocr_attempts_exhausted')

    def test_generic_failure_or_missing_models_is_not_treated_as_transient(self):
        self.enable()
        with patch.object(jobs, '_extract', return_value={'method': 'unavailable',
                'warnings': ['document_worker_failed: generic unavailable', 'ocr_models_missing']}) as extract:
            jobs.run_one(); self.assertFalse(jobs.run_one()['worked'])
            self.assertEqual(extract.call_count, 1)

    def test_expired_claim_is_blocked_and_not_retried(self):
        self.enable(); claim = jobs._claim(1)
        future = jobs._now() + timedelta(seconds=241)
        with patch.object(jobs, '_now', return_value=future), patch.object(jobs, '_extract', side_effect=AssertionError('expired')):
            self.assertTrue(jobs.run_one()['worked'])
            self.assertFalse(jobs.run_one()['worked'])
        state = jobs.inspect_jobs(1, 1)
        self.assertEqual(state['jobs'][0]['state'], 'blocked'); self.assertEqual(state['jobs'][0]['attempt_count'], 1)

    def test_disable_prevents_claim_and_reenable_does_not_reset_budget(self):
        self.enable(); jobs.refresh_jobs(1, 1, self.payload(enabled=False))
        before = self.snapshot()
        with patch.object(jobs, '_extract', side_effect=AssertionError('disabled')):
            self.assertFalse(jobs.run_one()['worked'])
        self.assertEqual(before, self.snapshot())
        state = jobs.refresh_jobs(1, 1, self.payload(enabled=True))
        self.assertEqual(len(state['jobs']), 1)
        with patch.object(jobs, '_extract', return_value={'method': 'unavailable', 'warnings': ['ocr_models_missing']}):
            jobs.run_one()
        jobs.refresh_jobs(1, 1, self.payload(enabled=False)); jobs.refresh_jobs(1, 1, self.payload(enabled=True))
        self.assertEqual(jobs.inspect_jobs(1, 1)['jobs'][0]['attempt_count'], 1)
        self.assertFalse(jobs.run_one()['worked'])

    def test_disable_during_ocr_discards_result_without_touching_originals(self):
        before = self.snapshot(); self.enable()
        def extract(data):
            jobs.refresh_jobs(1, 1, self.payload(enabled=False))
            return self.result()
        with patch.object(jobs, '_extract', side_effect=extract):
            result = jobs.run_one()
        self.assertEqual(result['state'], 'stale')
        self.assertFalse(jobs.inspect_jobs(1, 1)['jobs'][0]['layout_available'])
        self.unchanged_inputs(before)

    def test_revoked_actor_before_claim_cannot_process_original(self):
        self.enable()
        with self.fx.sessions() as db:
            db.get(User, 1).is_active = False; db.commit()
        with patch.object(jobs, '_extract', side_effect=AssertionError('revoked')):
            self.assertTrue(jobs.run_one()['worked'])
        self.assertEqual(jobs._latest(self.ledger(), self.ledger()['jobs'][0]['job_id'])['state'], 'stale')

    def test_changed_source_during_ocr_prevents_publication(self):
        self.enable()
        def extract(data):
            self.base.base.helper.helper.seed_review(self.doc.id, ['CMR changed', 'Invoice changed'])
            return self.result()
        with patch.object(jobs, '_extract', side_effect=extract):
            self.assertEqual(jobs.run_one()['state'], 'stale')
        self.assertFalse(jobs.inspect_jobs(1, 1)['jobs'][0]['layout_available'])

    def test_automatic_worker_refreshes_tasks_after_goods_change_without_overwriting_them(self):
        self.enable()
        with patch.object(jobs, '_extract', return_value={'method': 'unavailable', 'warnings': []}):
            jobs.run_one()
        before = self.ledger()
        from app.domain.document_register import goods
        goods.save_goods(1, 1, self.base.base.payload(expected_revision=1))
        old_goods = self.snapshot()[0][goods.KEY]
        self.assertEqual(jobs.run_one()['state'], 'refreshed')
        state = jobs.inspect_jobs(1, 1)
        self.assertEqual(state['goods_revision'], 2)
        self.assertGreater(len(self.ledger()['snapshots']), len(before['snapshots']))
        self.assertEqual(old_goods, self.snapshot()[0][goods.KEY])

    def test_corrupt_history_and_artifact_are_not_accepted(self):
        self.enable()
        with patch.object(jobs, '_extract', return_value=self.result()):jobs.run_one()
        ledger = self.ledger(); job = ledger['jobs'][0]
        artifacts._path(job).write_bytes(b'{"changed":true}')
        self.assertFalse(jobs.inspect_jobs(1, 1)['jobs'][0]['layout_available'])
        with self.fx.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1)
            self.assertEqual(jobs.load_current_layouts(db, draft, docs, client), {})
            data = deepcopy(draft.extracted_data); data[jobs.KEY]['events'][0]['details']['tampered'] = True
            draft.extracted_data = data; db.commit()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'history_invalid'):
            jobs.inspect_jobs(1, 1)

    def test_terminal_audit_failure_leaves_only_inert_unpublished_artifact(self):
        self.enable(); claim = jobs._claim(1)
        with patch.object(jobs, '_extract', return_value=self.result()), patch.object(packages, 'log_event_system', side_effect=RuntimeError('audit')):
            with self.assertRaises(RuntimeError):jobs._work(claim, time.monotonic() + 180)
        state = jobs.inspect_jobs(1, 1)
        self.assertEqual(state['jobs'][0]['state'], 'running'); self.assertFalse(state['jobs'][0]['layout_available'])
        with self.fx.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1)
            self.assertEqual(jobs.load_current_layouts(db, draft, docs, client), {})

    def test_valid_existing_layout_avoids_unnecessary_ocr_jobs(self):
        reconciliation_layout._CACHE[(self.doc.sha256, sha256(self.review['text'].encode()).hexdigest())] = self.layout()
        state = self.enable()
        self.assertEqual(state['jobs'], [])

    def test_expired_claim_window_and_global_pause_do_not_claim(self):
        self.enable(); before = self.snapshot()
        with patch.object(jobs, '_claim', side_effect=AssertionError('closed claim window')):
            self.assertFalse(jobs.run_one(deadline=time.monotonic() - 1)['worked'])
        with patch.object(jobs.settings, 'D2_DOCUMENT_JOBS_ENABLED', False):
            self.assertFalse(jobs.run_one()['worked'])
            self.assertFalse(jobs.inspect_jobs(1, 1)['worker_enabled'])
        self.assertEqual(before, self.snapshot())

    def test_established_sixty_second_scheduler_window_can_claim_and_finish(self):
        self.enable()
        with patch.object(jobs, '_extract', return_value=self.result()) as extract:
            result = jobs.run_one(deadline=time.monotonic() + 60)
        self.assertTrue(result['worked']); self.assertEqual(result['state'], 'needs_review')
        self.assertEqual(extract.call_count, 1)
        self.assertTrue(jobs.inspect_jobs(1, 1)['jobs'][0]['layout_available'])

    def test_claim_window_expiring_during_source_checks_creates_no_running_event(self):
        self.enable(); before = self.snapshot()
        original = jobs._live
        with patch.object(jobs, '_live', wraps=original) as live, \
                patch.object(jobs, '_claim_window_open', return_value=False) as window:
            self.assertIsNone(jobs._claim(1, deadline=time.monotonic() + 60))
        live.assert_called_once(); window.assert_called_once()
        self.assertEqual(before, self.snapshot())
        self.assertEqual(jobs.inspect_jobs(1, 1)['jobs'][0]['attempt_count'], 0)

    def test_work_claimed_in_window_can_publish_after_window_under_valid_lease(self):
        before = self.snapshot(); self.enable()
        claim = jobs._claim(1, deadline=time.monotonic() + 60)
        self.assertIsNotNone(claim)
        # The job was already durably claimed while its window was open. A
        # scheduler window closing afterward must not invalidate a valid OCR
        # result that still satisfies the original lease/source/token gates.
        with patch.object(jobs, '_extract', return_value=self.result()):
            result = jobs._work(claim, deadline=time.monotonic() - 1)
        self.assertEqual(result['state'], 'needs_review')
        self.assertTrue(jobs.inspect_jobs(1, 1)['jobs'][0]['layout_available'])
        self.unchanged_inputs(before)

    def test_lease_expiring_during_ocr_still_blocks_publication_after_window(self):
        self.enable(); claim = jobs._claim(1, deadline=time.monotonic() + 60)
        clock = [jobs._now()]
        def extract(data):
            clock[0] += timedelta(seconds=241)
            return self.result()
        with patch.object(jobs, '_now', side_effect=lambda: clock[0]), patch.object(jobs, '_extract', side_effect=extract):
            result = jobs._work(claim, deadline=time.monotonic() - 1)
        self.assertEqual(result['state'], 'blocked')
        state = jobs.inspect_jobs(1, 1)
        self.assertFalse(state['jobs'][0]['layout_available'])
        self.assertEqual(state['jobs'][0]['reason'], 'lease_expired_manual_reconciliation_required')

    def test_explicit_cap_fails_closed_without_partial_opt_in(self):
        before = self.snapshot()
        with patch.object(jobs, 'MAX_ENABLED_DRAFTS', 0):
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'enabled_limit'):
                self.enable()
        self.assertEqual(before, self.snapshot())

    def test_unknown_dto_fields_and_non_boolean_switch_are_rejected(self):
        body = self.payload()
        for extra in ({'path': '/private'}, {'actor_id': 2}, {'config_path': '/private'}, {'enabled': 1}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                jobs.RefreshIn.model_validate({**body, **extra})

    def test_private_artifact_cannot_overwrite_previous_file_or_follow_symlinks(self):
        self.enable(); job = self.ledger()['jobs'][0]
        proof = artifacts.write(job, self.layout()); path = artifacts._path(job)
        before = path.read_bytes()
        with self.assertRaises(FileExistsError):artifacts.write(job, self.layout())
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(artifacts.read(job, proof), self.layout())
        alias = path.with_name('alias.json'); os.link(path, alias)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):artifacts.read(job, proof)
        alias.unlink(); path.unlink(); target = path.with_name('other.json'); target.write_bytes(before)
        target.chmod(0o600); path.symlink_to(target)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):artifacts.read(job, proof)

    def test_enabling_flag_is_bound_to_control_history(self):
        self.enable()
        with self.fx.sessions() as db:
            draft = db.get(OrderDraft, 1); value = deepcopy(draft.extracted_data)
            value[jobs.KEY]['enabled'] = False; draft.extracted_data = value; db.commit()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'history_invalid'):
            jobs.inspect_jobs(1, 1)

    def test_revoked_actor_after_compute_cannot_publish_artifact(self):
        self.enable()
        def extract(data):
            with self.fx.sessions() as db:
                db.get(User, 1).is_active = False; db.commit()
            return self.result()
        with patch.object(jobs, '_extract', side_effect=extract):
            self.assertEqual(jobs.run_one()['state'], 'stale')
        ledger = self.ledger()
        self.assertNotIn('artifact', jobs._latest(ledger, ledger['jobs'][0]['job_id'])['details'])

    def test_unexpected_worker_exception_is_sanitized_and_not_retried(self):
        self.enable()
        with patch.object(jobs, '_extract', side_effect=RuntimeError('private filename or configuration')):
            self.assertEqual(jobs.run_one()['state'], 'needs_review')
        state = jobs.inspect_jobs(1, 1)
        self.assertNotIn('private filename', json.dumps(state))
        self.assertEqual(state['jobs'][0]['attempt_count'], 1)

    def test_concurrent_same_uuid_creates_one_operation_in_private_pg13(self):
        if self.fx.engine.dialect.name != 'postgresql':
            self.skipTest('row-lock concurrency requires private PG13')
        body = self.payload(); barrier = threading.Barrier(2); results, errors = [], []
        def execute():
            try:
                barrier.wait(timeout=5); results.append(jobs.refresh_jobs(1, 1, body))
            except BaseException as error:errors.append(error)
        threads = [threading.Thread(target=execute) for _ in range(2)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(timeout=20)
        self.assertTrue(all(not thread.is_alive() for thread in threads)); self.assertFalse(errors, errors)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]['operation_receipt'], results[1]['operation_receipt'])
        self.assertEqual(len(self.ledger()['requests']), 1)

    def test_stop_uses_reserved_capacity_at_all_normal_history_limits_and_replays(self):
        self.enable(); body = self.payload(enabled=False); before = self.snapshot()
        normal_revision = self.ledger()['revision']
        with patch.object(jobs, 'MAX_NORMAL_EVENTS', normal_revision), patch.object(jobs, 'MAX_SNAPSHOTS', 1), \
                patch.object(jobs, 'MAX_REQUESTS', 1), patch.object(jobs, '_context', side_effect=AssertionError('STOP must not read originals')):
            stopped = jobs.refresh_jobs(1, 1, body)
            self.assertFalse(stopped['enabled']); self.assertTrue(stopped['changed'])
            self.assertFalse(stopped['source_current'] or stopped['tasks_current'])
            self.assertTrue(stopped['history_limit_reached'])
            after = self.snapshot()
            replay = jobs.refresh_jobs(1, 1, body)
            self.assertFalse(replay['source_current'] or replay['tasks_current'])
            self.assertEqual(stopped['operation_receipt'], replay['operation_receipt'])
            self.assertEqual(after, self.snapshot())
            self.assertEqual(len(self.ledger()['snapshots']), 1)
            self.assertEqual(len(self.ledger()['requests']), 2)
        self.unchanged_inputs(before)

    def test_stop_audit_failure_preserves_prior_enabled_state_and_history(self):
        self.enable(); body = self.payload(enabled=False); before = self.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=RuntimeError('stop audit failure')):
            with self.assertRaises(RuntimeError):jobs.refresh_jobs(1, 1, body)
        self.assertEqual(before, self.snapshot()); self.assertTrue(self.ledger()['enabled'])

    def test_running_terminal_and_stop_fit_reserved_history_slots(self):
        self.enable(); claim = jobs._claim(1); body = self.payload(enabled=False)
        current = self.ledger()['revision']
        with patch.object(jobs, 'MAX_NORMAL_EVENTS', current), patch.object(jobs, 'MAX_EVENTS', current + 2):
            jobs.refresh_jobs(1, 1, body)
            result = jobs._work(claim, time.monotonic() + 180)
            self.assertEqual(result['state'], 'stale')
            ledger = self.ledger()
            self.assertEqual(ledger['revision'], current + 2)
            self.assertFalse(ledger['enabled'])
            self.assertNotEqual(jobs._latest(ledger, claim['job']['job_id'])['state'], 'running')

    def test_full_normal_history_never_claims_work_without_terminal_and_stop_room(self):
        self.enable(); current = self.ledger()['revision']
        with patch.object(jobs, 'MAX_NORMAL_EVENTS', current), patch.object(jobs, '_extract', side_effect=AssertionError('cannot claim')):
            self.assertTrue(jobs.run_one()['worked'])
            state = jobs.inspect_jobs(1, 1)
            self.assertEqual(state['jobs'][0]['attempt_count'], 0)
            self.assertEqual(state['jobs'][0]['state'], 'blocked')
            self.assertEqual(state['jobs'][0]['reason'], 'history_capacity_requires_operator')
            self.assertTrue(state['history_limit_reached'])
            stopped = jobs.refresh_jobs(1, 1, self.payload(enabled=False))
            self.assertFalse(stopped['enabled'])

    def test_bad_draft_domain_history_does_not_starve_an_independent_claim(self):
        claim = {'job': {'job_id': str(uuid4())}, 'token': str(uuid4()), 'attempt': 1}
        with patch.object(jobs, '_enabled_ids', return_value=[101, 102]), \
                patch.object(jobs, '_claim', side_effect=[packages.DeclarationAttachmentConflictError('document_reconciliation_history_invalid'), claim]) as acquire, \
                patch.object(jobs, '_work', return_value={'worked': True, 'state': 'needs_review'}) as work:
            self.assertTrue(jobs.run_one()['worked'])
        self.assertEqual([call.args for call in acquire.call_args_list], [(101,), (102,)])
        self.assertEqual(work.call_args.args[0], claim)

    def test_actual_corrupt_draft_does_not_starve_an_independent_valid_draft(self):
        self.enable()
        with self.fx.sessions() as db:
            db.add(OrderDraft(id=2, status='draft', extracted_data={'client_id': 1, jobs.KEY: {'enabled': True}})); db.commit()
        with patch.object(jobs, '_enabled_ids', return_value=[2, 1]), patch.object(jobs, '_extract', return_value=self.result()):
            self.assertEqual(jobs.run_one()['state'], 'needs_review')
        self.assertTrue(jobs.inspect_jobs(1, 1)['jobs'][0]['layout_available'])

    def test_malformed_json_enabled_value_does_not_fail_the_entire_pg_selection(self):
        self.enable()
        with self.fx.sessions() as db:
            db.add(OrderDraft(id=2, status='draft', extracted_data={'client_id': 1,
                jobs.KEY: {'enabled': 'not_a_boolean'}})); db.commit()
        with patch.object(jobs, '_extract', return_value=self.result()):
            self.assertEqual(jobs.run_one()['state'], 'needs_review')
        self.assertTrue(jobs.inspect_jobs(1, 1)['jobs'][0]['layout_available'])

    def test_db_transport_and_audit_errors_are_not_hidden_as_domain_skips(self):
        with patch.object(jobs, '_enabled_ids', return_value=[101, 102]), \
                patch.object(jobs, '_claim', side_effect=SQLAlchemyError('database outcome unknown')):
            with self.assertRaises(SQLAlchemyError):jobs.run_one()

    def test_tasks_current_binds_the_actual_proposal_not_only_three_original_context_values(self):
        first = self.enable(); self.assertTrue(first['tasks_current'])
        response = reconciliation.inspect_reconciliation(1, 1)
        response['reconciliation']['proposal_fingerprint'] = 'f' * 64
        with patch.object(reconciliation, 'inspect_reconciliation', return_value=response):
            state = jobs.inspect_jobs(1, 1)
            self.assertTrue(state['source_current']); self.assertFalse(state['tasks_current'])
            self.assertEqual(state['proposal_fingerprint'], 'f' * 64)
            self.assertNotEqual(state['snapshot_proposal_fingerprint'], state['proposal_fingerprint'])
            refreshed = jobs.refresh_jobs(1, 1, self.payload())
            self.assertTrue(refreshed['tasks_current'])
            self.assertTrue(jobs.inspect_jobs(1, 1)['tasks_current'])
        # Removal/loss of that extra proposal input leaves original source and
        # human revisions unchanged but revokes the task snapshot's currency.
        state = jobs.inspect_jobs(1, 1)
        self.assertTrue(state['source_current']); self.assertFalse(state['tasks_current'])

    def large_response(self, variant):
        response = reconciliation.inspect_reconciliation(1, 1)
        count = 225
        while True:
            references = [f'ref-{number:05d}-' + 'x' * 118 for number in range(count)]
            tasks = []
            for number in range(50):
                body = {'scope_id': 'draft:1', 'source_fingerprint': response['source_fingerprint'],
                    'subject_id': f'synthetic-{variant}-{number}', 'code': 'goods_fields_need_review',
                    'fields': ['description', 'hs_code', 'origin', 'quantity', 'unit', 'line_amount',
                               'currency', 'net_weight', 'gross_weight', 'package_count', 'package_type'],
                    'candidate_ids': references}
                tasks.append({'task_id': jobs._hash(body), **body, 'status': 'needs_review', 'can_send': False})
            response['reconciliation']['tasks'] = tasks
            response['reconciliation']['proposal_fingerprint'] = jobs._hash(tasks)
            if jobs._encoded_size(jobs._snapshot(response, 1)) < jobs.MAX_NORMAL_BYTES - 16_000:
                return response
            count -= 1

    def test_realistic_large_ledger_reserves_bytes_for_audited_stop_and_running_terminal(self):
        response = self.large_response('first')
        with patch.object(reconciliation, 'inspect_reconciliation', return_value=response):
            jobs.refresh_jobs(1, 1, self.payload())
        ledger = self.ledger()
        self.assertGreater(jobs._encoded_size(ledger), 1_400_000)
        self.assertLess(jobs._encoded_size(ledger), jobs.MAX_NORMAL_BYTES)
        claim = jobs._claim(1)
        before = self.snapshot()
        next_response = self.large_response('second')
        with patch.object(reconciliation, 'inspect_reconciliation', return_value=next_response):
            body = self.payload()
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'byte_budget'):
                jobs.refresh_jobs(1, 1, body)
        self.assertEqual(before, self.snapshot())
        # The byte boundary is exercised using an actual ~1.48MB ledger, not a
        # tiny fake event count. Reserve writes may exceed the normal threshold
        # while remaining inside the unchanged 2MB hard validator.
        soft_boundary = jobs._encoded_size(self.ledger())
        stop_body = self.payload(enabled=False)
        with patch.object(jobs, 'MAX_NORMAL_BYTES', soft_boundary):
            stopped = jobs.refresh_jobs(1, 1, stop_body)
            self.assertFalse(stopped['enabled'] or stopped['source_current'] or stopped['tasks_current'])
            self.assertIn('ledger_bytes', stopped['history_limit_reasons'])
            self.assertGreater(jobs._encoded_size(self.ledger()), soft_boundary)
            result = jobs._work(claim, time.monotonic() + 180)
            self.assertEqual(result['state'], 'stale')
            self.assertLess(jobs._encoded_size(self.ledger()), 2_000_000)
            final = self.snapshot()
            replay = jobs.refresh_jobs(1, 1, stop_body)
            self.assertEqual(stopped['operation_receipt'], replay['operation_receipt'])
            self.assertEqual(final, self.snapshot())

    def test_byte_capacity_prevents_claim_and_still_allows_stop(self):
        self.enable(); boundary = jobs._encoded_size(self.ledger())
        with patch.object(jobs, 'MAX_NORMAL_BYTES', boundary), patch.object(jobs, '_extract', side_effect=AssertionError('no room for claim')):
            self.assertTrue(jobs.run_one()['worked'])
            state = jobs.inspect_jobs(1, 1)
            self.assertEqual(state['jobs'][0]['attempt_count'], 0)
            self.assertEqual(state['jobs'][0]['reason'], 'history_byte_capacity_requires_operator')
            self.assertIn('ledger_bytes', state['history_limit_reasons'])
            self.assertFalse(jobs.refresh_jobs(1, 1, self.payload(enabled=False))['enabled'])


if __name__ == '__main__':
    unittest.main()
