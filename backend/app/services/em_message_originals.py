"""Fail-closed reader for already registered, scanned Records originals.

No producer, global hash lookup, new storage root or XML ingestion permission.
Standalone customs-message storage remains unsupported until its provenance is
established. Returned bytes must also match an exact same-record document link.
"""
import base64
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import threading
import xml.etree.ElementTree as ET
import zlib

from fastapi import HTTPException
from sqlalchemy import inspect, text

MAX_BYTES = 8 * 1024 * 1024
MAX_XML_BYTES = 2 * 1024 * 1024
SHA = re.compile(r"[a-fA-F0-9]{64}\Z")
_PDF_SLOTS = threading.BoundedSemaphore(2)
MAX_PNG_BYTES = 4 * 1024 * 1024


def _registered_root():
    # Older deployed copies may not expose the registered document root API.
    # They must import safely and refuse reads, never guess a replacement root.
    from app.core import config
    getter = getattr(config, "get_imap_storage_dir", None)
    if not callable(getter):
        raise HTTPException(503, "original_storage_root_unavailable")
    root = Path(getter())
    if not root.is_absolute():
        raise HTTPException(503, "original_storage_root_unavailable")
    return root


def _clean_registration(db, path, parts, sha, size, client_id):
    catalog = inspect(db.connection())
    schema = catalog.default_schema_name
    required = {"token", "storage_path", "sha256", "size_bytes", "client_id", "scan_status", "work_status"}
    if not catalog.has_table("document_ingests", schema=schema) or not required.issubset({c["name"] for c in catalog.get_columns("document_ingests", schema=schema)}):
        raise HTTPException(503, "original_scan_registry_unavailable")
    # The legacy worker's only published CLEAN original layout. Neither a new
    # filename convention nor an ingestion producer is created by this reader.
    if len(parts) != 4 or parts[0:2] != ["document_pipeline", "CLEAN"] or parts[3] != "original" or not re.fullmatch(r"[a-f0-9]{32}", parts[2]):
        raise HTTPException(404, "message_original_unavailable")
    quote = db.get_bind().dialect.identifier_preparer.quote
    table = (quote(schema) + "." if schema else "") + quote("document_ingests")
    jobs = db.execute(text("SELECT token,storage_path,sha256,size_bytes,client_id,scan_status,work_status FROM " + table + " WHERE storage_path=:path LIMIT 2"), dict(path=str(path))).mappings().all()
    if len(jobs) != 1:
        raise HTTPException(423, "message_original_scan_required")
    job = jobs[0]
    if job["client_id"] != client_id or job["token"] != parts[2]:
        raise HTTPException(404, "message_original_unavailable")
    if job["scan_status"] != "CLEAN" or job["work_status"] != "COMPLETE" or not isinstance(job["sha256"], str) or not SHA.fullmatch(job["sha256"]) or job["sha256"].lower() != sha.lower() or job["size_bytes"] != size:
        raise HTTPException(423, "message_original_scan_required")


def _parts(key):
    if not isinstance(key, str) or not key or len(key) > 1024 or "\\" in key or ":" in key or any(ord(c) < 32 for c in key):
        raise HTTPException(404, "message_original_unavailable")
    parts = key.split("/")
    if key.startswith("/") or any(p in {"", ".", ".."} or p.rstrip(" .") != p for p in parts):
        raise HTTPException(404, "message_original_unavailable")
    return parts


