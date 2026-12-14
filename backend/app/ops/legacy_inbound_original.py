"""One pinned legacy original copy. Caller supplies trusted target/journal bindings.

Linux only. No CLI, startup registration, deletion, source modification or DB DDL.
The normal system audit logger commits the pointer and audit in one transaction.
Journal callback(stage, intent) must durably preserve an immutable exact intent;
its intent result may contain prepared=True for a previously durable preparation.
After an uncertain commit, only reconcile() may decide the outcome.
"""
from collections import Counter
from datetime import timezone
import email
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import PurePosixPath
import stat
import uuid

from sqlalchemy import text
from app.services import audit

EVENT = 'admin.inbound_message.original_relocated'
MAX_RAW = 2 * 1024 * 1024


class RelocationError(RuntimeError):
    pass


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
                                     separators=(',', ':')).encode()).hexdigest()


def _require(ok, code):
    if not ok:
        raise RelocationError(code)


def _directory(path):
    """Open every component relative to a retained descriptor, never follow links."""
    p = PurePosixPath(path)
    _require(p.is_absolute() and '..' not in p.parts and str(p) == path, 'unsafe_path')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in p.parts[1:]:
            nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _source(binding):
    path = PurePosixPath(binding['source_path'])
    parent = _directory(str(path.parent))
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)
    try:
        before = os.fstat(fd)
        expected = {'dev': before.st_dev, 'inode': before.st_ino, 'bytes': before.st_size,
                    'mtime_ns': before.st_mtime_ns, 'ctime_ns': before.st_ctime_ns,
                    'uid': before.st_uid, 'gid': before.st_gid, 'mode': stat.S_IMODE(before.st_mode)}
        _require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= MAX_RAW, 'source_type_size')
        _require(all(binding['source_' + k] == v for k, v in expected.items()), 'source_metadata')
        raw = b''
        while len(raw) <= MAX_RAW:
            chunk = os.read(fd, min(65536, MAX_RAW + 1 - len(raw)))
            if not chunk:
                break
            raw += chunk
        after = os.fstat(fd)
        _require(_stable_stat(before) == _stable_stat(after) and len(raw) == before.st_size, 'source_changed')
        _require(hashlib.sha256(raw).hexdigest() == binding['source_sha256'], 'source_sha256')
        return raw
    finally:
        os.close(fd)


def _private(st, binding, directory=False):
    return (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)) and (
        stat.S_IMODE(st.st_mode) == (0o700 if directory else 0o600)
        and st.st_uid == binding['runtime_uid'] and st.st_gid == binding['runtime_gid'])


def _stable_stat(st):
    # Reading may legitimately update atime; the pinned content identity excludes it.
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_uid, st.st_gid,
            st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _copy(binding, operation_id, raw, replay, *, verify_only=False):
    root = _directory(binding['current_storage'])
    held = [root]
    try:
        st = os.fstat(root)
        rb = binding['storage_binding']
        _require(st.st_dev == rb['device'] and st.st_ino == rb['inode'], 'storage_binding')
        for component in ('imap', 'legacy-originals', operation_id):
            try:
                if verify_only:
                    raise FileExistsError()
                os.mkdir(component, 0o700, dir_fd=held[-1])
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=held[-1])
                os.fchown(child, binding['runtime_uid'], binding['runtime_gid'])
                os.fchmod(child, 0o700)
                os.fsync(child)
                os.fsync(held[-1])
            except FileExistsError:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=held[-1])
            held.append(child)
            # Existing imap is a canonical application directory; the two new
            # descendants must always remain private to the runtime identity.
            if component != 'imap':
                _require(_private(os.fstat(child), binding, True), 'destination_directory')
        try:
            if verify_only:
                raise FileExistsError()
            fd = os.open('original.eml', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=held[-1])
        except FileExistsError:
            _require(replay, 'destination_already_exists_without_prepared_intent')
        else:
            try:
                os.fchown(fd, binding['runtime_uid'], binding['runtime_gid'])
                os.fchmod(fd, 0o600)
                view = memoryview(raw)
                while view:
                    written = os.write(fd, view)
                    _require(written > 0, 'short_write')
                    view = view[written:]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.fsync(held[-1])
        fd = os.open('original.eml', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=held[-1])
        try:
            st = os.fstat(fd)
            _require(_private(st, binding) and st.st_nlink == 1 and st.st_size == len(raw), 'destination_metadata')
            result = b''
            while len(result) <= MAX_RAW:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                result += chunk
            _require(result == raw and _stable_stat(st) == _stable_stat(os.fstat(fd)), 'destination_content')
        finally:
            os.close(fd)
    finally:
        for fd in reversed(held):
            os.close(fd)


