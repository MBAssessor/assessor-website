"""Native OS contention/crash-safe descriptor ownership; no real models."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from dataclasses import replace

from app.domain.document_register import local_ai_runtime as runtime
from app.domain.document_register.model_queue import shared_model_slot


class ModelProfile8BTests(unittest.TestCase):
    def test_8b_address_space_is_distinct_from_physical_host_guard(self):
        with patch.object(runtime, '_host_memory_bytes', return_value=16*1024**3):
            self.assertEqual(runtime._profile_budget('goods_description','description_8b'),(6*1024**3,14*1024**3))
            with self.assertRaisesRegex(runtime.LocalRuntimeError,'host_memory_insufficient'):
                runtime._profile_budget('goods_description','description_14b')
        with patch.object(runtime,'_host_memory_bytes',return_value=8*1024**3):
            with self.assertRaisesRegex(runtime.LocalRuntimeError,'host_memory_insufficient'):
                runtime._profile_budget('goods_description','description_8b')
        with self.assertRaisesRegex(runtime.LocalRuntimeError,'role_mismatch'):
            runtime._profile_budget('document_assessment','description_8b')

    def test_8b_status_reports_correct_finite_budget(self):
        config=runtime.RuntimeConfig(enabled=True,model_profile='description_8b',model_alias='8b',model_sha256='a'*64)
        with patch.object(runtime,'runtime_from_environment',return_value=config), \
             patch.object(runtime,'_host_memory_bytes',return_value=16*1024**3):
            result=runtime.model_role_status('goods_description')
        self.assertTrue(result['ready'])
        self.assertEqual(result['minimum_host_memory_bytes'],14*1024**3)
        self.assertEqual(result['address_space_limit_bytes'],14*1024**3)


@unittest.skipUnless(sys.platform == 'linux', 'native Unix descriptor locking')
class ModelQueueTests(unittest.TestCase):
    def contender(self):
        root = str(Path(runtime.__file__).resolve().parents[3])
        code = f'''import sys
sys.path.insert(0,{root!r})
from app.domain.document_register.model_queue import shared_model_slot
from app.domain.document_register.local_ai_runtime import LocalRuntimeBusyError
try:
 with shared_model_slot():print('ACQUIRED')
except LocalRuntimeBusyError:print('BUSY')
'''
        return subprocess.check_output([sys.executable, '-B', '-c', code], text=True, timeout=10).strip()

    def test_same_thread_reentrant_other_process_waits_then_resumes(self):
        with shared_model_slot() as first:
            with shared_model_slot() as second:
                self.assertEqual(first, second)
                self.assertEqual(self.contender(), 'BUSY')
            self.assertEqual(self.contender(), 'BUSY')
        self.assertEqual(self.contender(), 'ACQUIRED')

    def test_distinct_thread_cannot_reenter_owning_thread_slot(self):
        result=[]
        def work():
            try:
                with shared_model_slot():result.append('ACQUIRED')
            except runtime.LocalRuntimeBusyError:result.append('BUSY')
        with shared_model_slot():
            thread=threading.Thread(target=work);thread.start();thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
        self.assertEqual(result,['BUSY'])

    def test_inherited_child_keeps_slot_after_parent_context_closes(self):
        child=None
        try:
            with shared_model_slot() as fd:
                child=subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(20)'],
                    pass_fds=(fd,),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.assertIsNone(child.poll())
            self.assertEqual(self.contender(),'BUSY')
            child.terminate();child.wait(timeout=5)
            self.assertEqual(self.contender(),'ACQUIRED')
        finally:
            if child is not None and child.poll() is None:
                child.kill();child.wait(timeout=5)

    def test_symlink_lock_refused_and_original_target_preserved(self):
        import pwd
        with tempfile.TemporaryDirectory(dir=Path(pwd.getpwuid(os.geteuid()).pw_dir)) as folder:
            home=Path(folder);home.chmod(0o700)
            root=home/'.assessor-model-queue';root.mkdir(mode=0o700)
            target=home/'preserve';target.write_text('unchanged');target.chmod(0o600)
            (root/'slot.lock').symlink_to(target)
            with patch.object(pwd,'getpwuid',return_value=SimpleNamespace(pw_dir=str(home))):
                with self.assertRaises((OSError,runtime.LocalRuntimeError)):
                    with shared_model_slot():pass
            self.assertEqual(target.read_text(),'unchanged')

    def test_busy_attachment_worker_does_not_claim_or_discard_queued_work(self):
        from app.workers.document_attachment_jobs import AttachmentJobBatch
        from app.workers import document_attachment_jobs as worker
        from app.domain.document_register import attachment_jobs
        @contextmanager
        def database_lock():yield True
        with patch.object(worker,'_lock',database_lock), \
             patch.object(worker.settings,'D2_DOCUMENT_JOBS_ENABLED',True), \
             patch('app.domain.document_register.model_queue.shared_model_slot',side_effect=runtime.LocalRuntimeBusyError('local_runtime_busy')), \
             patch.object(attachment_jobs,'run_one') as claim:
            with AttachmentJobBatch() as batch:
                self.assertFalse(batch.step(Mock()))
                self.assertFalse(batch.model_attempted)
            claim.assert_not_called()

    def test_busy_model_attempt_is_retryable_in_same_worker_batch(self):
        from app.workers.document_attachment_jobs import AttachmentJobBatch
        with patch.object(runtime,'configured_local_model',side_effect=runtime.LocalRuntimeBusyError('local_runtime_busy')):
            with AttachmentJobBatch() as batch:
                with self.assertRaises(runtime.LocalRuntimeBusyError):batch._ensure_model()
                self.assertFalse(batch.model_attempted)

    def test_busy_description_worker_does_not_consume_retry_claims(self):
        from app.domain.document_register import descriptions
        with patch.object(descriptions,'_worker_ready',return_value=True), \
             patch('app.domain.document_register.model_queue.shared_model_slot',side_effect=runtime.LocalRuntimeBusyError('local_runtime_busy')), \
             patch.object(descriptions,'_claim') as claim:
            for _ in range(5):
                self.assertEqual(descriptions.run_one(),{'worked':False,'state':'waiting_for_model'})
            claim.assert_not_called()

    def test_low_available_memory_defers_before_spawn_and_releases_slot(self):
        import test_local_ai_runtime as fixtures
        with fixtures.fixture() as (config, work, model):
            config=replace(config,model_profile='description_8b')
            with patch.object(runtime,'_host_memory_bytes',return_value=16*1024**3), \
                 patch.object(runtime,'_kernel_memory_bytes',return_value=11*1024**3), \
                 patch.object(runtime.subprocess,'Popen') as spawn:
                with self.assertRaisesRegex(runtime.LocalRuntimeBusyError,'memory_busy'):
                    with runtime.local_model(config,protocol='goods_description_lt_v1'):pass
                spawn.assert_not_called()
            self.assertEqual(self.contender(),'ACQUIRED')


if __name__=='__main__':unittest.main()