@contextmanager
def _windows_fd(root, parts):
    # Open reparse points themselves, never their targets. Denying DELETE while
    # holding every parent also prevents Windows parent rename/replacement.
    import ctypes
    from ctypes import wintypes
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL

    class Info(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("creation", wintypes.FILETIME), ("access", wintypes.FILETIME),
                    ("write", wintypes.FILETIME), ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
                    ("size_low", wintypes.DWORD), ("links", wintypes.DWORD), ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]

    info_for = kernel.GetFileInformationByHandle
    info_for.argtypes = [wintypes.HANDLE, ctypes.POINTER(Info)]
    info_for.restype = wintypes.BOOL
    handles, fd = [], None
    try:
        path = root
        for index in range(len(parts) + 1):
            directory = index < len(parts)
            if index:
                path = path / parts[index - 1]
            handle = create(str(path), 0x80 if directory else 0x80000000, 1, None, 3,
                            0x00200000 | (0x02000000 if directory else 0x08000000), None)
            if handle == wintypes.HANDLE(-1).value:
                raise OSError("secure_open_failed")
            handles.append(handle)
            info = Info()
            if not info_for(handle, ctypes.byref(info)) or info.attributes & 0x400 or bool(info.attributes & 0x10) != directory:
                raise OSError("reparse_or_type_rejected")
        fd = msvcrt.open_osfhandle(handles[-1], os.O_RDONLY | os.O_BINARY)
        handles.pop()  # The descriptor now owns the native file handle.
        yield fd
    finally:
        if fd is not None:
            os.close(fd)
        for handle in reversed(handles):
            close(handle)


@contextmanager
def _posix_fd(root, parts):
    descriptors = []
    try:
        if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
            raise HTTPException(503, "secure_storage_open_unavailable")
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        current = os.open(root, flags | os.O_DIRECTORY)
        descriptors.append(current)
        for part in parts[:-1]:
            current = os.open(part, flags | os.O_DIRECTORY, dir_fd=current)
            descriptors.append(current)
        final = os.open(parts[-1], flags | getattr(os, "O_NONBLOCK", 0), dir_fd=current)
        descriptors.append(final)
        yield final
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _read_bounded(root, parts, size):
    try:
        with (_windows_fd(root, parts) if os.name == "nt" else _posix_fd(root, parts)) as descriptor:
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode):
                raise HTTPException(404, "message_original_unavailable")
            if before.st_size != size:
                raise HTTPException(409, "message_original_changed")
            chunks, count = [], 0
            while count <= MAX_BYTES:
                chunk = os.read(descriptor, min(64 * 1024, MAX_BYTES + 1 - count))
                if not chunk:
                    break
                chunks.append(chunk)
                count += len(chunk)
            after = os.fstat(descriptor)
            if count != size or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise HTTPException(409, "message_original_changed")
            return b"".join(chunks)
    except OSError:
        raise HTTPException(404, "message_original_unavailable") from None


def _media_type(data):
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if len(data) > MAX_XML_BYTES:
        raise HTTPException(413, "message_xml_size_limit")
    try:
        value = data.decode("utf-8-sig")
        if "\x00" in value or re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", value, re.IGNORECASE):
            raise ValueError("unsafe_xml")
        encoding = re.match(r"\s*<\?xml\s[^?]*encoding\s*=\s*['\"]([^'\"]+)", value, re.IGNORECASE)
        if encoding and encoding.group(1).lower() not in {"utf-8", "utf8"}:
            raise ValueError("unsupported_encoding")
        ET.fromstring(value)
    except (ValueError, UnicodeError, ET.ParseError):
        raise HTTPException(415, "message_original_type_unsupported") from None
    return "application/xml"


def read_original(db, client_id, actor_id, record_id, message_id):
    row = db.execute(text("""SELECT m.storage_key, m.raw_hash
        FROM customs_messages m JOIN records r ON r.id=m.record_id
        WHERE r.id=:rid AND r.client_id=:cid AND r.record_type='EX'
          AND m.id=:mid AND m.record_id=:rid AND m.client_id=:cid"""),
        dict(rid=record_id, cid=client_id, mid=message_id)).mappings().first()
    if not row or not isinstance(row["raw_hash"], str) or not SHA.fullmatch(row["raw_hash"]):
        raise HTTPException(404, "message_original_unavailable")
    key, sha = row["storage_key"], row["raw_hash"]
    parts = _parts(key)
    documents = db.execute(text("""SELECT d.id, d.sha256, d.size_bytes
        FROM record_documents rd JOIN documents d ON d.id=rd.document_id
        WHERE rd.record_id=:rid AND d.client_id=:cid AND d.storage_key=:key
          AND lower(d.sha256)=lower(:sha) LIMIT 2"""), dict(rid=record_id, cid=client_id, key=key, sha=sha)).mappings().all()
    if len(documents) != 1:
        raise HTTPException(404, "message_original_unavailable")
    doc = documents[0]
    if not isinstance(doc["sha256"], str) or not SHA.fullmatch(doc["sha256"]):
        raise HTTPException(404, "message_original_unavailable")
    size = doc["size_bytes"]
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise HTTPException(404, "message_original_unavailable")
    if size > MAX_BYTES:
        raise HTTPException(413, "message_original_size_limit")
    root = _registered_root()
    path = root.joinpath(*parts)
    _clean_registration(db, path, parts, sha, size, client_id)
    checked = _read_bounded(root, parts, size)
    if len(checked) != size or hashlib.sha256(checked).hexdigest().lower() != sha.lower():
        raise HTTPException(409, "message_original_changed")
    media_type = _media_type(checked)
    return dict(client_id=client_id, actor_user_id=actor_id, record_id=record_id, message_id=message_id,
                sha256=sha.lower(), size_bytes=size, media_type=media_type, content_base64=base64.b64encode(checked).decode("ascii"))


