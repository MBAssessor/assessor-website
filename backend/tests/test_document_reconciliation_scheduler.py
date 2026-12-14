"""Both worker entry points retain the existing PG advisory gate and limits."""
from unittest import TestCase
from unittest.mock import MagicMock,patch
from app.workers import document_processing as worker
from app.domain.document_register import reconciliation_jobs as jobs


class ReconciliationSchedulerTests(TestCase):
    def test_off_performs_no_work_or_lock(self):
        with patch.object(worker.settings,'D2_DOCUMENT_JOBS_ENABLED',False),patch.object(worker,'engine') as engine,patch.object(jobs,'run_one') as run:
            self.assertFalse(worker._reconciliation_step(deadline=100))
            run.assert_not_called();engine.connect.assert_not_called()

    def test_scheduled_step_reuses_held_gate_and_passes_exact_deadline(self):
        with patch.object(worker.settings,'D2_DOCUMENT_JOBS_ENABLED',True),patch.object(worker,'engine') as engine,patch.object(jobs,'run_one',return_value={'worked':True}) as run:
            self.assertTrue(worker._reconciliation_step(deadline=123,scheduler_locked=True))
            run.assert_called_once_with(deadline=123);engine.connect.assert_not_called()

    def test_continuous_cli_busy_gate_cannot_claim(self):
        engine=MagicMock();engine.dialect.name='postgresql'
        connection=engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.scalar_one.return_value=False
        with patch.object(worker.settings,'D2_DOCUMENT_JOBS_ENABLED',True),patch.object(worker,'engine',engine),patch.object(jobs,'run_one') as run:
            self.assertFalse(worker._reconciliation_step(deadline=123))
            run.assert_not_called();self.assertEqual(connection.execute.call_count,1)

    def test_claim_failure_unlocks_same_continuous_connection(self):
        engine=MagicMock();engine.dialect.name='postgresql'
        connection=engine.connect.return_value.__enter__.return_value
        connection.execute.return_value.scalar_one.return_value=True
        with patch.object(worker.settings,'D2_DOCUMENT_JOBS_ENABLED',True),patch.object(worker,'engine',engine),patch.object(jobs,'run_one',side_effect=ValueError('synthetic')):
            with self.assertRaisesRegex(ValueError,'synthetic'):worker._reconciliation_step(deadline=123)
        calls=connection.execute.call_args_list
        self.assertIn('pg_try_advisory_lock',str(calls[0].args[0]))
        self.assertIn('pg_advisory_unlock',str(calls[1].args[0]))
        self.assertEqual(calls[0].args[1],calls[1].args[1])
