"""Cookie-role route boundary and existing-worker integration, no production DB."""
from contextlib import nullcontext
from unittest.mock import MagicMock, patch
import unittest
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints import document_register as routes
from app.core.deps import get_current_user
from app.models import User
from app.domain.document_register import attachment_jobs
from app.workers import document_processing as worker
from app.workers import document_attachment_jobs as background
import test_document_register_preview as fixtures


class AttachmentJobApiTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DocumentRegisterPreviewTests(); self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        app = FastAPI(); app.include_router(routes.router, prefix='/api/admin/order_drafts')
        def actor():
            with self.helper.fixture.sessions() as db:
                user = db.get(User, 1); _ = user.role; db.expunge(user); return user
        app.dependency_overrides[get_current_user] = actor
        self.client = TestClient(app, base_url='http://testserver')

    def test_get_no_store_post_origin_flag_and_exact_queue_replay(self):
        url = '/api/admin/order_drafts/1/document_register/attachment_jobs'
        result = self.client.get(url)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        payload = {'request_id': str(uuid4()), 'expected_source_fingerprint': result.json()['source_fingerprint']}
        self.assertEqual(self.client.post(url, json=payload).status_code, 403)
        headers = {'Origin': 'http://testserver', 'X-Document-Register-Action': 'attachment_jobs'}
        with patch.object(routes.settings, 'D2_DOCUMENT_JOBS_ENABLED', False):
            self.assertEqual(self.client.post(url, json=payload, headers=headers).status_code, 503)
        with patch.object(routes.settings, 'D2_DOCUMENT_JOBS_ENABLED', True):
            first = self.client.post(url, json=payload, headers=headers)
            self.assertEqual(first.status_code, 200, first.text)
            replay = self.client.post(url, json=payload, headers=headers)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(first.json()['operation_receipt'], replay.json()['operation_receipt'])
            self.assertEqual(len(first.json()['jobs']), len(replay.json()['jobs']))
            self.assertTrue(replay.json()['replayed'])
        bad = {**payload, 'path': '/other/original', 'CLEAN': True}
        self.assertEqual(self.client.post(url, json=bad, headers=headers).status_code, 422)

    def test_copy_cannot_expose_unknown_job_or_forged_path(self):
        url = '/api/admin/order_drafts/1/document_register/attachment_jobs'
        self.assertEqual(self.client.get(f'{url}/{uuid4()}/copy').status_code, 404)
        self.assertIn(self.client.get(f'{url}/forged/copy').status_code, (409, 422))


class AttachmentJobWorkerIntegrationTests(unittest.TestCase):
    def test_d2_gets_work_when_original_queue_empty_and_once_waits_for_d2(self):
        manager = MagicMock(); manager.__enter__.return_value = manager
        manager.step.return_value = True
        with patch.object(worker, 'AttachmentJobBatch', return_value=manager), \
             patch.object(worker, '_reconcile_completed'), patch.object(worker, 'configured_scanner', return_value='scanner'), \
             patch.object(worker, 'SessionLocal', side_effect=lambda: nullcontext('db')), \
             patch.object(worker, 'run_one', return_value=False):
            worker.main(once=True)
        manager.step.assert_called_once_with('scanner')
        manager.__exit__.assert_called_once()

    def test_scheduled_d2_uses_remaining_batch_and_stops_when_both_empty(self):
        engine = MagicMock(); engine.dialect.name = 'postgresql'
        lock = engine.connect.return_value.__enter__.return_value
        lock.execute.return_value.scalar_one.return_value = True
        manager = MagicMock(); manager.__enter__.return_value = manager
        manager.step.side_effect = [True, False]
        with patch.object(worker, 'engine', engine), patch.object(worker, 'AttachmentJobBatch', return_value=manager), \
             patch.object(worker, '_reconcile_completed'), patch.object(worker, 'configured_scanner'), \
             patch.object(worker, 'SessionLocal', side_effect=lambda: nullcontext('db')), \
             patch.object(worker, 'run_one', return_value=False):
            self.assertEqual(worker.run_scheduled(batch_size=2), 1)
        self.assertEqual(manager.step.call_count, 2)

    def test_shared_d2_lock_and_lazy_model_close_in_correct_order(self):
        order = []
        class Lock:
            def __enter__(self): order.append('lock'); return True
            def __exit__(self, *_): order.append('unlock')
        class Model:
            identity = {'provider': 'fixture', 'model': 'fixture', 'version': '1'}
            def __enter__(self): order.append('model'); return self
            def __exit__(self, *_): order.append('stop')
            def __call__(self, context): return context
        def run(**kwargs):
            self.assertEqual(kwargs['ai_adapter'].identity['provider'], 'fixture')
            return {'worked': True}
        with patch.object(background.settings, 'D2_DOCUMENT_JOBS_ENABLED', True), patch.object(background, '_lock', return_value=Lock()), \
             patch('app.domain.document_register.local_ai_runtime.configured_local_model', return_value=Model()), \
             patch.object(attachment_jobs, 'run_one', side_effect=run):
            with background.AttachmentJobBatch() as batch:
                self.assertTrue(batch.step(None)); self.assertTrue(batch.step(None))
        self.assertEqual(order, ['lock', 'model', 'stop', 'unlock'])

    def test_disabled_deadline_or_busy_d2_never_claims_or_starts_model(self):
        with patch.object(background.settings, 'D2_DOCUMENT_JOBS_ENABLED', False), patch.object(background, '_lock') as lock:
            with background.AttachmentJobBatch() as batch: self.assertFalse(batch.step(None))
            lock.assert_not_called()
        with patch.object(background.settings, 'D2_DOCUMENT_JOBS_ENABLED', True), patch.object(background, '_lock', return_value=nullcontext(False)), \
             patch.object(attachment_jobs, 'run_one') as run:
            with background.AttachmentJobBatch() as batch: self.assertFalse(batch.step(None))
            run.assert_not_called()
            with background.AttachmentJobBatch(deadline=0) as batch: self.assertFalse(batch.step(None))
            run.assert_not_called()
