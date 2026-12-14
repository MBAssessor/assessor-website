"""Controller permissions, model hand-off and durable bounded deferral."""
from contextlib import nullcontext
from datetime import timedelta
from unittest import TestCase
from unittest.mock import MagicMock, patch

from app.domain.document_register import automation_policy as policy
from app.domain.document_register import descriptions, attachment_jobs, reconciliation_jobs
from app.domain.document_register.local_ai_runtime import LocalRuntimeBusyError, LocalRuntimeRoleConfigError
from app.workers import document_processing as worker
from app.workers.document_attachment_jobs import AttachmentJobBatch
from app.core.config import settings
import test_goods_descriptions as fixtures


class PolicyTests(TestCase):
    def test_information_exchange_requires_human_and_preserves_fixed_allowlists(self):
        automatic = frozenset({
            'original_safety_ocr', 'document_proposal', 'attachment_proposal',
            'description_proposal', 'technical_copy_generation', 'discrepancy_draft',
            'em_status_read', 'ops_read',
        })
        existing_human = frozenset({
            'apply', 'organisation_confirmation', 'sign', 'customs_send', 'client_mail',
        })
        information_exchange = frozenset({
            'imdas_information_send', 'ncts_information_send',
            'client_information_request', 'client_documents_send',
        })
        self.assertEqual(policy.AUTOMATIC, automatic)
        self.assertEqual(policy.HUMAN_REQUIRED, existing_human | information_exchange)
        self.assertTrue(policy.AUTOMATIC.isdisjoint(policy.HUMAN_REQUIRED))
        for operation in existing_human | information_exchange:
            with self.subTest(operation=operation):
                self.assertEqual(policy.decision(operation), 'human_required')
                self.assertFalse(policy.automatic_allowed(operation))
        for operation in ('future_information_send', 'imdas_information_send_auto',
                          'ncts_documents_send', 'grant_capability'):
            with self.subTest(operation=operation):
                self.assertEqual(policy.decision(operation), 'forbidden')
                self.assertFalse(policy.automatic_allowed(operation))

    def test_exact_allowlist_and_human_operations_cannot_be_automatic(self):
        for operation in policy.AUTOMATIC:
            self.assertEqual(policy.decision(operation), 'automatic')
        for operation in policy.HUMAN_REQUIRED:
            self.assertEqual(policy.decision(operation), 'human_required')
            self.assertFalse(policy.automatic_allowed(operation))
        for operation in ('original_delete', 'original_mutation', 'approval_bypass', 'shell', 'root',
                          'network_config', 'database_update', 'schema_migration', 'runtime_config',
                          'cloud', 'description_proposal;customs_send', ' description_proposal',
                          {'operation': 'description_proposal'}, ['ops_read'], None):
            self.assertEqual(policy.decision(operation), 'forbidden')

    def test_every_direct_dispatch_denies_before_claim_or_lock(self):
        with patch.object(policy, 'automatic_allowed', return_value=False):
            with patch.object(descriptions, '_claim') as claim:
                self.assertFalse(descriptions.run_one(model=lambda _: None)['worked'])
                claim.assert_not_called()
            with patch.object(attachment_jobs, '_claim') as claim:
                self.assertFalse(attachment_jobs.run_one()['worked']); claim.assert_not_called()
            with patch.object(reconciliation_jobs, '_enabled_ids') as ids:
                self.assertFalse(reconciliation_jobs.run_one()['worked']); ids.assert_not_called()
            with patch('app.workers.document_attachment_jobs._lock') as lock:
                with AttachmentJobBatch() as batch:
                    self.assertFalse(batch.step(None))
                lock.assert_not_called()
            with patch.object(worker, 'run_one') as run, patch.object(worker, 'SessionLocal') as sessions, \
                 patch.object(worker, '_reconcile_completed'), patch.object(worker, 'configured_scanner'), \
                 patch.object(settings, 'D2_DOCUMENT_JOBS_ENABLED', False):
                worker.main(once=True)
                run.assert_not_called(); sessions.assert_not_called()


