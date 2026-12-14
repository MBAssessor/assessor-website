"""Private PG13 only. Synthetic mail transport; never external SMTP."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from email.message import EmailMessage
from threading import Event
from unittest.mock import patch
import os
import unittest

from sqlalchemy import select
from app.db.session import Base
from app.models import OrderDraft
from app.models.audit_log import AuditLog
from app.models.client_email import ClientEmail
from app.models.inbound_message import InboundMessage
from app.models.order import Order
from app.models.system_setting import SystemSetting
from app.domain.preparation import clarifications as questions
from app.domain.preparation import correspondence_dispatch as dispatch
from app.domain.preparation import correspondence_waiting as waiting
from test_attachment_packages import AttachmentPackageTests


class DispatchPGTests(unittest.TestCase):
    def setUp(self):
        if not os.getenv('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            self.skipTest('Requires private synthetic PG13')
        self.fixture = AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.sessions = self.fixture.sessions
        Base.metadata.create_all(self.fixture.engine, tables=[SystemSetting.__table__, ClientEmail.__table__])
        self.enterContext(patch.object(questions, 'get_imap_storage_dir', return_value=self.fixture.root))
        self.enterContext(patch.object(waiting, 'get_imap_storage_dir', return_value=self.fixture.root))
        self.enterContext(patch.object(dispatch.settings, 'CORRESPONDENCE_AUTO_SEND_ENABLED', True))
        self.enterContext(patch.object(dispatch.settings, 'SMTP_FROM', 'orders@example.invalid'))
        self.enterContext(patch.object(dispatch.settings, 'CORRESPONDENCE_REPLY_TO', 'replies@example.invalid'))
        self.network = self.enterContext(patch('smtplib.SMTP', side_effect=AssertionError('External SMTP forbidden in tests')))
        self.messages = []
        original = self.eml('original', body='Please process this synthetic document package.')
        with self.sessions() as db:
            db.add(Order(id=1, client_id=1, order_no='SYN-1', title='Synthetic', status='new', created_by_user_id=1))
            db.flush()
            db.add(InboundMessage(id=10, provider='test', provider_message_id='original',
                from_email='client@example.invalid', client_id=1, order_id=1,
                raw_storage_path=str(original), status='new'))
            db.flush()
            draft = db.get(OrderDraft, 1)
            draft.inbound_message_id, draft.order_id = 10, 1
            db.add(ClientEmail(client_id=1, email='client@example.invalid', is_active=True))
            db.add(SystemSetting(key='preparation_correspondence_policy:1', value_json={
                'version': 1, 'automatic_questions_enabled': True}))
            db.commit()
        state = questions.list_clarifications(1, 1)
        result = questions.create_clarification(1, 1, ['pallet_count'],
            'INV: 32 pallets; origin letter page 4: 23 pallets. Please confirm.', state['source_fingerprint'])
        self.question_id = result['items'][0]['id']

    def eml(self, name, *, body='Confirmed 32 pallets.', reference=None, sender='client@example.invalid', automatic=False):
        message = EmailMessage()
        message['From'], message['To'] = sender, 'replies@example.invalid'
        message['Subject'] = 'Synthetic'
        if reference: message['In-Reply-To'] = reference
        if automatic: message['Auto-Submitted'] = 'auto-replied'
        message.set_content(body)
        path = self.fixture.root / (name + '.eml')
        path.write_bytes(message.as_bytes())
        return path

    def fake(self, message):
        # The claim must already be durable and visible from a second session.
        with self.sessions() as db:
            claim = db.scalar(select(SystemSetting).where(SystemSetting.key.like(dispatch.PREFIX + '%')))
            self.assertEqual(claim.value_json['state'], 'attempted_unknown')
            self.assertTrue(db.scalar(select(AuditLog.id).where(AuditLog.event_type == 'correspondence.dispatch_attempted')))
        self.messages.append(message)

    def send(self, transport=None):
        return dispatch.dispatch_question(self.sessions, 1, self.question_id, transport=transport or self.fake)

    def reply(self, **kwargs):
        path = self.eml('reply', reference=self.messages[0]['Message-ID'], **kwargs)
        with self.sessions() as db:
            db.add(InboundMessage(id=11, provider='test', provider_message_id='reply',
                from_email=kwargs.get('sender', 'client@example.invalid'), client_id=1,
                raw_storage_path=str(path), status='new', created_at=datetime.utcnow()))
            db.commit()
        return path

    def test_success_durable_claim_duplicate_tick_and_mail_headers(self):
        self.assertEqual(self.send()['state'], 'smtp_accepted')
        self.assertFalse(self.send()['sent'])
        dispatch.dispatch_tick(self.sessions, transport=self.fake)
        self.assertEqual(len(self.messages), 1)
        message = self.messages[0]
        self.assertEqual(message['To'], 'client@example.invalid')
        self.assertEqual(message['Reply-To'], 'replies@example.invalid')
        self.assertIn('32 pallets', message.get_content())
        self.assertFalse(message.is_multipart())
        self.network.assert_not_called()

    def test_runtime_and_client_disabled_never_send(self):
        with patch.object(dispatch.settings, 'CORRESPONDENCE_AUTO_SEND_ENABLED', False):
            self.assertEqual(self.send()['state'], 'disabled')
        with self.sessions() as db:
            db.get(SystemSetting, 'preparation_correspondence_policy:1').value_json = {'version': 2}
            db.commit()
        with self.assertRaisesRegex(ValueError, 'client_disabled'): self.send()
        self.assertEqual(self.messages, [])

    def test_source_changed_and_inactive_recipient_fail_closed(self):
        with self.sessions() as db:
            client = db.scalar(select(ClientEmail))
            client.is_active = False
            db.commit()
        with self.assertRaisesRegex(ValueError, 'recipient_not_unique'): self.send()
        with self.sessions() as db:
            db.scalar(select(ClientEmail)).is_active = True
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = {**draft.extracted_data, 'source_changed': True}
            db.commit()
        with self.assertRaises(Exception): self.send()
        self.assertEqual(self.messages, [])

    def test_timeout_after_acceptance_is_not_retried(self):
        def uncertain(message):
            self.fake(message)
            raise TimeoutError('simulated SMTP loss')
        self.assertEqual(self.send(uncertain)['state'], 'attempted_unknown')
        self.assertFalse(self.send()['sent'])
        self.assertEqual(len(self.messages), 1)
        with self.sessions() as db:
            delivery = dispatch.inspect_deliveries(db, 1, 1)
            self.assertEqual(delivery['items'][0]['state'], 'attempted_unknown')
            self.assertEqual(dispatch.inspect_deliveries(db, 2, 1)['items'], [])

    def test_crash_after_claim_before_network_blocks_replay(self):
        def crash(message): raise KeyboardInterrupt('simulated process loss')
        with self.assertRaises(KeyboardInterrupt): self.send(crash)
        self.assertEqual(self.send()['state'], 'attempted_unknown')
        self.assertEqual(self.messages, [])

    def test_audit_failure_before_delivery_rolls_back_claim(self):
        with patch.object(dispatch, 'log_event_system', side_effect=RuntimeError('audit unavailable')):
            with self.assertRaises(RuntimeError): self.send()
        self.assertEqual(self.messages, [])
        self.assertTrue(self.send()['sent'])

    def test_receipt_failure_after_delivery_never_resends(self):
        actual = dispatch.log_event_system
        def log(db, event, **kwargs):
            if event == 'email.sent': raise RuntimeError('receipt unavailable')
            return actual(db, event, **kwargs)
        with patch.object(dispatch, 'log_event_system', side_effect=log):
            with self.assertRaises(RuntimeError): self.send()
        self.assertFalse(self.send()['sent'])
        self.assertEqual(len(self.messages), 1)

    def test_two_workers_send_once(self):
        entered, release = Event(), Event()
        def slow(message):
            self.fake(message)
            entered.set()
            self.assertTrue(release.wait(10))
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.send, slow)
            self.assertTrue(entered.wait(10))
            try:
                second = pool.submit(self.send).result(timeout=10)
                self.assertFalse(second['sent'])
            finally: release.set()
            self.assertTrue(first.result(timeout=10)['sent'])
        self.assertEqual(len(self.messages), 1)

    def test_reply_auto_links_question_and_existing_order_without_acceptance(self):
        self.send()
        self.reply()
        first = dispatch.reconcile_tick(self.sessions)
        self.assertTrue(any(x.get('changed') for x in first['items']))
        state = questions.list_clarifications(1, 1)
        item = state['items'][0]
        self.assertEqual(item['status'], 'answer_received')
        self.assertEqual(item['answer']['binding'], 'automatic_thread_match')
        self.assertIsNone(item['review'])
        self.assertTrue(item['answer_source_valid'])
        revision = state['revision']
        dispatch.reconcile_tick(self.sessions)
        self.assertEqual(questions.list_clarifications(1, 1)['revision'], revision)
        with self.sessions() as db:
            self.assertEqual(db.get(InboundMessage, 11).order_id, 1)
            self.assertEqual(len(list(db.scalars(select(Order)))), 1)
        self.assertEqual(len(self.messages), 1)

    def test_automatic_or_unrecognized_sender_does_not_bind(self):
        self.send()
        self.reply(automatic=True)
        dispatch.reconcile_tick(self.sessions)
        self.assertEqual(questions.list_clarifications(1, 1)['items'][0]['status'], 'question_prepared')

    def test_other_sender_and_other_client_are_not_known_replies(self):
        self.send()
        self.reply(sender='stranger@example.invalid')
        dispatch.reconcile_tick(self.sessions)
        self.assertIsNone(questions.list_clarifications(1, 1)['items'][0]['answer'])
        with self.sessions() as db:
            inbound = db.get(InboundMessage, 11)
            inbound.client_id = 2
            db.commit()
        dispatch.reconcile_tick(self.sessions)
        with self.sessions() as db: self.assertIsNone(db.get(InboundMessage, 11).order_id)

    def test_second_answer_preserves_first_and_closed_question_is_not_resent(self):
        self.send(); self.reply()
        dispatch.reconcile_tick(self.sessions)
        before = deepcopy(questions.list_clarifications(1, 1))
        path = self.eml('second-reply', reference=self.messages[0]['Message-ID'], body='A different answer requiring review.')
        with self.sessions() as db:
            db.add(InboundMessage(id=12, provider='test', provider_message_id='second-reply',
                from_email='client@example.invalid', client_id=1, raw_storage_path=str(path), status='new'))
            db.commit()
        dispatch.reconcile_tick(self.sessions)
        dispatch.dispatch_tick(self.sessions, transport=self.fake)
        self.assertEqual(before, questions.list_clarifications(1, 1))
        self.assertEqual(len(self.messages), 1)

    def test_new_uuid_for_same_unresolved_question_does_not_send_twice(self):
        self.send()
        with self.sessions() as db:
            draft = db.get(OrderDraft, 1)
            ledger = deepcopy(questions._ledger(draft))
            clone = {**ledger['items'][0], 'id': 'new-generated-uuid'}
            ledger['items'].append(clone)
            questions._save(draft, ledger)
            db.commit()
        result = dispatch.dispatch_question(self.sessions, 1, clone['id'], transport=self.fake)
        self.assertTrue(result['duplicate'])
        self.assertEqual(len(self.messages), 1)

    def test_legacy_manually_sent_question_is_not_sent_again(self):
        with self.sessions() as db:
            draft = db.get(OrderDraft, 1)
            ledger = deepcopy(questions._ledger(draft))
            ledger['items'][0]['fields'] = ['customs_office_of_exit']
            questions._save(draft, ledger)
            dispatch.log_event_system(db, 'email.sent', client_id=1, meta_dict={
                'template': 'customs_exit_office_question_v1', 'subject': 'Legacy approved',
                'meta': {'draft_id': 1, 'order_id': 1, 'question_id': self.question_id,
                    'message_id': '<legacy@example.invalid>', 'to': 'client@example.invalid'}})
        self.assertEqual(self.send()['state'], 'already_sent')
        self.assertEqual(self.messages, [])

    def test_monitor_reports_accepted_delivery_but_has_no_send_permission(self):
        self.send()
        with self.sessions() as db:
            report = waiting.inspect_client(db, 1, draft_id=1)
            self.assertFalse(report['can_send'])
            self.assertTrue(report['automatic_questions_enabled'])
            self.assertEqual(report['deliveries']['items'][0]['state'], 'smtp_accepted')