def _rows(db, binding):
    p = {'i': binding['inbound_id'], 'd': binding['draft_id'], 'o': binding['order_id']}
    order = dict(db.execute(text('SELECT * FROM orders WHERE id=:o FOR UPDATE'), p).mappings().one())
    draft = dict(db.execute(text('SELECT * FROM order_drafts WHERE id=:d FOR UPDATE'), p).mappings().one())
    inbound = dict(db.execute(text('SELECT * FROM inbound_messages WHERE id=:i FOR UPDATE'), p).mappings().one())
    attachments = [dict(r) for r in db.execute(text('SELECT * FROM inbound_message_attachments WHERE inbound_message_id=:i ORDER BY id FOR UPDATE'), p).mappings()]
    links = [dict(r) for r in db.execute(text('SELECT id,inbound_message_attachment_id,storage_key,sha256,size_bytes,filename,mime FROM draft_documents WHERE order_draft_id=:d ORDER BY id FOR UPDATE'), p).mappings()]
    _require(order['client_id'] == inbound['client_id'] == binding['client_id']
             and inbound['order_id'] == draft['order_id'] == binding['order_id']
             and draft['source_inbound_message_id'] == binding['inbound_id'], 'client_order_binding')
    return inbound, draft, attachments, links


def _identity(raw, inbound, attachments, links, *, date_binding_mode,
              draft_attachment_binding_mode='strict'):
    _require(date_binding_mode in ('utc_naive', 'legacy_header_wall_clock'), 'date_binding_mode')
    _require(draft_attachment_binding_mode in ('strict', 'legacy_null_optional_metadata'), 'draft_attachment_binding_mode')
    msg = email.message_from_bytes(raw)
    _require(all(len(msg.get_all(name, [])) == 1 for name in ('From', 'Subject', 'Date')), 'message_header_cardinality')
    _require((msg.get('Subject') or '').strip() == (inbound['subject'] or '')
             and (msg.get('From') or '').strip() == inbound['from_email'], 'message_headers')
    try:
        received = parsedate_to_datetime(msg['Date'])
    except (TypeError, ValueError, OverflowError):
        raise RelocationError('message_date_invalid') from None
    _require(received is not None and received.tzinfo is not None and received.utcoffset() is not None,
             'message_date_timezone')
    if date_binding_mode == 'utc_naive':
        received = received.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        # Explicit, operator-pinned legacy DB conversion provenance. This
        # validates the historical value; it never rewrites its timestamp.
        received = received.replace(tzinfo=None)
    _require(received == inbound['received_at'], 'message_date')
    parts = []
    for part in msg.walk():
        if not part.is_multipart() and part.get_filename():
            data = part.get_payload(decode=True) or b''
            parts.append((part.get_filename(), part.get_content_type(), len(data), hashlib.sha256(data).hexdigest()))
    _require(Counter(parts) == Counter((a['filename'], a['content_type'], a['size'], a['sha256']) for a in attachments), 'mime_attachment_identity')
    by_id = {a['id']: a for a in attachments}
    _require(len(links) == len(attachments) and Counter(x['inbound_message_attachment_id'] for x in links) == Counter(by_id.keys()), 'draft_attachment_links')
    for link in links:
        a = by_id[link['inbound_message_attachment_id']]
        _require((link['filename'], link['mime']) == (a['filename'], a['content_type']), 'draft_attachment_metadata')
        optional = (link['size_bytes'], link['sha256'], link['storage_key'])
        if draft_attachment_binding_mode == 'legacy_null_optional_metadata':
            # Preserve the historical absence exactly. Identity is established
            # from pinned inbound attachments and MIME, never invented here.
            _require(optional == (None, None, None), 'draft_attachment_metadata')
        else:
            _require(optional == (a['size'], a['sha256'], a['storage_path']), 'draft_attachment_metadata')


def _lock(db, binding):
    _require(db.bind.dialect.name == 'postgresql', 'postgresql_required')
    db.execute(text('SELECT pg_advisory_xact_lock(:namespace, :inbound)'),
               {'namespace': 17321984, 'inbound': binding['inbound_id']})


def _receipt(db, binding, intent):
    rows = db.execute(text("SELECT client_id,meta_json FROM audit_log WHERE event_type=:event AND meta_json::jsonb->>'operation_id'=:op"),
                      {'event': EVENT, 'op': intent['operation_id']}).mappings().all()
    pointer = db.execute(text('SELECT raw_storage_path FROM inbound_messages WHERE id=:id'), {'id': binding['inbound_id']}).scalar_one()
    if not rows:
        _require(pointer == binding['source_path'], 'mixed_pointer_without_audit')
        return 'NOT_COMMITTED'
    _require(len(rows) == 1 and rows[0]['client_id'] == binding['client_id'], 'mixed_audit')
    metadata = json.loads(rows[0]['meta_json'])
    _require(all(metadata.get(k) == v for k, v in intent.items()) and pointer == intent['destination_path'], 'mixed_audit_pointer')
    return 'DB_COMMITTED'