class SchedulerHandoffTests(TestCase):
    def setUp(self):
        self.engine = MagicMock(); self.engine.dialect.name = 'postgresql'
        self.lock = self.engine.connect.return_value.__enter__.return_value
        self.lock.execute.return_value.scalar_one.return_value = True
        self.enterContext(patch.object(worker, 'engine', self.engine))
        self.enterContext(patch.object(worker, '_reconcile_completed'))
        self.enterContext(patch.object(worker, '_reconciliation_step', return_value=False))
        self.enterContext(patch.object(worker, 'SessionLocal', side_effect=lambda: nullcontext(None)))
        self.enterContext(patch.object(worker, 'configured_scanner', return_value=None))
        self.enterContext(patch.object(settings, 'D2_DOCUMENT_JOBS_ENABLED', True))
        self.enterContext(patch.object(descriptions, '_worker_ready', return_value=True))

    def test_model_a_closes_before_b_with_same_outer_pg_lock_and_total_bound(self):
        active = []; order = []
        class Batch:
            def __init__(self, **kwargs): pass
            def __enter__(self): active.append(True); order.append('open_a'); return self
            def step(self, scanner): order.append('a'); return True
            def __exit__(self, *args): active.clear(); order.append('close_a')
        def description(**kwargs):
            self.assertFalse(active)
            self.assertEqual(self.lock.execute.call_count, 1)  # no unlock yet
            self.assertTrue(kwargs['scheduler_locked'])
            order.append('b'); return True
        with patch.object(worker, 'AttachmentJobBatch', Batch), \
             patch.object(worker, 'run_one', return_value=False), \
             patch.object(worker, '_description_step', side_effect=description):
            self.assertEqual(worker.run_scheduled(batch_size=2), 2)
        self.assertEqual(order, ['open_a', 'a', 'close_a', 'b'])
        self.assertEqual(self.lock.execute.call_count, 2)

    def test_busy_original_queue_still_reserves_description_slot(self):
        with patch.object(worker, 'run_one', return_value=True) as original, \
             patch.object(worker, '_description_step', return_value=True) as description, \
             patch.object(worker, 'AttachmentJobBatch'):
            self.assertEqual(worker.run_scheduled(batch_size=2), 2)
        original.assert_called_once(); description.assert_called_once()

    def test_single_slot_prefers_description_then_yields_if_queue_empty(self):
        with patch.object(worker, 'run_one', return_value=True) as original, \
             patch.object(worker, '_description_step', return_value=True) as description:
            self.assertEqual(worker.run_scheduled(batch_size=1), 1)
            original.assert_not_called(); description.assert_called_once()
        with patch.object(worker, 'run_one', return_value=True) as original, \
             patch.object(worker, '_description_step', return_value=False):
            self.assertEqual(worker.run_scheduled(batch_size=1), 1)
            original.assert_called_once()

    def test_model_cleanup_failure_prevents_b_and_still_releases_pg_lock(self):
        batch = MagicMock()
        batch.__enter__.return_value.step.return_value = True
        batch.__exit__.side_effect = RuntimeError('synthetic cleanup failure')
        with patch.object(worker, 'AttachmentJobBatch', return_value=batch), \
             patch.object(worker, 'run_one', return_value=False), \
             patch.object(worker, '_description_step') as description:
            with self.assertRaisesRegex(RuntimeError, 'cleanup failure'):
                worker.run_scheduled(batch_size=2)
            description.assert_not_called()
        self.assertIn('pg_advisory_unlock', str(self.lock.execute.call_args.args[0]))

    def test_continuous_closes_a_before_b_under_shared_scheduled_lock(self):
        active = []
        class Batch:
            def __init__(self, **kwargs): pass
            def __enter__(self): active.append(True); return self
            def step(self, scanner): return True
            def __exit__(self, *args): active.clear()
        def description(**kwargs):
            import signal
            self.assertFalse(active)
            self.assertEqual(self.lock.execute.call_count, 1)
            self.assertTrue(kwargs['scheduler_locked'])
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
            return True
        with patch.object(worker, 'AttachmentJobBatch', Batch), \
             patch.object(worker, 'run_one', return_value=False), \
             patch.object(worker, '_description_step', side_effect=description) as called:
            worker.main()
            called.assert_called_once()
        self.assertEqual(self.lock.execute.call_count, 2)

    def test_continuous_busy_global_lock_never_enters_a_or_b(self):
        self.lock.execute.return_value.scalar_one.return_value = False
        with patch.object(worker, 'AttachmentJobBatch') as batch, \
             patch.object(worker, 'run_one') as original, \
             patch.object(worker, '_description_step') as description:
            worker.main(once=True)
            batch.assert_not_called(); original.assert_not_called(); description.assert_not_called()
        self.assertEqual(self.lock.execute.call_count, 1)

    def test_shutdown_closes_claim_window_after_current_original(self):
        stopped = []
        def original(*args): stopped.append(True); return True
        with patch.object(worker, 'run_one', side_effect=original) as run, \
             patch.object(worker, 'AttachmentJobBatch') as batch, \
             patch.object(worker, '_description_step') as description:
            self.assertEqual(worker.run_scheduled(batch_size=5, stop_requested=lambda: bool(stopped)), 1)
            run.assert_called_once(); batch.return_value.__enter__.return_value.step.assert_not_called()
            description.assert_not_called()

    def test_expired_phase_deadline_stops_original_and_description_claims(self):
        with patch.object(worker, 'run_one') as original, \
             patch.object(worker, '_description_step') as description, \
             patch.object(worker.time, 'monotonic', side_effect=[0, 301, 301]):
            self.assertEqual(worker.run_scheduled(batch_size=5), 0)
            original.assert_not_called(); description.assert_not_called()


