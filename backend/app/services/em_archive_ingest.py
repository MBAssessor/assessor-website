"""Explicit, audited archive registration; never discovers or imports transport files.

The caller is a trusted operator/API boundary, not a public upload endpoint. A
source identity is an operator assertion, NOT proof of customs/legal provenance
(TODO: bind the real upstream producer). This module performs no OCR or sends.
It owns the registration transaction and commits only through the audit logger.
Failed/ambiguous attempts retain private unreferenced files for recovery.
"""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import inspect, text

from app.services.audit import log_event
from app.services.document_scanner import configured_scanner
from app.services import em_message_originals as original_reader
from app.services.em_message_originals import _media_type, _read_bounded, MAX_BYTES, read_original

SOURCE = "em_archive_original"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


@contextmanager
def _directory(root, parts):
    """Hold all ancestors against replacement; create only confined children."""
    root = Path(root)
    if root != original_reader._registered_root():
        raise HTTPException(503, "archive_storage_root_mismatch")
    if not root.is_absolute() or ".." in root.parts or not root.is_dir():
        raise HTTPException(503, "archive_storage_root_unavailable")
    descriptors, handles = [], []
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            create = kernel.CreateFileW
            create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
            create.restype = wintypes.HANDLE
            close = kernel.CloseHandle
            close.argtypes = [wintypes.HANDLE]
            close.restype = wintypes.BOOL
            info = kernel.GetFileAttributesW
            info.argtypes = [wintypes.LPCWSTR]
            info.restype = wintypes.DWORD
            current = Path(root.anchor)
            for index, part in enumerate([*root.parts[1:], *parts]):
                current /= part
                if index >= len(root.parts) - 1:
                    try:
                        current.mkdir(mode=0o700)
                    except FileExistsError:
                        pass
                handle = create(str(current), 0x80, 3, None, 3, 0x02200000, None)
                if handle == wintypes.HANDLE(-1).value:
                    raise OSError("archive_directory_open_failed")
                handles.append(handle)
                attributes = info(str(current))
                if attributes == 0xffffffff or attributes & 0x400 or not attributes & 0x10:
                    raise OSError("archive_reparse_directory")
            yield current, None
        elif os.name == "posix" and hasattr(os, "O_NOFOLLOW") and os.open in os.supports_dir_fd:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
            current_fd = os.open(root.anchor, flags)
            descriptors.append(current_fd)
            for index, part in enumerate([*root.parts[1:], *parts]):
                if index >= len(root.parts) - 1:
                    try:
                        os.mkdir(part, 0o700, dir_fd=current_fd)
                        os.fsync(current_fd)
                    except FileExistsError:
                        pass
                current_fd = os.open(part, flags, dir_fd=current_fd)
                descriptors.append(current_fd)
            yield root.joinpath(*parts), current_fd
        else:
            raise HTTPException(503, "archive_secure_storage_unavailable")
    except OSError:
        raise HTTPException(503, "archive_secure_storage_unavailable") from None
    finally:
        for fd in reversed(descriptors):
            os.close(fd)
        for handle in reversed(handles):
            close(handle)


def _store(root, stage, token, data):
    parts = ["document_pipeline", stage, token]
    with _directory(root, parts) as (directory, parent_fd):
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open("original" if parent_fd is not None else directory / "original", flags, 0o600,
                         **({"dir_fd": parent_fd} if parent_fd is not None else {}))
        except FileExistsError:
            fd = None
        if fd is not None:
            with os.fdopen(fd, "wb") as output:
                if not stat.S_ISREG(os.fstat(output.fileno()).st_mode):
                    raise HTTPException(503, "archive_secure_storage_unavailable")
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            if parent_fd is not None:
                os.fsync(parent_fd)
        if _read_bounded(root, [*parts, "original"], len(data)) != data:
            raise HTTPException(409, "archive_retained_original_conflict")
    return root.joinpath(*parts, "original")


def _registry_ready(db):
    catalog = inspect(db.connection())
    required = {"id", "token", "source", "client_id", "actor_user_id", "doc_type", "filename", "mime", "storage_path", "sha256", "size_bytes", "scan_status", "work_status", "scanner_version", "extraction", "upload_options", "created_at", "updated_at"}
    if not catalog.has_table("document_ingests") or not required <= {c["name"] for c in catalog.get_columns("document_ingests")}:
        raise HTTPException(503, "original_scan_registry_unavailable")