def _pdf_page(data, number):
    if not _PDF_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "pdf_renderer_busy")
    try:
        try:
            process = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).with_name("em_message_pdf_worker.py")), str(number)],
                                     input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, check=False,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
        except subprocess.TimeoutExpired:
            raise HTTPException(504, "pdf_render_timeout") from None
        except OSError:
            raise HTTPException(503, "pdf_renderer_unavailable") from None
        if process.returncode != 0:
            raise HTTPException(415, "pdf_render_failed")
        if len(process.stdout) > 6 * 1024 * 1024:
            raise HTTPException(413, "pdf_page_image_size_limit")
        try:
            import json
            value = json.loads(process.stdout)
            if isinstance(value, dict) and set(value) == {"status", "detail"} and type(value["status"]) is int and value["status"] in {404, 413, 415, 503} and isinstance(value["detail"], str) and re.fullmatch(r"pdf_[a-z_]+", value["detail"]):
                raise HTTPException(value["status"], value["detail"])
            if not isinstance(value, dict) or set(value) != {"page_number", "page_count", "image_sha256", "image_base64"} or type(value["page_number"]) is not int or value["page_number"] != number or type(value["page_count"]) is not int or not number <= value["page_count"] <= 200 or not isinstance(value["image_sha256"], str) or not SHA.fullmatch(value["image_sha256"]) or not isinstance(value["image_base64"], str) or len(value["image_base64"]) > ((MAX_PNG_BYTES + 2) // 3) * 4:
                raise ValueError("invalid_worker_receipt")
            png = base64.b64decode(value["image_base64"], validate=True)
            if len(png) > MAX_PNG_BYTES:
                raise HTTPException(413, "pdf_page_image_size_limit")
            if len(png) < 45 or png[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" or png[-12:] != b"\x00\x00\x00\x00IEND\xaeB`\x82" or zlib.crc32(png[12:29]) & 0xffffffff != struct.unpack(">I", png[29:33])[0]:
                raise ValueError("invalid_png")
            width, height = struct.unpack(">II", png[16:24])
            if not 1 <= width <= 4096 or not 1 <= height <= 4096 or width * height > 8_000_000:
                raise HTTPException(413, "pdf_page_dimensions_limit")
            if hashlib.sha256(png).hexdigest() != value["image_sha256"].lower():
                raise ValueError("invalid_png_digest")
            return {**value, "image_sha256": value["image_sha256"].lower(), "image_size_bytes": len(png), "media_type": "image/png"}
        except (ValueError, TypeError, KeyError):
            raise HTTPException(502, "pdf_renderer_receipt_invalid") from None
    finally:
        _PDF_SLOTS.release()


def read_pdf_page(db, client_id, actor_id, record_id, message_id, page_number):
    original = read_original(db, client_id, actor_id, record_id, message_id)
    if original["media_type"] != "application/pdf":
        raise HTTPException(415, "pdf_original_required")
    page = _pdf_page(base64.b64decode(original["content_base64"], validate=True), page_number)
    return {**{key: original[key] for key in ("client_id", "actor_user_id", "record_id", "message_id", "sha256", "size_bytes")}, **page}
