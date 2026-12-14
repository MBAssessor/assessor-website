"""Default-off question delivery. Durable claim BEFORE SMTP; never blind retry.

Existing system_settings stores operational delivery receipts, not declarations.
Its primary key is the cross-worker deduplication constraint. An SMTP timeout,
process loss or receipt failure leaves an immutable attempt and a blocked claim.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from hashlib import sha256
import json
import smtplib
import ssl

from sqlalchemy import select, func, text, cast
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.dialects.postgresql import JSONB
from app.core.config import settings
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import clarifications, correspondence_waiting as waiting
from app.models import OrderDraft
from app.models.client_email import ClientEmail
from app.models.inbound_message import InboundMessage
from app.models.imap_mailbox import ImapMailbox
from app.models.audit_log import AuditLog
from app.models.order import Order
from app.models.system_setting import SystemSetting
from app.services.audit import log_event_system

TEMPLATE = 'document_clarification_v1'
PREFIX = 'correspondence_dispatch:'
MAX_DRAFTS = 100


def delivery_identity(client_id, draft_id, question):
    # Source refresh / a newly allocated UUID must not resend the same question.
    intent = [client_id, draft_id, sorted(question['fields']), question['question'].strip()]
    return sha256(json.dumps(intent, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def smtp_transport(message):
    """Existing SMTP account, verified STARTTLS, no attachments or logging secrets."""
    if not settings.SMTP_HOST or not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        raise ValueError('correspondence_smtp_not_configured')
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as server:
        server.ehlo()
        server.starttls(context=ssl.create_default_context())
        server.ehlo()
        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        refused = server.send_message(message)
        if refused:
            raise ValueError('correspondence_recipient_refused')


def _context(db, draft_id, question_id, *, reminder=False):
    initial = db.scalar(select(OrderDraft).where(OrderDraft.id == draft_id).with_for_update())
    if initial is None:
        raise ValueError('correspondence_draft_missing')
    initial_question = clarifications._item(clarifications._ledger(initial), question_id)
    draft, docs, client_id = packages._context(db, draft_id, initial_question['created_by'])
    question = clarifications._item(clarifications._ledger(draft), question_id)
    if question['status'] != 'question_prepared' or question.get('answer') is not None:
        raise ValueError('correspondence_question_not_open')
    policy_flag = 'automatic_reminders_enabled' if reminder else 'automatic_questions_enabled'
    if not waiting.client_policy(db, client_id)[policy_flag]:
        raise ValueError('correspondence_client_disabled')
    if not clarifications._item_source_current(question,
            clarifications._source_fingerprint(draft, docs),
            clarifications._source_context_fingerprint(db, draft, docs, client_id)):
        raise ValueError('correspondence_source_changed')
    clarifications._validated_fields(question['fields'])
    clarifications._validated_text(question['question'], 'question', clarifications.MAX_QUESTION_CHARS)
    order = db.get(Order, draft.order_id)
    original = db.get(InboundMessage, draft.inbound_message_id)
    if not order or not original or original.order_id != order.id or original.client_id != client_id:
        raise ValueError('correspondence_original_order_required')
    clarifications._verified_inbound(db, client_id, original.id)
    headers = waiting.header_evidence(original)
    recipient = waiting.addresses([original.from_email])[0]
    if headers['automatic'] or headers['sender'] != recipient:
        raise ValueError('correspondence_sender_mismatch')
    owners = set(db.scalars(select(ClientEmail.client_id).where(
        func.lower(ClientEmail.email) == recipient, ClientEmail.is_active.is_(True))))
    if owners != {client_id}:
        raise ValueError('correspondence_recipient_not_unique_active_client')
    sender = waiting.addresses([settings.SMTP_FROM])[0]
    reply_to = waiting.addresses([settings.CORRESPONDENCE_REPLY_TO])[0]
    return draft, question, client_id, recipient, sender, reply_to, order.order_no


def _deliver_claim(db, key, receipt, message, deliver, *, before_delivery=None):
    existing = db.get(SystemSetting, key)
    if existing:
        return {'state': existing.value_json['state'], 'sent': False, 'duplicate': True}
    claimed = db.execute(insert(SystemSetting).values(key=key, value_json=receipt)
        .on_conflict_do_nothing(index_elements=['key']).returning(SystemSetting.key)).scalar_one_or_none()
    if claimed is None:
        return {'state': 'already_claimed', 'sent': False, 'duplicate': True}
    log_event_system(db, 'correspondence.dispatch_attempted', client_id=receipt['client_id'], meta_dict=receipt)
    if before_delivery is not None and not before_delivery():
        db.get(SystemSetting, key).value_json = {**receipt, 'state': 'cancelled_no_longer_needed'}
        log_event_system(db, 'correspondence.dispatch_cancelled', client_id=receipt['client_id'],
            meta_dict={'dispatch_key': receipt['dispatch_key'], 'draft_id': receipt['draft_id'],
                'question_id': receipt['question_id'], 'reason': 'final_context_check'})
        return {'state': 'cancelled_no_longer_needed', 'sent': False}
    try:
        deliver(message)
    except Exception:
        log_event_system(db, 'correspondence.dispatch_outcome_unknown', client_id=receipt['client_id'],
            meta_dict={'dispatch_key': receipt['dispatch_key'], 'draft_id': receipt['draft_id'],
                'question_id': receipt['question_id']})
        return {'state': 'attempted_unknown', 'sent': False, 'requires_operator': True}
    db.get(SystemSetting, key).value_json = {**receipt, 'state': 'smtp_accepted'}
    log_event_system(db, 'email.sent', client_id=receipt['client_id'], meta_dict={
        'template': TEMPLATE, 'subject': str(message['Subject']), 'meta': receipt})
    return {'state': 'smtp_accepted', 'sent': True, 'dispatch_key': receipt['dispatch_key']}


def dispatch_question(factory, draft_id, question_id, *, transport=None):
    if not settings.CORRESPONDENCE_AUTO_SEND_ENABLED:
        return {'state': 'disabled', 'sent': False}
    deliver = transport or smtp_transport
    # Refuse missing runtime configuration before creating an irreversible claim.
    if transport is None and not all((settings.SMTP_HOST, settings.SMTP_USER, settings.SMTP_PASSWORD)):
        return {'state': 'smtp_not_configured', 'sent': False}
    with factory() as db:
        if db.get_bind().dialect.name != 'postgresql':
            raise ValueError('correspondence_pg_required')
        draft, question, client_id, recipient, sender, reply_to, order_no = _context(db, draft_id, question_id)
        identity = delivery_identity(client_id, draft_id, question)
        sent, complete = waiting.sent_questions(db, client_id)
        if not complete:
            raise ValueError('correspondence_sent_coverage_incomplete')
        ledger = clarifications._ledger(draft)
        for previous in sent:
            if previous['draft_id'] == draft_id:
                old_question = clarifications._item(ledger, previous['question_id'])
                if delivery_identity(client_id, draft_id, old_question) == identity:
                    return {'state': 'already_sent', 'sent': False, 'duplicate': True}
        key = PREFIX + identity
        existing = db.get(SystemSetting, key)
        if existing:
            return {'state': existing.value_json['state'], 'sent': False, 'duplicate': True}
        message_id = '<wa-question-' + identity + '@' + sender.split('@')[1] + '>'
        receipt = {'state': 'attempted_unknown', 'dispatch_key': identity,
            'client_id': client_id, 'draft_id': draft_id, 'order_id': draft.order_id,
            'question_id': question_id, 'question_sha256': packages._digest(question['question']),
            'source_fingerprint': question['source_fingerprint'], 'message_id': message_id,
            'to': recipient, 'attempted_at': datetime.now(timezone.utc).isoformat()}
        subject = 'Užsakymas ' + order_no + ' – dokumentų patikslinimas'
        message = EmailMessage()
        message['From'], message['To'], message['Reply-To'] = sender, recipient, reply_to
        message['Subject'], message['Message-ID'] = subject, message_id
        message['Auto-Submitted'] = 'auto-generated'
        message.set_content('Laba diena,\n\nUžsakymas ' + order_no + '.\n'
            + question['question'] + '\n\nPrašome atsakyti į šį laišką. Ačiū.\n')
        return _deliver_claim(db, key, receipt, message, deliver)


def _reminder_context(db, draft_id, question_id, now):
    context = _context(db, draft_id, question_id, reminder=True)
    draft, question, client_id, _, sender, reply_to, order_no = context
    report = waiting.inspect_client(db, client_id, draft_id=draft_id, now=now)
    state = next((item for item in report['items'] if item['question_id'] == question_id), None)
    if state is None:
        return context, None, [], 'initial_send_not_confirmed'
    if state['status'] != 'reminder_due':
        return context, None, [], state['status']
    sent, complete = waiting.sent_questions(db, client_id)
    initial = [item for item in sent if item['draft_id'] == draft_id
        and item['question_id'] == question_id and not item['reminder']]
    if not complete or not initial:
        return context, None, [], 'initial_send_not_confirmed'
    initial = min(initial, key=lambda item: waiting.utc(item['sent_at']))
    recipients = waiting.client_policy(db, client_id)['duty_emails']
    for address in recipients:
        owners = set(db.scalars(select(ClientEmail.client_id).where(
            func.lower(ClientEmail.email) == address, ClientEmail.is_active.is_(True))))
        if owners != {client_id}:
            return context, None, [], 'reminder_blocked_unverified_duty_contacts'
    return context, initial, recipients, 'reminder_due'


def reply_mailbox_current(db, reply_to, sent_at, now):
    """No stored reply is insufficient evidence if the inbox could not be read."""
    due = waiting.utc(sent_at) + timedelta(seconds=waiting.REMINDER_SECONDS)
    now = waiting.utc(now)
    mailboxes = list(db.scalars(select(ImapMailbox).where(
        func.lower(ImapMailbox.username) == reply_to.lower(),
        func.upper(ImapMailbox.mailbox) == 'INBOX', ImapMailbox.is_enabled == 1).limit(2)))
    if len(mailboxes) != 1 or mailboxes[0].last_sync_at is None:
        return False
    mailbox = mailboxes[0]
    synced = waiting.utc(mailbox.last_sync_at)
    if synced < due or not 0 <= (now - synced).total_seconds() <= waiting.POLL_SECONDS:
        return False
    meta = cast(AuditLog.meta_json, JSONB)
    latest = db.scalar(select(AuditLog).where(AuditLog.event_type.in_(
        ['imap_poller.run', 'imap_poller.error', 'admin.imap.poll_error']),
        meta['mailbox_id'].astext == str(mailbox.id)).order_by(AuditLog.id.desc()).limit(1))
    if latest is None or latest.event_type != 'imap_poller.run':
        return False
    poll_time = waiting.utc(latest.ts_utc)
    poll = json.loads(latest.meta_json)
    if not synced <= poll_time <= now or not (
        type(poll.get('uids_found')) is int and type(poll.get('messages_processed')) is int
        and poll['uids_found'] == poll['messages_processed'] >= 0):
        return False
    # Older skip records lack an account ID. Be conservative across such gaps;
    # a later empty poll does not prove a previously skipped reply was recovered.
    skipped = db.scalar(select(AuditLog.id).where(
        AuditLog.event_type == 'admin.imap.message_skipped',
        AuditLog.ts_utc >= waiting.utc(sent_at).replace(tzinfo=None),
        meta['reason'].astext.in_(['skip_fetch_failed', 'skip_parse_error'])).limit(1))
    return skipped is None


def dispatch_reminder(factory, draft_id, question_id, *, transport=None, now=None):
    if not settings.CORRESPONDENCE_AUTO_SEND_ENABLED:
        return {'state': 'disabled', 'sent': False}
    if transport is None and not all((settings.SMTP_HOST, settings.SMTP_USER, settings.SMTP_PASSWORD)):
        return {'state': 'smtp_not_configured', 'sent': False}
    with factory() as db:
        if db.get_bind().dialect.name != 'postgresql':
            raise ValueError('correspondence_pg_required')
        context, initial, recipients, state = _reminder_context(db, draft_id, question_id, now)
        if state != 'reminder_due':
            return {'state': state, 'sent': False}
        draft, question, client_id, _, sender, reply_to, order_no = context
        # Independent of duty-address changes, clock ticks, retries and restarts.
        identity = packages._digest(['reminder1', client_id, draft_id, initial['message_id']])
        key = PREFIX + identity
        receipt = {'state': 'attempted_unknown', 'dispatch_key': identity,
            'client_id': client_id, 'draft_id': draft_id, 'order_id': draft.order_id,
            'question_id': question_id, 'reminder': True, 'reminder_number': 1,
            'initial_message_id': initial['message_id'], 'initial_audit_id': initial['audit_id'],
            'source_fingerprint': question['source_fingerprint'], 'question_sha256': packages._digest(question['question']),
            'message_id': '<wa-reminder-' + identity + '@' + sender.split('@')[1] + '>',
            'to': recipients[0], 'recipients': recipients,
            'attempted_at': datetime.now(timezone.utc).isoformat()}
        message = EmailMessage()
        message['From'], message['To'], message['Reply-To'] = sender, ', '.join(recipients), reply_to
        message['Subject'] = 'Priminimas: užsakymas ' + order_no + ' – dokumentų patikslinimas'
        message['Message-ID'] = receipt['message_id']
        message['In-Reply-To'] = message['References'] = initial['message_id']
        message['Auto-Submitted'] = 'auto-generated'
        message.set_content('Laba diena,\n\nNegavome atsakymo į užsakymo ' + order_no
            + ' dokumentų patikslinimo užklausą.\n' + question['question']
            + '\n\nPrašome atsakyti į šį laišką. Ačiū.\n')
        def still_needed():
            try:
                with factory() as fresh:
                    _, current_initial, current_recipients, current_state = _reminder_context(fresh, draft_id, question_id, now)
                    return (current_state == 'reminder_due' and current_initial['message_id'] == initial['message_id']
                        and current_recipients == recipients)
            except (ValueError, OSError, packages.DeclarationAttachmentError):
                return False
        return _deliver_claim(db, key, receipt, message, transport or smtp_transport, before_delivery=still_needed)


def dispatch_tick(factory, *, transport=None):
    if not settings.CORRESPONDENCE_AUTO_SEND_ENABLED:
        return {'state': 'disabled', 'items': []}
    # Existing worker only; lock is held separately across delivery commits.
    with factory() as scheduler:
        if scheduler.get_bind().dialect.name != 'postgresql':
            raise ValueError('correspondence_pg_required')
        if not scheduler.execute(text('select pg_try_advisory_xact_lock(7265130298198012)')).scalar_one():
            return {'state': 'already_running', 'items': []}
        drafts = list(scheduler.scalars(select(OrderDraft).where(OrderDraft.status == 'draft')
            .order_by(OrderDraft.id.desc()).limit(MAX_DRAFTS + 1)))
        if len(drafts) > MAX_DRAFTS:
            return {'state': 'draft_limit_requires_operator', 'items': []}
        targets = [(d.id, q['id']) for d in drafts for q in clarifications._ledger(d)['items']
            if q.get('status') == 'question_prepared' and q.get('answer') is None]
        results = []
        for draft_id, question_id in targets:
            try:
                result = dispatch_question(factory, draft_id, question_id, transport=transport)
            except (ValueError, packages.DeclarationAttachmentError):
                result = {'state': 'context_requires_review', 'sent': False}
            results.append({'draft_id': draft_id, 'question_id': question_id, **result})
            try:
                reminder = dispatch_reminder(factory, draft_id, question_id, transport=transport)
            except (ValueError, packages.DeclarationAttachmentError):
                reminder = {'state': 'context_requires_review', 'sent': False}
            results[-1]['reminder'] = reminder
        return {'state': 'checked', 'items': results}


def bind_answer_in_session(db, target, inbound):
    """Exact thread match is evidence arrival, never acceptance or Apply."""
    if target.get('template') != TEMPLATE:
        return False
    locked_draft = db.scalar(select(OrderDraft).where(OrderDraft.id == target['draft_id'])
        .with_for_update().execution_options(populate_existing=True))
    if locked_draft is None:
        raise ValueError('correspondence_reply_draft_missing')
    draft, docs, client_id = packages._context(db, target['draft_id'],
        clarifications._item(clarifications._ledger(locked_draft), target['question_id'])['created_by'])
    ledger = clarifications._ledger(draft)
    question = clarifications._item(ledger, target['question_id'])
    existing = question.get('answer')
    if existing is not None or question['status'] != 'question_prepared':
        return False  # Preserve earlier answers, reviews and human decisions.
    if not clarifications._item_source_current(question, clarifications._source_fingerprint(draft, docs),
            clarifications._source_context_fingerprint(db, draft, docs, client_id)):
        return False
    source = clarifications._verified_inbound(db, client_id, inbound.id)
    body = source['body'].strip()
    if not body or len(body) > clarifications.MAX_ANSWER_CHARS:
        return False  # Keep full original and linked mail for manual review.
    changed = deepcopy(question)
    changed.update(status='answer_received', review=None, answer={
        'text': body, 'inbound_message_id': inbound.id, 'raw_eml_sha256': source['raw_eml_sha256'],
        'body_sha256': source['body_sha256'], 'binding': 'automatic_thread_match',
        'bound_by': question['created_by'], 'bound_at': clarifications._now()})
    clarifications._save(draft, {'revision': ledger['revision'] + 1,
        'items': [changed if q['id'] == question['id'] else q for q in ledger['items']]})
    return True


def reconcile_tick(factory):
    """Recover replies already ingested before this worker was enabled."""
    results = []
    with factory() as db:
        rows = list(db.scalars(select(InboundMessage).where(InboundMessage.client_id.is_not(None))
            .order_by(InboundMessage.id.desc()).limit(waiting.MAX_ROWS + 1)))
        if len(rows) > waiting.MAX_ROWS:
            return {'state': 'reply_limit_requires_operator', 'items': []}
        identities = [row.id for row in rows]
    for identity in identities:
        with factory() as db:
            inbound = db.get(InboundMessage, identity)
            try:
                result = waiting.bind_inbound_reply(db, inbound)
            except (ValueError, OSError, packages.DeclarationAttachmentError):
                db.rollback()
                result = {'state': 'source_requires_review'}
            results.append({'inbound_message_id': identity, **result})
    return {'state': 'checked', 'items': results}


def inspect_deliveries(db, client_id, draft_id=None):
    query = select(SystemSetting).where(SystemSetting.key.like(PREFIX + '%'),
        SystemSetting.value_json['client_id'].as_integer() == client_id)
    if draft_id is not None:
        query = query.where(SystemSetting.value_json['draft_id'].as_integer() == draft_id)
    rows = list(db.scalars(query.order_by(SystemSetting.key).limit(waiting.MAX_ROWS + 1)))
    return {'complete': len(rows) <= waiting.MAX_ROWS, 'items': [
        {name: row.value_json.get(name) for name in
            ('draft_id', 'question_id', 'state', 'attempted_at')}
        for row in rows[:waiting.MAX_ROWS]]}