def register_archive_original(db, *, actor_id, record_id, direction, message_type,
                              source_identity, filename, data, root, request=None, scanner=None,
                              _verified_source_receipt=None, _verified_source_callback=None):
    """Trusted explicit invocation. No caller-supplied role/client/status accepted.

    Use a dedicated Session without pending writes. Success commits this one
    operation; any failure rolls its DB changes back. Existing private files are
    never deleted on failure because commit acknowledgement may be ambiguous.
    """
    if db.in_transaction() or db.new or db.dirty or db.deleted:
        raise HTTPException(409, "archive_clean_session_required")
    if (_verified_source_receipt is None) != (_verified_source_callback is None) or (_verified_source_callback is not None and not callable(_verified_source_callback)):
        raise HTTPException(422, "archive_source_verification_required")
    if not isinstance(actor_id, int) or isinstance(actor_id, bool) or actor_id <= 0 or not isinstance(record_id, int) or isinstance(record_id, bool) or record_id <= 0:
        raise HTTPException(422, "archive_identity_invalid")
    if direction not in {"incoming", "outgoing"} or not isinstance(message_type, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", message_type):
        raise HTTPException(422, "archive_metadata_invalid")
    if not isinstance(source_identity, str) or not 3 <= len(source_identity) <= 500 or any(ord(c) < 32 for c in source_identity):
        raise HTTPException(422, "archive_source_identity_invalid")
    if not isinstance(filename, str) or not 1 <= len(filename) <= 255 or any(c in filename for c in "\\/:\x00\r\n") or filename in {".", ".."}:
        raise HTTPException(422, "archive_filename_invalid")
    if not isinstance(data, bytes) or not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "message_original_size_limit")
    media = _media_type(data)
    if Path(filename).suffix.lower() != (".pdf" if media == "application/pdf" else ".xml"):
        raise HTTPException(415, "archive_filename_type_mismatch")
    root = Path(root)
    if root != original_reader._registered_root():
        raise HTTPException(503, "archive_storage_root_mismatch")
    sha = hashlib.sha256(data).hexdigest()
    identity_sha = hashlib.sha256(source_identity.encode("utf-8")).hexdigest()
    try:
        # Role and tenant come from current persisted identity, never payload.
        actor = db.execute(text("SELECT u.client_id,u.is_active,r.name FROM users u JOIN roles r ON r.id=u.role_id WHERE u.id=:uid"), {"uid": actor_id}).mappings().first()
        if not actor or not actor["is_active"] or actor["name"] not in {"admin", "manager"}:
            raise HTTPException(403, "staff_session_required")
        cid = actor["client_id"]
        postgres = db.get_bind().dialect.name == "postgresql"
        token = hashlib.sha256(_canonical([SOURCE, cid, identity_sha]).encode()).hexdigest()[:32]
        if postgres:
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(bytes.fromhex(token[:16]), "big", signed=True)})
        record = db.execute(text("SELECT id FROM records WHERE id=:rid AND client_id=:cid AND record_type='EX'" + (" FOR UPDATE" if postgres else "")), {"rid": record_id, "cid": cid}).first()
        if not record:
            raise HTTPException(404, "record_not_found")
        if _verified_source_callback is not None:
            current_source = _verified_source_callback(db, cid, record_id)
            if current_source != _verified_source_receipt or current_source.get("source_kind") != "transport_copy" or current_source.get("environment") != "TEST":
                raise HTTPException(409, "archive_transport_source_changed")
        _registry_ready(db)
        receipt = {"version": 1, "record_id": record_id, "client_id": cid, "direction": direction,
                   "message_type": message_type, "filename": filename, "media_type": media,
                   "source_identity_sha256": identity_sha, "sha256": sha, "size_bytes": len(data),
                   "provenance": "operator_asserted_upstream_proof_TODO"}
        if _verified_source_receipt is not None:
            receipt["provenance"] = "verified_stored_transport_copy_TEST"
            receipt["verified_source"] = _verified_source_receipt
        digest = hashlib.sha256(_canonical(receipt).encode()).hexdigest()
        options = {"archive_registration": receipt, "request_sha256": digest}
        old = db.execute(text("SELECT id,source,client_id,upload_options,extraction FROM document_ingests WHERE token=:token"), {"token": token}).mappings().first()
        if old:
            old_options = json.loads(old["upload_options"]) if isinstance(old["upload_options"], str) else old["upload_options"]
            result = json.loads(old["extraction"]) if isinstance(old["extraction"], str) else old["extraction"]
            if old["source"] != SOURCE or old["client_id"] != cid or old_options != options or not isinstance(result, dict):
                raise HTTPException(409, "archive_source_identity_conflict")
            mid = result.get("message_id")
            if not isinstance(mid, int) or isinstance(mid, bool):
                raise HTTPException(409, "archive_registration_incomplete")
            expected = {"record_id": record_id, "sha256": sha, "size_bytes": len(data),
                        "media_type": media, "token": token, "provenance": receipt["provenance"]}
            if any(result.get(k) != v for k, v in expected.items()):
                raise HTTPException(409, "archive_registration_incomplete")
            checked = read_original(db, cid, actor_id, record_id, mid)
            if checked["sha256"] != sha or checked["size_bytes"] != len(data):
                raise HTTPException(409, "archive_source_identity_conflict")
            db.rollback()  # Read-only retry, release transaction/advisory lock.
            return {**result, "replayed": True}
        _store(root, "TEMP", token, data)
        verdict = (scanner or configured_scanner()).scan(data)
        if verdict.status != "CLEAN" or not verdict.version or verdict.error:
            raise HTTPException(423, "message_original_scan_required")
        # Read the exact retained source again after antivirus; do not publish a
        # changed or replaced original even if the in-memory scan was CLEAN.
        if _read_bounded(root, ["document_pipeline", "TEMP", token, "original"], len(data)) != data:
            raise HTTPException(409, "message_original_changed")
        if _verified_source_callback is not None and _verified_source_callback(db, cid, record_id) != _verified_source_receipt:
            raise HTTPException(409, "archive_transport_source_changed")
        clean = _store(root, "CLEAN", token, data)
        key = clean.relative_to(root).as_posix()
        now = datetime.utcnow()
        params = {"cid": cid, "uid": actor_id, "rid": record_id, "filename": filename, "mime": media, "size": len(data), "sha": sha, "key": key, "source": SOURCE, "now": now}
        did = db.execute(text("INSERT INTO documents(client_id,filename_original,mime,size_bytes,sha256,storage_key,source,uploaded_by_user_id,uploaded_at) VALUES(:cid,:filename,:mime,:size,:sha,:key,:source,:uid,:now) RETURNING id"), params).scalar_one()
        db.execute(text("INSERT INTO record_documents(record_id,document_id,link_type,linked_at) VALUES(:rid,:did,'archive_original',:now)"), {**params, "did": did})
        summary = _canonical({"original_source": "operator_supplied", "provenance": receipt["provenance"],
                              "source_identity_sha256": identity_sha})
        if _verified_source_receipt is not None:
            summary = _canonical({"original_source": "transport_copy", "provenance": receipt["provenance"],
                                  "source_identity_sha256": identity_sha, "verified_source": _verified_source_receipt})
        summary_bind = "CAST(:summary AS JSONB)" if postgres else ":summary"
        mid = db.execute(text("INSERT INTO customs_messages(record_id,client_id,direction,message_type,storage_key,raw_hash,created_at,summary_json) VALUES(:rid,:cid,:direction,:message_type,:key,:sha,:now," + summary_bind + ") RETURNING id"), {**params, "direction": direction, "message_type": message_type, "summary": summary}).scalar_one()
        result = {"record_id": record_id, "document_id": did, "message_id": mid, "sha256": sha, "size_bytes": len(data), "media_type": media, "token": token, "provenance": receipt["provenance"]}
        value = "CAST(:options AS JSON)" if postgres else ":options"
        extraction = "CAST(:extraction AS JSON)" if postgres else ":extraction"
        db.execute(text("INSERT INTO document_ingests(token,source,client_id,actor_user_id,doc_type,filename,mime,storage_path,sha256,size_bytes,scan_status,work_status,scanner_version,upload_options,extraction,created_at,updated_at) VALUES(:token,:source,:cid,:uid,'other',:filename,:mime,:path,:sha,:size,'CLEAN','COMPLETE',:scanner," + value + "," + extraction + ",:now,:now)"), {**params, "token": token, "path": str(clean), "scanner": verdict.version[:255], "options": _canonical(options), "extraction": _canonical(result)})
        request = request or SimpleNamespace(client=None, headers={})
        log_event(db, "em_journal.archive_message.original.registered", cid, actor_id, request,
                  {"record_id": record_id, "message_id": mid, "document_id": did, "sha256": sha,
                   "source_identity_sha256": identity_sha, "provenance": receipt["provenance"]})
        return {**result, "replayed": False}
    except BaseException:
        db.rollback()
        raise
