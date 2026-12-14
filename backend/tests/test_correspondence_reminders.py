"""One-hour reminders: synthetic SMTP and isolated PG13 only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from threading import Event
from unittest.mock import patch
import unittest

from sqlalchemy import select
from app.models.system_setting import SystemSetting
from app.models.client_email import ClientEmail
from app.models.inbound_message import InboundMessage
from app.models.imap_mailbox import ImapMailbox
from app.models.audit_log import AuditLog
from app.db.session import Base
from app.domain.preparation import correspondence_dispatch as dispatch
from app.domain.preparation import correspondence_waiting as waiting
from test_correspondence_dispatch import DispatchPGTests


class ReminderPGTests(unittest.TestCase):
    def setUp(self):
        self.base = DispatchPGTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.sessions = self.base.sessions
        self.duties = ['duty1@example.invalid', 'duty2@example.invalid']
        with self.sessions() as db:
            row = db.get(SystemSetting, 'preparation_correspondence_policy:1')
            row.value_json = {**row.value_json, 'automatic_reminders_enabled': True, 'duty_emails': self.duties}
            db.add_all([ClientEmail(client_id=1, email=address, is_active=True) for address in self.duties])
            db.commit()
        self.base.send()
        with self.sessions() as db:
            initial, complete = waiting.sent_questions(db, 1)
            self.assertTrue(complete)
            self.initial = initial[0]
        self.sent_at = waiting.utc(self.initial['sent_at'])
        Base.metadata.create_all(self.base.fixture.engine, tables=[ImapMailbox.__table__])
        self.poll_time = self.sent_at + timedelta(hours=1)
        with self.sessions() as db:
            db.add(ImapMailbox(id=1, host='imap.example.invalid', username='replies@example.invalid',
                mailbox='INBOX', is_enabled=1, last_sync_at=self.poll_time.replace(tzinfo=None)))
            db.flush()
            db.add(AuditLog(event_type='imap_poller.run', ts_utc=self.poll_time.replace(tzinfo=None),
                meta_json=json.dumps({'mailbox_id':1,'uids_found':0,'messages_processed':0})))
            db.commit()

    def fake(self, message):
        with self.sessions() as db:
            receipt = db.scalar(select(SystemSetting).where(
                SystemSetting.value_json['message_id'].as_string() == str(message['Message-ID'])))
            self.assertEqual(receipt.value_json['state'], 'attempted_unknown')
            self.assertIs(receipt.value_json['reminder'], True)
        self.base.messages.append(message)

    def remind(self, *, seconds=3600, transport=None):
        return dispatch.dispatch_reminder(self.sessions, 1, self.base.question_id,
            now=self.sent_at + timedelta(seconds=seconds), transport=transport or self.fake)

    def policy(self, **values):
        with self.sessions() as db:
            row = db.get(SystemSetting, 'preparation_correspondence_policy:1')
            row.value_json = {**row.value_json, **values}
            db.commit()

    def test_not_before_one_hour_and_exact_deadline_sends_once(self):
        self.assertEqual(self.remind(seconds=3599)['state'], 'waiting_for_reply')
        self.assertTrue(self.remind()['sent'])
        self.assertFalse(self.remind(seconds=7200)['sent'])
        self.assertFalse(self.remind(seconds=86400)['sent'])
        self.assertEqual(len(self.base.messages), 2)
        reminder = self.base.messages[1]
        self.assertEqual(reminder['To'], ', '.join(self.duties))
        self.assertEqual(reminder['In-Reply-To'], self.initial['message_id'])
        self.assertEqual(reminder['References'], self.initial['message_id'])
        self.assertFalse(reminder.is_multipart())
        self.base.network.assert_not_called()

    def test_missing_contacts_remain_todo_without_fallback_to_customer(self):
        self.policy(duty_emails=[])
        self.assertEqual(self.remind()['state'], 'reminder_blocked_missing_duty_contacts')
        self.assertEqual(len(self.base.messages), 1)

    def test_unverified_or_other_client_duty_contact_blocks_whole_reminder(self):
        self.policy(duty_emails=['not-registered@example.invalid'])
        self.assertEqual(self.remind()['state'], 'reminder_blocked_unverified_duty_contacts')
        with self.sessions() as db:
            db.add(ClientEmail(client_id=2, email='not-registered@example.invalid', is_active=True))
            db.commit()
        self.assertEqual(self.remind()['state'], 'reminder_blocked_unverified_duty_contacts')
        self.assertEqual(len(self.base.messages), 1)

    def test_reply_received_even_before_binding_stops_reminder(self):
        self.base.reply()
        self.assertEqual(self.remind()['state'], 'reply_received_needs_review')
        self.assertEqual(len(self.base.messages), 1)

    def test_received_question_answer_stops_reminder_without_approval(self):
        self.base.reply()
        dispatch.reconcile_tick(self.sessions)
        with self.assertRaisesRegex(ValueError, 'question_not_open'): self.remind()
        self.assertEqual(len(self.base.messages), 1)

    def test_unavailable_reply_source_does_not_mean_no_reply(self):
        path = self.base.reply()
        # Deliberately make only the synthetic message's storage reference unavailable.
        with self.sessions() as db:
            db.get(InboundMessage, 11).raw_storage_path = str(path.with_name('missing.eml'))
            db.commit()
        self.assertEqual(self.remind()['state'], 'source_check_incomplete')
        self.assertEqual(len(self.base.messages), 1)

    def test_two_workers_can_send_only_one_reminder(self):
        entered, release = Event(), Event()
        def slow(message):
            self.fake(message)
            entered.set()
            self.assertTrue(release.wait(10))
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.remind, transport=slow)
            self.assertTrue(entered.wait(10))
            try:
                self.assertFalse(pool.submit(self.remind).result(timeout=10)['sent'])
            finally: release.set()
            self.assertTrue(first.result(timeout=10)['sent'])
        self.assertEqual(len(self.base.messages), 2)

    def test_timeout_and_changed_contacts_never_resend_reminder(self):
        def uncertain(message):
            self.fake(message)
            raise TimeoutError('synthetic SMTP uncertainty')
        self.assertEqual(self.remind(transport=uncertain)['state'], 'attempted_unknown')
        self.policy(duty_emails=[self.duties[1]])
        replay = self.remind(seconds=3601)
        self.assertEqual(replay['state'], 'attempted_unknown')
        self.assertTrue(replay['duplicate'])
        self.assertEqual(len(self.base.messages), 2)

    def test_crash_before_transport_keeps_durable_claim(self):
        def crash(message): raise KeyboardInterrupt('synthetic crash')
        with self.assertRaises(KeyboardInterrupt): self.remind(transport=crash)
        self.assertEqual(self.remind(seconds=3601)['state'], 'attempted_unknown')
        self.assertEqual(len(self.base.messages), 1)

    def test_answer_arriving_after_claim_is_checked_again_before_smtp(self):
        actual = dispatch.log_event_system
        def log(db, event, **kwargs):
            actual(db, event, **kwargs)
            if event == 'correspondence.dispatch_attempted' and kwargs['meta_dict'].get('reminder'):
                self.base.reply()
                dispatch.reconcile_tick(self.sessions)
        with patch.object(dispatch, 'log_event_system', side_effect=log):
            self.assertEqual(self.remind()['state'], 'cancelled_no_longer_needed')
        self.assertEqual(len(self.base.messages), 1)

    def test_reply_to_reminder_from_second_recipient_links_same_question(self):
        self.remind()
        path = self.base.eml('duty-reply', sender=self.duties[1],
            reference=self.base.messages[-1]['Message-ID'])
        with self.sessions() as db:
            db.add(InboundMessage(id=11, provider='test', provider_message_id='duty-reply',
                from_email=self.duties[1], client_id=1, raw_storage_path=str(path), status='new'))
            db.commit()
        # Historical actual recipients remain verifiable after policy edits.
        self.policy(duty_emails=[])
        dispatch.reconcile_tick(self.sessions)
        with self.sessions() as db:
            self.assertEqual(db.get(InboundMessage, 11).order_id, 1)
            state = waiting.inspect_client(db, 1, draft_id=1, now=self.sent_at + timedelta(hours=2))
            self.assertEqual(state['items'][0]['status'], 'reply_received_needs_review')

    def test_disabled_global_or_client_reminder_permission_never_sends(self):
        with patch.object(dispatch.settings, 'CORRESPONDENCE_AUTO_SEND_ENABLED', False):
            self.assertEqual(self.remind()['state'], 'disabled')
        self.policy(automatic_reminders_enabled=False)
        with self.assertRaisesRegex(ValueError, 'client_disabled'): self.remind()
        self.assertEqual(len(self.base.messages), 1)

    def test_existing_scheduler_dispatches_reminder_with_initial_questions_disabled(self):
        self.policy(automatic_questions_enabled=False)
        actual = dispatch.dispatch_reminder
        def due(*args, **kwargs):
            return actual(*args, **kwargs, now=self.sent_at + timedelta(hours=1))
        with patch.object(dispatch, 'dispatch_reminder', side_effect=due):
            result = dispatch.dispatch_tick(self.sessions, transport=self.fake)
        self.assertTrue(result['items'][0]['reminder']['sent'])
        self.assertEqual(len(self.base.messages), 2)

    def test_stale_failed_or_unknown_reply_mailbox_prevents_reminder(self):
        self.assertEqual(self.remind(seconds=3901)['state'], 'reply_mailbox_check_required')
        with self.sessions() as db:
            db.add(AuditLog(event_type='imap_poller.error', meta_json=json.dumps({'mailbox_id':1})))
            db.commit()
        self.assertEqual(self.remind()['state'], 'reply_mailbox_check_required')
        self.assertEqual(len(self.base.messages), 1)

    def test_skipped_reply_cannot_be_erased_by_a_later_empty_poll(self):
        with self.sessions() as db:
            db.add(AuditLog(event_type='admin.imap.message_skipped',
                meta_json=json.dumps({'reason':'skip_fetch_failed'})))
            db.commit()
        self.assertEqual(self.remind()['state'], 'reply_mailbox_check_required')
        self.assertEqual(len(self.base.messages), 1)
