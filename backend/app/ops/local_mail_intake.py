"""Explicit one-test-mail capture. Never starts the broad production poller.

Remote operations are TLS LOGIN, read-only SELECT (EXAMINE), UID SEARCH,
BODY.PEEK FETCH, response metadata and LOGOUT. Offline EML replay is separate.
Only the named private PG13 test schema may receive the original bytes.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from email import message_from_bytes
from email.header import decode_header, make_header
from email.utils import getaddresses
from hashlib import sha256
import imaplib
import json
import os
from pathlib import Path
import re
import ssl
import stat
from typing import Callable


class LocalMailError(ValueError):
    """Safe constant error codes only; do not include server/auth responses."""


@dataclass(frozen=True)
class RejectedIntake:
    reason: str
    raw_sha256: str
    replayed: bool


@dataclass(frozen=True)
class ImapConfig:
    host: str
    username: str
    password: str = field(repr=False)
    port: int = 993
    mailbox: str = 'INBOX'
    timeout_seconds: int = 15

    def __post_init__(self):
        if (not isinstance(self.host, str) or not self.host or '\n' in self.host or '\r' in self.host
                or not isinstance(self.username, str) or not self.username
                or not isinstance(self.password, str) or not self.password
                or type(self.port) is not int or not 1 <= self.port <= 65535
                or type(self.timeout_seconds) is not int or not 1 <= self.timeout_seconds <= 60
                or not isinstance(self.mailbox, str) or not re.fullmatch(r'[A-Za-z0-9_./ -]{1,120}', self.mailbox)):
            raise LocalMailError('invalid_local_imap_config')


@dataclass(frozen=True)
class MailFilter:
    sender: str
    subject_prefix: str

    def __post_init__(self):
        if (not isinstance(self.sender, str)
                or not re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+', self.sender)
                or not isinstance(self.subject_prefix, str)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{11,99}', self.subject_prefix)
                or self.subject_prefix != self.subject_prefix.strip()):
            raise LocalMailError('invalid_test_mail_filter')


def _scope(config, filters):
    value = {'host': config.host.lower(), 'port': config.port,
             'username': config.username, 'mailbox': config.mailbox,
             'sender': filters.sender.lower(), 'subject_prefix': filters.subject_prefix}
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _integer(value):
    if not isinstance(value, bytes) or not re.fullmatch(rb'[1-9][0-9]{0,9}', value):
        raise LocalMailError('invalid_imap_epoch_metadata')
    result = int(value)
    if result > 2**32 - 1:
        raise LocalMailError('invalid_imap_epoch_metadata')
    return result


def _metadata(imap, key):
    _, data = imap.response(key)
    if not isinstance(data, (list, tuple)) or len(data) != 1:
        raise LocalMailError('missing_imap_epoch_metadata')
    return _integer(data[0])


@contextmanager
def _connection(config):
    imap = None
    try:
        # default_context requires a valid chain and hostname. No plaintext,
        # certificate bypass, STARTTLS fallback or arbitrary protocol commands.
        imap = imaplib.IMAP4_SSL(config.host, config.port,
                                ssl_context=ssl.create_default_context(),
                                timeout=config.timeout_seconds)
        if imap.login(config.username, config.password)[0] != 'OK':
            raise LocalMailError('imap_authentication_failed')
        if imap.select(config.mailbox, readonly=True)[0] != 'OK':
            raise LocalMailError('imap_readonly_selection_failed')
        yield imap
    except LocalMailError:
        raise
    except Exception:
        # imaplib errors may contain server strings. Do not expose them.
        raise LocalMailError('local_imap_capture_failed') from None
    finally:
        if imap is not None:
            try:
                imap.logout()  # Never CLOSE: CLOSE can expunge deleted mail.
            except Exception:
                pass


@contextmanager
def _state_lock(state_path):
    path = Path(state_path)
    if not path.is_absolute() or path.is_symlink():
        raise LocalMailError('invalid_local_state_path')
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + '.lock')
    if os.name == 'posix':
        import fcntl
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except OSError:
            raise LocalMailError('invalid_local_lock_file') from None
        acquired = False
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise LocalMailError('invalid_local_lock_file')
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LocalMailError('local_intake_busy') from None
            acquired = True
            yield path
        finally:
            if acquired:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)
        # Keep the inode in place: unlinking a flock file permits a competing
        # opener to lock a different inode. Kernel release handles process death.
        return
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    except FileExistsError:
        raise LocalMailError('local_intake_busy_or_recovery_required') from None
    try:
        os.write(descriptor, b'local-mail-intake-exclusive-v1\n')
        os.fsync(descriptor)
        yield path
    finally:
        os.close(descriptor)
        lock.unlink()


def _atomic_state(path, state):
    from uuid import uuid4
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    data = json.dumps(state, sort_keys=True, separators=(',', ':')).encode()
    descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        with os.fdopen(descriptor, 'wb') as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())
        if path.is_symlink():
            raise LocalMailError('invalid_local_state_path')
        os.replace(temporary, path)
        if os.name == 'posix':
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if temporary.exists():
            temporary.unlink()


def _read_state(path, config, filters):
    try:
        if path.is_symlink() or path.stat().st_size > 4096:
            raise LocalMailError('invalid_local_baseline')
        state = json.loads(path.read_bytes())
    except (OSError, ValueError):
        raise LocalMailError('local_baseline_required') from None
    if (not isinstance(state, dict) or set(state) != {'version', 'scope_sha256', 'uidvalidity', 'baseline_uidnext', 'last_uid'}
            or type(state.get('version')) is not int or state.get('version') != 1 or state.get('scope_sha256') != _scope(config, filters)
            or any(type(state.get(key)) is not int for key in ('uidvalidity', 'baseline_uidnext', 'last_uid'))
            or not 1 <= state['uidvalidity'] <= 2**32-1
            or not 1 <= state['baseline_uidnext'] <= 2**32-1
            or not state['baseline_uidnext']-1 <= state['last_uid'] <= 2**32-1):
        raise LocalMailError('local_baseline_scope_changed')
    return state


def establish_baseline(config: ImapConfig, state_path, filters: MailFilter):
    """Establish before sending the new test mail; never resets an old epoch."""
    with _state_lock(state_path) as path:
        if path.exists():
            raise LocalMailError('local_baseline_already_exists')
        with _connection(config) as imap:
            validity, uidnext = _metadata(imap, 'UIDVALIDITY'), _metadata(imap, 'UIDNEXT')
        state = {'version': 1, 'scope_sha256': _scope(config, filters),
                 'uidvalidity': validity, 'baseline_uidnext': uidnext, 'last_uid': uidnext-1}
        _atomic_state(path, state)
        return dict(state)


def _matches(raw, filters):
    msg = message_from_bytes(raw)
    addresses = getaddresses(msg.get_all('From', []))
    if len(addresses) != 1 or addresses[0][1].lower() != filters.sender.lower():
        return False
    try:
        subject = str(make_header(decode_header(msg.get('Subject', ''))))
    except (LookupError, UnicodeError, ValueError):
        return False
    # A real reply retains the exact test marker after bounded mail-client
    # reply prefixes. Do not accept a marker buried in arbitrary subject text.
    subject = re.sub(r'^(?:(?:re|aw|sv|ats):[ \t]*){1,5}', '', subject, flags=re.IGNORECASE)
    return subject.startswith(filters.subject_prefix)


def _fetch(imap, uid, section, maximum):
    status, data = imap.uid('FETCH', str(uid), f'(BODY.PEEK[{section}]<0.{maximum+1}>)')
    if status != 'OK' or not isinstance(data, (list, tuple)):
        raise LocalMailError('local_mail_fetch_failed')
    parts = [part for part in data if isinstance(part, tuple) and len(part) == 2]
    if (len(parts) != 1 or not isinstance(parts[0][0], bytes)
            or not re.search(rb'\bUID '+str(uid).encode()+rb'\b', parts[0][0], flags=re.I)):
        raise LocalMailError('local_mail_fetch_uid_mismatch')
    chunks = [parts[0][1]]
    if isinstance(chunks[0], bytes) and len(chunks[0]) > maximum:
        raise LocalMailError('message_size_limit_manual_full_original_required' if not section else 'header_size_limit_manual_review_required')
    if not isinstance(chunks[0], bytes) or not chunks[0]:
        raise LocalMailError('local_mail_size_or_fetch_invalid')
    return chunks[0]


def _capture_new(config, state_path, filters, consume: Callable[[bytes, str], bool], *, batch_limit=5):
    if type(batch_limit) is not int or not 1 <= batch_limit <= 20:
        raise LocalMailError('invalid_local_batch_limit')
    result = {'matched': 0, 'ingested': 0, 'duplicate': 0, 'rejected': 0, 'ignored': 0, 'remaining': 0}
    with _state_lock(state_path) as path:
        state = _read_state(path, config, filters)
        with _connection(config) as imap:
            if _metadata(imap, 'UIDVALIDITY') != state['uidvalidity']:
                raise LocalMailError('uidvalidity_changed_new_baseline_required')
            if state['last_uid'] == 2**32-1:
                return result
            start = max(state['baseline_uidnext'], state['last_uid']+1)
            criteria = f'UID {start}:* FROM "{filters.sender}" SUBJECT "{filters.subject_prefix}"'
            status, data = imap.uid('SEARCH', None, criteria)
            if status != 'OK' or not isinstance(data, (list, tuple)) or len(data) != 1 or not isinstance(data[0], bytes) or len(data[0]) > 12000:
                raise LocalMailError('local_uid_search_failed')
            tokens = data[0].split() if data[0] else []
            if len(tokens) > 1000:
                raise LocalMailError('local_uid_search_too_broad')
            uids = sorted({_integer(token) for token in tokens if token})
            uids = [uid for uid in uids if uid >= start]
            result['remaining'] = max(0, len(uids)-batch_limit)
            for uid in uids[:batch_limit]:
                headers = _fetch(imap, uid, 'HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)', 65536)
                if not _matches(headers, filters):
                    result['ignored'] += 1
                else:
                    raw = _fetch(imap, uid, '', 40*1024*1024)
                    if not _matches(raw, filters):
                        raise LocalMailError('mail_headers_changed_during_capture')
                    identity = f"imap-local:{state['scope_sha256']}:v{state['uidvalidity']}:u{uid}"
                    changed = consume(raw, identity)
                    if not isinstance(changed, RejectedIntake) and type(changed) is not bool:
                        raise LocalMailError('invalid_local_ingest_receipt')
                    result['matched'] += 1
                    result['rejected' if isinstance(changed, RejectedIntake) else 'ingested' if changed else 'duplicate'] += 1
                # Commit a cursor only after the actual durable intake receipt.
                # If state update fails after DB COMMIT, retry uses its dedup.
                state['last_uid'] = uid
                _atomic_state(path, state)
    return result


def _guard_database(db, expected_schema):
    from sqlalchemy import text
    if not isinstance(expected_schema, str) or not re.fullmatch(r'test_mail_ai_[a-z0-9_]{1,70}', expected_schema):
        raise LocalMailError('private_mail_test_schema_required')
    bind = db.get_bind()
    url = bind.engine.url if hasattr(bind, 'engine') else bind.url
    query_host = url.query.get('host')
    if (bind.dialect.name != 'postgresql' or url.database != 'postgres'
            or url.host not in (None, '', 'localhost', '127.0.0.1', '::1')
            or (query_host is not None and (not isinstance(query_host, str) or not query_host.startswith('/') or ',' in query_host))):
        raise LocalMailError('private_local_pg13_required')
    row = db.execute(text("SELECT current_schema(),current_setting('server_version_num'),inet_server_addr()::text")).one()
    if row[0] != expected_schema or not 130000 <= int(row[1]) < 140000 or row[2] not in (None, '127.0.0.1', '::1'):
        raise LocalMailError('private_local_pg13_required')


def _immutable_rejected_file(path, data, root):
    """Publish complete bytes without replacing an existing evidence file."""
    from uuid import uuid4
    from app.services.document_pipeline import sync_storage_path
    def verify():
        if path.is_symlink():
            raise LocalMailError('rejected_original_path_invalid')
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
        with os.fdopen(descriptor, 'rb') as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_size != len(data)
                    or (os.name == 'posix' and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600))
                    or sha256(source.read(len(data)+1)).digest() != sha256(data).digest()):
                raise LocalMailError('rejected_original_changed')
    if not path.exists():
        temporary = path.with_name(path.name+'.'+uuid4().hex+'.tmp')
        descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as destination:
                destination.write(data)
                destination.flush()
                os.fsync(destination.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            if temporary.exists():
                temporary.unlink()
    verify()
    sync_storage_path(path, root=root)


def _reject_original(db, service, raw, identity, reason):
    from sqlalchemy import select, cast, func
    from sqlalchemy.dialects.postgresql import JSONB
    from app.models.audit_log import AuditLog
    from app.services.imap_pipeline_recovery import provider_lock
    from app.services.audit import log_event_system
    if reason not in {'unsupported_file_type', 'file_size_limit', 'attachment_count_limit', 'message_size_limit'}:
        raise LocalMailError('invalid_terminal_rejection_reason')
    root = Path(service.storage_root).resolve()
    if not root.is_dir():
        raise LocalMailError('storage_root_not_initialized')
    digest = sha256(raw).hexdigest()
    with provider_lock(db, identity):
        folder = root/'local_intake_rejected'/sha256(identity.encode()).hexdigest()
        for current in (folder.parent, folder):
            if current.is_symlink():
                raise LocalMailError('rejected_original_path_invalid')
            current.mkdir(exist_ok=True, mode=0o700)
            if os.name == 'posix':
                info = current.stat()
                if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                    raise LocalMailError('rejected_original_path_invalid')
        original = folder/'UNVERIFIED-original.eml'
        manifest = {'version': 1, 'provider_message_id': identity, 'raw_sha256': digest,
                    'bytes': len(raw), 'reason': reason, 'scan_status': 'UNSCANNED',
                    'accepted': False, 'original': original.name}
        _immutable_rejected_file(original, raw, root)
        _immutable_rejected_file(folder/'manifest.json', json.dumps(manifest,sort_keys=True,separators=(',', ':')).encode(), root)
        if db.get_bind().dialect.name == 'postgresql':
            key = cast(AuditLog.meta_json, JSONB)['provider_message_id'].astext
        else:
            key = func.json_extract(AuditLog.meta_json, '$.provider_message_id')
        receipts = list(db.scalars(select(AuditLog.meta_json).where(
            AuditLog.event_type == 'local.mail_intake.rejected', key == identity).limit(2)))
        expected = {'provider_message_id': identity, 'raw_sha256': digest, 'reason': reason,
                    'bytes': len(raw), 'storage_path': str(original), 'scan_status': 'UNSCANNED',
                    'accepted': False}
        if receipts:
            try:
                receipt = json.loads(receipts[0])
                valid = len(receipts) == 1 and isinstance(receipt, dict) and {
                    key: value for key, value in receipt.items() if not key.startswith('_audit_')} == expected
            except (ValueError, TypeError):
                valid = False
            if not valid:
                raise LocalMailError('rejected_receipt_changed')
            return RejectedIntake(reason, digest, True)
        log_event_system(db, event_type='local.mail_intake.rejected', meta_dict=expected)
        db.commit()
        return RejectedIntake(reason, digest, False)


def _ingest_original(db, service, raw, identity):
    from app.services import document_pipeline as pipeline
    from app.services.imap_pipeline_recovery import provider_lock, ingest_message
    if not raw:
        raise LocalMailError('empty_original_message')
    msg = message_from_bytes(raw)
    parts = list(service._iter_attachments(msg))
    try:
        reason = 'message_size_limit' if len(raw) > pipeline.MAX_MESSAGE_BYTES else 'attachment_count_limit' if len(parts) > pipeline.MAX_ATTACHMENTS else None
        if reason is None:
            for part in parts:
                from app.services.mime_attachment_filename import attachment_filename
                filename = attachment_filename(part)
                payload = part.get_payload(decode=True) or b''
                if Path(filename).suffix.lower() not in pipeline.ALLOWED_EXTENSIONS:
                    reason = 'unsupported_file_type'
                    break
                if not payload or len(payload) > pipeline.MAX_FILE_BYTES:
                    reason = 'file_size_limit'
                    break
        if reason is not None:
            return _reject_original(db, service, raw, identity, reason)
        with provider_lock(db, identity):
            changed = ingest_message(db, service, msg, raw, parts, identity)
        db.commit()
        return changed
    except Exception:
        db.rollback()
        raise


def ingest_new(db, service, config: ImapConfig, state_path, filters: MailFilter, *, expected_schema, batch_limit=5):
    """Only this adapter's real ingest receipt advances its private cursor."""
    _guard_database(db, expected_schema)
    return _capture_new(config, state_path, filters,
                        lambda raw, identity: _ingest_original(db, service, raw, identity), batch_limit=batch_limit)


def replay_eml(db, service, eml_path, *, expected_schema):
    """Offline original MIME replay; never described as live mailbox receipt."""
    _guard_database(db, expected_schema)
    path = Path(eml_path)
    if not path.is_absolute() or path.suffix.lower() != '.eml' or path.is_symlink():
        raise LocalMailError('invalid_original_eml_path')
    if path.stat().st_size > 40*1024*1024:
        raise LocalMailError('message_size_limit_manual_full_original_required')
    with path.open('rb') as source:
        raw = source.read(40*1024*1024+1)
    if len(raw) > 40*1024*1024:
        raise LocalMailError('message_size_limit_manual_full_original_required')
    receipt = _ingest_original(db, service, raw, 'local-eml:'+sha256(raw).hexdigest())
    result = {'mode': 'offline_eml_replay', 'changed': receipt if type(receipt) is bool else False,
              'raw_sha256': sha256(raw).hexdigest(), 'rejected': isinstance(receipt, RejectedIntake)}
    if isinstance(receipt, RejectedIntake):
        result['reason'] = receipt.reason
    return result
