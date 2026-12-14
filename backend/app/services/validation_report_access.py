"""Proposed TEST validation-report access. No transport, grants or worker mutation."""
import hashlib
import os
from pathlib import Path
import re
import stat
import xml.etree.ElementTree as ET

from fastapi import HTTPException
from sqlalchemy import select
from app.models.document_ingest import DocumentIngest
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.core.config import get_imap_storage_dir
from app.core.client_resource_access import can_access_client

MAX_REPORT_BYTES = 1024 * 1024
MAX_REPORTS = 30
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_ERRORS = 1000


def _fail(code):
    raise ValueError(code)


def _verified_content(doc, job):
    """Open each directory with NOFOLLOW/dir_fd, then hash the same bounded bytes.

    Linux runtime required. Unsupported platforms fail before opening a report.
    Mirrors existing document_pipeline CLEAN/token/original and digest contract,
    with an additional tenant/order/document binding and smaller report limits.
    """
    if not (hasattr(os, 'O_NOFOLLOW') and hasattr(os, 'O_DIRECTORY')
            and os.open in os.supports_dir_fd):
        _fail('report_reader_platform_unqualified')
    if (job is None or job.scan_status != 'CLEAN' or job.client_id != doc.client_id
            or job.order_id != doc.order_id or job.order_document_id != doc.id
            or job.sha256 != doc.sha256 or job.size_bytes != doc.size
            or not re.fullmatch(r'[0-9a-f]{32}', job.token or '')
            or not re.fullmatch(r'[0-9a-f]{64}', doc.sha256 or '')
            or not isinstance(doc.size, int) or not 0 < doc.size <= MAX_REPORT_BYTES):
        _fail('report_provenance_invalid')
    root = Path(get_imap_storage_dir())
    expected = root / 'document_pipeline' / 'CLEAN' / job.token / 'original'
    # No resolving to another location and no accepting ../normalized aliases.
    if (not root.is_absolute() or '..' in root.parts or str(expected) != doc.storage_path
            or job.storage_path != doc.storage_path):
        _fail('report_storage_boundary_invalid')
    fd = os.open(expected.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in expected.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            meta = os.fstat(fd)
            if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid not in (0, 995)
                    or meta.st_mode & 0o002 or (meta.st_mode & 0o020 and meta.st_gid != 995)):
                _fail('report_storage_boundary_invalid')
        content_fd = os.open('original', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            before = os.fstat(content_fd)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or before.st_uid not in (0, 995) or before.st_mode & 0o022
                    or before.st_size != doc.size):
                _fail('report_file_metadata_invalid')
            chunks = []
            count = 0
            while True:
                block = os.read(content_fd, min(65536, MAX_REPORT_BYTES + 1 - count))
                if not block:
                    break
                chunks.append(block)
                count += len(block)
                if count > MAX_REPORT_BYTES:
                    _fail('report_too_large')
            after = os.fstat(content_fd)
            if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                _fail('report_file_changed')
            data = b''.join(chunks)
            if len(data) != doc.size or hashlib.sha256(data).hexdigest() != doc.sha256:
                _fail('report_digest_mismatch')
            return data
        finally:
            os.close(content_fd)
    finally:
        os.close(fd)


def _parse_report(data, doc):
    if len(data) > MAX_REPORT_BYTES:
        _fail('report_too_large')
    # Match the existing upload text decoding; reject DTD/entities before parser.
    # Strict UTF-8 also rejects UTF-16 null-byte alternatives to these markers.
    try:
        text = data.decode('utf-8-sig', errors='strict')
    except UnicodeError:
        _fail('report_encoding_invalid')
    if '<!doctype' in text.lower() or '<!entity' in text.lower() or '\x00' in text:
        _fail('report_dtd_or_entity_forbidden')
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        _fail('report_xml_invalid')
    if root.tag.rsplit('}', 1)[-1] != 'ValidationInfo':
        _fail('report_root_invalid')
    errors = []
    for node in root:
        if node.tag.rsplit('}', 1)[-1] != 'Error':
            continue
        if len(errors) >= MAX_ERRORS:
            _fail('report_error_limit')
        message = next((x.text or '' for x in node if x.tag.rsplit('}', 1)[-1] == 'message'), '')
        flag = node.get('iscustomusererror')
        errors.append({'type': node.get('type'), 'pointer': node.get('pointer'),
                       'focus': node.get('focus'),
                       'is_custom_user_error': True if flag in ('1', 'true', 'True', 'TRUE') else False if flag in ('0', 'false', 'False', 'FALSE') else None,
                       'message': message.strip()})
    return {'doc_id': doc.id, 'filename': doc.filename_original, 'status': root.get('Status'),
            'date': root.get('Date'), 'errors': errors, 'parse_error': None}


def read_validation_reports(db, order_id, user):
    # This helper is also fail-closed if a future caller omits FastAPI Depends.
    if getattr(getattr(user, 'role', None), 'name', None) not in ('admin', 'manager'):
        raise HTTPException(403, 'Forbidden')
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if order is None or not can_access_client(user, order.client_id, staff_only=True, db=db):
        raise HTTPException(404, 'order_not_found')
    docs = db.execute(select(OrderDocument).where(
        OrderDocument.order_id == order_id, OrderDocument.client_id == order.client_id,
        OrderDocument.filename_original.like('%.validate.xml'))
        .order_by(OrderDocument.uploaded_at.desc()).limit(MAX_REPORTS + 1)).scalars().all()
    if len(docs) > MAX_REPORTS:
        raise HTTPException(413, 'report_count_limit')
    if sum(max(0, d.size) for d in docs) > MAX_TOTAL_BYTES:
        raise HTTPException(413, 'report_total_limit')
    reports = []
    for doc in docs:
        job = db.scalar(select(DocumentIngest).where(
            DocumentIngest.client_id == order.client_id,
            DocumentIngest.order_id == order_id, DocumentIngest.order_document_id == doc.id,
            DocumentIngest.storage_path == doc.storage_path, DocumentIngest.sha256 == doc.sha256))
        try:
            reports.append(_parse_report(_verified_content(doc, job), doc))
        except (ValueError, OSError):
            # No path or exception details; a rejected report never becomes PASS.
            reports.append({'doc_id': doc.id, 'filename': doc.filename_original,
                            'status': None, 'date': None, 'errors': [],
                            'parse_error': 'report_unavailable_or_invalid'})
    return {'order_id': order_id, 'reports': reports}
