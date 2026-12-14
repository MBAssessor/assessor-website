import subprocess
import unittest
from unittest.mock import Mock, patch

from app.workers.mail_document_supervisor import Child, commands
from app.workers import mail_document_supervisor as supervisor


class MailDocumentSupervisorTests(unittest.TestCase):
    def test_mail_and_worker_are_independent_children_without_shell_or_secrets(self):
        values = commands(30)
        self.assertIn('app.workers.imap_poller', values['mail'])
        self.assertIn('app.workers.document_processing', values['documents'])
        process = Mock(pid=123)
        process.poll.return_value = None
        spawn = Mock(return_value=process)
        child = Child('documents', values['documents'], spawn=spawn)
        child.tick(0); child.tick(10)
        spawn.assert_called_once_with(values['documents'], stdin=subprocess.DEVNULL)

    def test_exited_child_has_bounded_backoff_and_other_child_is_unaffected(self):
        first = Mock(pid=1); first.poll.return_value = 1
        second = Mock(pid=2); second.poll.return_value = None
        spawn = Mock(side_effect=[first, second])
        child = Child('documents', ['python', 'worker'], spawn=spawn)
        child.tick(0); child.tick(1); child.tick(2)
        self.assertEqual(spawn.call_count, 1)
        child.tick(3)
        self.assertEqual(spawn.call_count, 2)

    def test_shutdown_terminates_only_owned_live_child_and_waits(self):
        process = Mock(pid=7); process.poll.return_value = None
        child = Child('documents', [], spawn=Mock(return_value=process)); child.tick(0)
        child.request_stop(); child.wait(30)
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=30)
        process.kill.assert_not_called()

    def test_forced_cleanup_targets_only_owned_child(self):
        process = Mock(pid=8); process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired('worker', 1), 0]
        child = Child('documents', [], spawn=Mock(return_value=process)); child.tick(0); child.wait(1)
        process.kill.assert_called_once()

    def test_bad_intervals_rejected_before_spawn(self):
        for value in [True, 0, -1, 301, '30']:
            with self.assertRaises(ValueError): commands(value)

    def test_missing_model_does_not_stop_the_mail_child(self):
        mail, documents = Mock(), Mock()
        mail.name, documents.name = 'mail', 'documents'
        stop = Mock(); stop.is_set.side_effect = [False, True]
        with patch.object(supervisor.threading, 'Event', return_value=stop), \
             patch.object(supervisor, 'Child', side_effect=[mail, documents]), \
             patch.object(supervisor.signal, 'signal'), \
             patch('app.domain.document_register.local_ai_runtime.model_role_status', return_value={'ready': False}), \
             patch.dict(supervisor.os.environ, {'D2_DOCUMENT_JOBS_ENABLED': 'true'}):
            supervisor.main()
        mail.tick.assert_called_once()
        documents.tick.assert_not_called()

    def test_failed_spawn_is_bounded_without_crashing_the_supervisor(self):
        spawn = Mock(side_effect=OSError('synthetic resource limit'))
        child = Child('documents', [], spawn=spawn)
        child.tick(0); child.tick(1)
        self.assertEqual(spawn.call_count, 1)
        self.assertIsNone(child.process)
        self.assertEqual(child.next_start, 2)

    def test_child_exit_race_during_termination_is_safe(self):
        process = Mock(pid=9); process.poll.return_value = None
        process.terminate.side_effect = ProcessLookupError()
        child = Child('documents', [], spawn=Mock(return_value=process)); child.tick(0)
        child.request_stop()


if __name__ == '__main__':
    unittest.main()
