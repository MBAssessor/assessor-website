"""Explicit legacy Order file preparation; no automatic startup or public API.

Plan is read-only. Queue requires a reviewed fingerprint and scoped staff user.
Original files are retained; existing receipt/worker/download gates do the scan.
Call only in a clean dedicated session: queue commits the receipt and audit.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from sqlalchemy import select
from app.models import Order, OrderDocument, User
from app.models.document_ingest import DocumentIngest
from app.services import document_pipeline as pipeline
from app.services.audit import log_event_system

SOURCE = "legacy_order_rescan"
TYPES = {"invoice", "packing_list", "cmr", "photo", "other"}
CODES = {None, "", "INV", "PACKING_LIST", "CMR", "OTHER"}


def snapshot(doc):
    return {key: getattr(doc, key) for key in ("id", "order_id", "client_id", "doc_type", "doc_type_code",
            "filename_original", "mime", "size", "sha256", "storage_path", "uploaded_by_user_id")}


def _receipt(db, doc):
    jobs = list(db.scalars(select(DocumentIngest).where(DocumentIngest.order_document_id == doc.id).order_by(DocumentIngest.id.desc())))
    legacy = [job for job in jobs if job.source == SOURCE]
    if len(legacy) > 1:
        raise ValueError("ambiguous_legacy_receipt")
    if legacy:
        job = legacy[0]
        if job.client_id != doc.client_id or job.order_id != doc.order_id:
            raise ValueError("receipt_owner_mismatch")
        return job
    if jobs:
        raise ValueError("managed_document_out_of_scope")
    return None


def _legacy_bytes(doc, legacy_root):
    root = Path(legacy_root).resolve(strict=True)
    path = Path(doc.storage_path)
    # No implicit Windows/Linux path rewriting or cross-order path adoption.
    expected = root / str(doc.client_id) / "orders" / str(doc.order_id)
    if not path.is_absolute() or path.parent != expected:
        raise ValueError("legacy_path_out_of_scope")
    for part in [root, *[root.joinpath(*path.relative_to(root).parts[:i]) for i in range(1, len(path.relative_to(root).parts) + 1)]]:
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("legacy_path_link_blocked")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= pipeline.MAX_FILE_BYTES:
            raise ValueError("legacy_file_size_limit")
        data = source.read(pipeline.MAX_FILE_BYTES + 1)
    if len(data) != doc.size or hashlib.sha256(data).hexdigest() != doc.sha256:
        raise ValueError("legacy_digest_mismatch")
    return data


def _inspect(db, doc, legacy_root):
    if doc.doc_type not in TYPES or doc.doc_type_code not in CODES:
        raise ValueError("document_type_out_of_scope")
    if Path(doc.filename_original).suffix.lower() not in pipeline.ALLOWED_EXTENSIONS:
        raise ValueError("unsupported_file_type")
    if not re.fullmatch(r"[0-9a-f]{64}", doc.sha256 or ""):
        raise ValueError("legacy_digest_missing")
    job = _receipt(db, doc)
    state = "ready_transition"
    if job:
        if job.scan_status == "INFECTED":
            raise ValueError("infected_document_blocked")
        if job.work_status in {"QUEUED", "RUNNING"}:
            state = "already_pending"
            data = None
        else:
            state = "ready_rescan"
            data = pipeline.verified_bytes(job)
        if job.sha256 != doc.sha256 or job.size_bytes != doc.size:
            raise ValueError("receipt_digest_mismatch")
        if (job.filename, job.mime, job.doc_type) != (doc.filename_original, doc.mime, doc.doc_type):
            raise ValueError("receipt_metadata_mismatch")
    else:
        data = _legacy_bytes(doc, legacy_root)
    proof = {"document": snapshot(doc), "receipt": None if not job else {
        "id": job.id, "scan_status": job.scan_status, "work_status": job.work_status,
        "updated_at": job.updated_at.isoformat(), "storage_path": job.storage_path}}
    fingerprint = hashlib.sha256(json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"document_id": doc.id, "order_id": doc.order_id, "client_id": doc.client_id,
            "state": state, "sha256": doc.sha256, "size_bytes": doc.size, "fingerprint": fingerprint}, job, data


def plan(db, *, client_id, document_ids, legacy_root):
    ids = list(document_ids)
    if not ids or len(ids) > 100 or len(set(ids)) != len(ids) or any(type(value) is not int or value < 1 for value in ids):
        raise ValueError("explicit_document_ids_required_max_100")
    rows = []
    with db.no_autoflush:
        for doc_id in ids:
            doc = db.scalar(select(OrderDocument).join(Order, Order.id == OrderDocument.order_id).where(
                OrderDocument.id == doc_id, OrderDocument.client_id == client_id, Order.client_id == client_id))
            if doc is None:
                rows.append({"document_id": doc_id, "state": "blocked", "error_code": "document_not_found"})
                continue
            try:
                row, _, _ = _inspect(db, doc, legacy_root)
            except (OSError, ValueError) as exc:
                code = str(exc) if isinstance(exc, ValueError) else "legacy_file_unavailable"
                row = {"document_id": doc_id, "state": "blocked", "error_code": code}
            rows.append(row)
    return {"read_only": True, "deletes_files": False, "documents": rows}


def queue(db, *, client_id, document_id, expected_fingerprint, actor_user_id, legacy_root):
    if db.new or db.dirty or db.deleted:
        raise ValueError("dedicated_clean_session_required")
    actor = db.get(User, actor_user_id)
    if not actor or not actor.is_active or actor.client_id != client_id or getattr(actor.role, "name", None) not in {"admin", "manager"}:
        raise ValueError("legacy_rescan_staff_required")
    # Order-first lock ordering matches the normal Order document importer.
    order = db.scalar(select(Order).join(OrderDocument, OrderDocument.order_id == Order.id).where(
        OrderDocument.id == document_id, OrderDocument.client_id == client_id, Order.client_id == client_id).with_for_update(of=Order))
    if order is None:
        raise ValueError("document_not_found")
    doc = db.scalar(select(OrderDocument).where(OrderDocument.id == document_id).with_for_update().execution_options(populate_existing=True))
    row, job, data = _inspect(db, doc, legacy_root)
    if not isinstance(expected_fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_fingerprint):
        raise ValueError("legacy_plan_stale")
    approved = (job.upload_options or {}).get("approved_fingerprint") if job else None
    if row["state"] == "already_pending":
        if expected_fingerprint not in {row["fingerprint"], approved}:
            raise ValueError("legacy_plan_stale")
        db.commit()
        return job
    if not expected_fingerprint or row["fingerprint"] != expected_fingerprint:
        raise ValueError("legacy_plan_stale")
    if job is None:
        metadata = pipeline.store_bytes(data, doc.filename_original, doc.mime)
        job = pipeline.enqueue(db, metadata, source=SOURCE, order_id=doc.order_id, order_document_id=doc.id,
                               client_id=doc.client_id, actor_user_id=actor.id, doc_type=doc.doc_type)
    else:
        # Immediately revoke the old receipt while rechecking the same bytes.
        job.scan_status, job.work_status = "TEMP", "QUEUED"
        job.error_code = job.scanner_version = job.extraction = None
        job.actor_user_id = actor.id
    job.upload_options = {"approved_fingerprint": expected_fingerprint, "legacy_document_snapshot": snapshot(doc)}
    db.flush()
    # This audit helper commits: receipt + revocation + approval evidence are one transaction.
    log_event_system(db, "document.legacy_rescan_queued", client_id=client_id, user_id=actor.id,
                     meta_dict={"ingest_id": job.id, "order_document_id": doc.id, "sha256": doc.sha256,
                                "approved_fingerprint": expected_fingerprint})
    return job


def publish(db, job):
    order = db.scalar(select(Order).where(Order.id == job.order_id, Order.client_id == job.client_id).with_for_update())
    doc = db.scalar(select(OrderDocument).where(OrderDocument.id == job.order_document_id).with_for_update())
    expected = (job.upload_options or {}).get("legacy_document_snapshot")
    if not order or not doc or snapshot(doc) != expected:
        if job.scan_status == "CLEAN":
            raise ValueError("legacy_document_changed")
        return  # Failed work cannot relink a changed/deleted source record.
    if doc.sha256 != job.sha256 or doc.client_id != job.client_id or doc.order_id != job.order_id:
        raise ValueError("legacy_receipt_mismatch")
    # Keep the original row/coverage/uploader/date; no status/timeline/mail import.
    doc.storage_path = job.storage_path