def reconcile(session_factory, binding, intent):
    with session_factory() as db:
        _lock(db, binding)
        return _receipt(db, binding, intent)


def relocate_original(db, binding, *, operation_id, actor, reason, scanner, journal, session_factory):
    """Trusted operator entrypoint; returns explicit DB_COMMITTED/NOT_COMMITTED.

    binding is a root-owned probe, not an HTTP request. Root-owned caller pins the
    target DB identity, keeps services stopped, and durably owns the journal.
    Scanner must be configured normal production scanner; injection is for tests.
    """
    _require(not db.new and not db.dirty and not db.deleted and not db.in_transaction(), 'clean_session_required')
    _require(str(uuid.UUID(operation_id)) == operation_id and bool(actor) and bool(reason), 'operator_intent')
    _require(callable(journal) and callable(session_factory), 'durable_journal_required')
    _require(binding.get('date_binding_mode') in ('utc_naive', 'legacy_header_wall_clock'), 'date_binding_mode')
    draft_mode = binding.get('draft_attachment_binding_mode', 'strict')
    _require(draft_mode in ('strict', 'legacy_null_optional_metadata'), 'draft_attachment_binding_mode')
    destination = str(PurePosixPath(binding['current_storage']) / 'imap' / 'legacy-originals' / operation_id / 'original.eml')
    intent = {'operation_id': operation_id, 'inbound_message_id': binding['inbound_id'],
              'draft_id': binding['draft_id'], 'raw_sha256': binding['source_sha256'],
              'source_path_sha256': hashlib.sha256(binding['source_path'].encode()).hexdigest(),
              'destination_path_sha256': hashlib.sha256(destination.encode()).hexdigest(),
              'destination_path': destination, 'actor': actor, 'reason': reason,
              'date_binding_mode': binding['date_binding_mode'],
              'draft_attachment_binding_mode': draft_mode,
              'provenance': 'verified_legacy_storage_copy', 'binding_sha256': fingerprint(binding)}
    prior = journal('intent', intent) or {}
    _lock(db, binding)
    try:
        status = _receipt(db, binding, intent)
        if status == 'DB_COMMITTED':
            # Reconcile first: original full-row pins intentionally changed.
            raw = _source(binding)
            _copy(binding, operation_id, raw, True, verify_only=True)
            db.rollback()
            journal('reconcile', intent)
            return {'state': status, 'operation_id': operation_id, 'replayed': True}
        inbound, draft, attachments, links = _rows(db, binding)
        for value, key in ((inbound, 'inbound_row_sha256'), (draft, 'draft_row_sha256'),
                           (attachments, 'attachment_rows_sha256'), (links, 'draft_links_sha256')):
            _require(fingerprint(value) == binding[key], 'pinned_rows_changed')
        _require(inbound['raw_storage_path'] == binding['source_path'], 'source_pointer')
        raw = _source(binding)
        verdict = scanner.scan(raw)
        _require(getattr(verdict, 'status', None) == 'CLEAN', 'scanner_not_clean')
        _identity(raw, inbound, attachments, links, date_binding_mode=binding['date_binding_mode'],
                  draft_attachment_binding_mode=draft_mode)
        _copy(binding, operation_id, raw, prior.get('prepared') is True)
        journal('prepared', intent)
        _require(_source(binding) == raw, 'source_changed_before_commit')
        _copy(binding, operation_id, raw, True, verify_only=True)
        result = db.execute(text('UPDATE inbound_messages SET raw_storage_path=:new WHERE id=:id AND raw_storage_path=:old'),
                            {'new': destination, 'old': binding['source_path'], 'id': binding['inbound_id']})
        _require(result.rowcount == 1, 'conditional_pointer_failed')
        try:
            audit.log_event_system(db, EVENT, client_id=binding['client_id'], meta_dict=intent)
        except BaseException:
            db.rollback()
            status = reconcile(session_factory, binding, intent)
            journal('reconcile', intent)
            if status == 'DB_COMMITTED':
                return {'state': status, 'operation_id': operation_id, 'replayed': True}
            raise
        journal('db_committed', intent)
        return {'state': 'DB_COMMITTED', 'operation_id': operation_id, 'replayed': False}
    except BaseException:
        db.rollback()
        raise