class DescriptionDeferralTests(TestCase):
    def setUp(self):
        self.fixture = fixtures.DescriptionTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.generate()

    def busy(self, context):
        raise LocalRuntimeBusyError('secret provider text must not be persisted')

    def test_missing_role_configuration_never_claims_or_consumes_attempt(self):
        before = self.fixture.snapshot()
        with patch.object(descriptions, '_worker_ready', return_value=False), \
             patch.object(descriptions, '_claim') as claim:
            result = descriptions.run_one()
            self.assertFalse(result['worked']); self.assertEqual(result['state'], 'deferred')
            claim.assert_not_called()
        self.assertEqual(before, self.fixture.snapshot())
        self.assertEqual(self.fixture.inspect()['targets'][0]['status'], 'pending')

    def test_busy_is_audited_deferred_then_reclaimed_without_new_request(self):
        before = self.fixture.inspect(); base = descriptions._now()
        self.assertEqual(descriptions.run_one(model=self.busy)['state'], 'deferred')
        row = self.fixture.inspect()['targets'][0]
        self.assertEqual(row['status'], 'deferred'); self.assertTrue(row['generation_pending'])
        self.assertEqual(row['deferral']['reason'], 'local_runtime_busy')
        self.assertEqual(row['deferral']['attempt'], 1)
        self.assertNotIn('secret provider', str(self.fixture.snapshot()))
        self.assertFalse(descriptions.run_one(model=self.fixture.model)['worked'])
        with patch.object(descriptions, '_now', return_value=base + timedelta(seconds=40)):
            self.assertEqual(descriptions.run_one(model=self.fixture.model)['state'], 'proposed')
        self.assertEqual(self.fixture.inspect()['targets'][0]['status'], 'needs_review')
        self.assertGreater(self.fixture.inspect()['revision'], before['revision'])

    def test_three_busy_attempts_stop_then_human_can_regenerate(self):
        base = descriptions._now()
        for attempt, seconds in enumerate((0, 40, 110), 1):
            with patch.object(descriptions, '_now', return_value=base + timedelta(seconds=seconds)):
                self.assertEqual(descriptions.run_one(model=self.busy)['state'], 'deferred')
                row = self.fixture.inspect()['targets'][0]
                self.assertEqual(row['deferral']['attempt'], attempt)
                self.assertEqual(row['deferral']['retry_exhausted'], attempt == 3)
        self.assertFalse(row['generation_pending'])
        with patch.object(descriptions, '_now', return_value=base + timedelta(hours=1)):
            self.assertFalse(descriptions.run_one(model=self.fixture.model)['worked'])
        self.fixture.generate()
        self.assertEqual(descriptions.run_one(model=self.fixture.model)['state'], 'proposed')

    def test_role_configuration_race_is_deferred_but_other_failure_is_failed(self):
        def unavailable(context): raise LocalRuntimeRoleConfigError('private path must not persist')
        self.assertEqual(descriptions.run_one(model=unavailable)['state'], 'deferred')
        self.assertEqual(self.fixture.inspect()['targets'][0]['deferral']['reason'], 'description_role_unavailable')
        self.assertNotIn('private path', str(self.fixture.snapshot()))

    def test_stale_source_after_busy_supersedes_deferral(self):
        def busy_changed(context):
            from copy import deepcopy
            from uuid import uuid4
            request = deepcopy(self.fixture.goods_request)
            request.update(request_id=str(uuid4()), expected_revision=1)
            request['lines'][0]['description'] = 'Changed product'
            from app.domain.document_register import goods
            goods.save_goods(1, 1, request)
            return self.busy(context)
        self.assertEqual(descriptions.run_one(model=busy_changed)['state'], 'stale')
        self.assertEqual(self.fixture.inspect()['targets'][0]['status'], 'stale')

    def test_pending_retry_capacity_cannot_be_consumed_by_human_confirmation(self):
        from app.domain.declarations import attachment_packager as packages
        with packages.SessionLocal() as db:
            draft, _, client = packages._context(db, 1, 1)
            ledger = descriptions._load(draft, client); job = ledger['events'][0]
            while len(ledger['events']) < descriptions.MAX_EVENTS - 2 * descriptions.MAX_ATTEMPTS:
                descriptions._event(ledger, 1, client, 1, 'confirmed', job['target_id'],
                    job['context_sha256'], {'description_lt': 'Patikrintas tekstas'})
            descriptions._save(db, draft, ledger, 1, client, 'confirmed')
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.fixture.confirm()
        base = descriptions._now()
        for seconds in (0, 40, 110):
            with patch.object(descriptions, '_now', return_value=base + timedelta(seconds=seconds)):
                self.assertEqual(descriptions.run_one(model=self.busy)['state'], 'deferred')
        self.assertEqual(self.fixture.inspect()['revision'], descriptions.MAX_EVENTS)

    def test_legacy_queue_near_history_limit_defers_once_then_stops_safely(self):
        from app.domain.declarations import attachment_packager as packages
        with packages.SessionLocal() as db:
            draft, _, client = packages._context(db, 1, 1)
            ledger = descriptions._load(draft, client); job = ledger['events'][0]
            # The previous implementation guaranteed only its original single
            # claim/result budget; simulate that valid immutable old history.
            while len(ledger['events']) < descriptions.MAX_EVENTS - 3:
                descriptions._event(ledger, 1, client, 1, 'confirmed', job['target_id'],
                    job['context_sha256'], {'description_lt': 'Anksčiau patikrintas tekstas'})
            descriptions._save(db, draft, ledger, 1, client, 'confirmed')
        self.assertEqual(descriptions.run_one(model=self.busy)['state'], 'deferred')
        row = self.fixture.inspect()['targets'][0]
        self.assertEqual(row['deferral']['attempt'], 1)
        self.assertTrue(row['deferral']['retry_exhausted'])
        self.assertFalse(row['generation_pending'])
        self.assertEqual(self.fixture.inspect()['revision'], descriptions.MAX_EVENTS - 1)
        with patch.object(descriptions, '_now', return_value=descriptions._now() + timedelta(days=1)):
            self.assertFalse(descriptions.run_one(model=self.fixture.model)['worked'])

    def test_pg_session_lock_blocks_continuous_before_any_model_claim(self):
        from sqlalchemy import text
        engine = self.fixture.helper.helper.fixture.engine
        if engine.dialect.name != 'postgresql':
            self.skipTest('Requires isolated PostgreSQL fixture')
        with engine.connect() as held:
            held.execute(text('SELECT pg_advisory_lock(:key)'), {'key': worker.SCHEDULER_LOCK}); held.commit()
            try:
                with patch.object(worker, 'engine', engine), patch.object(worker, 'run_one') as original, \
                     patch.object(worker, 'configured_scanner') as scanner, \
                     patch.object(worker, 'AttachmentJobBatch') as batch:
                    worker.main(once=True)
                    original.assert_not_called(); scanner.assert_not_called(); batch.assert_not_called()
            finally:
                held.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': worker.SCHEDULER_LOCK}); held.commit()
