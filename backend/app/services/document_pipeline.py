"""Transactional document outbox, private originals and worker-only extraction."""
from datetime import datetime, timedelta
from copy import deepcopy
import hashlib
import os
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from app.core.config import get_imap_storage_dir
from app.models.document_ingest import DocumentIngest
from app.models.draft_document import DraftDocument
from app.models.order_draft import OrderDraft
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.services.audit import log_event_system

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_MESSAGE_BYTES = 40 * 1024 * 1024
MAX_ATTACHMENTS = 30
MAX_NORMALIZED_ARTIFACT_BYTES = 25 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".json", ".csv", ".png", ".jpg", ".jpeg", ".docx", ".doc", ".xlsx", ".xls"}
_REPROCESS_PRESERVE_SUMMARY = "_reprocess_preserve_summary_v1"


def safe_filename(name):
    name = (name or "file").replace("\\", "/").split("/")[-1].replace("\x00", "").strip()
    if not name or len(name) > 255 or any(c in name for c in (":", "\r", "\n")) or name in {".", ".."}:
        raise ValueError("invalid_filename")
    return name


def _sync_directory(path):
    if os.name != "posix":
        # Windows has no portable directory fsync; native power-loss durability
        # is intentionally not asserted by this branch.
        return
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_storage_path(path, *, root):
    path, root = Path(path), Path(root).resolve()
    relative = path.relative_to(root)
    if (not root.is_dir() or not relative.parts or ".." in relative.parts
            or not path.is_absolute() or path.resolve() != path or not path.is_file()):
        raise ValueError("invalid_storage_sync_path")
    # Windows _commit requires a writable descriptor; no bytes are changed.
    with path.open("r+b" if os.name == "nt" else "rb") as original:
        os.fsync(original.fileno())
    current = path.parent
    while True:
        _sync_directory(current)
        if current == root:
            break
        current = current.parent


def store_bytes(data: bytes, filename: str, mime: str | None, *, root: Path | None = None, quota_context=None) -> dict:
    filename = safe_filename(filename)
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("file_size_limit")
    token = uuid4().hex
    storage_root = (root or get_imap_storage_dir()).resolve()
    if not storage_root.is_dir():
        raise ValueError("storage_root_not_initialized")
    folder = storage_root / "document_pipeline" / "TEMP" / token
    path = folder / "original"
    from app.services import storage_budget
    reservation = storage_budget.reserve(storage_root, path, len(data), jobs=1,
                                         context=quota_context, publication_bytes=len(data))
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    with path.open("xb") as destination:
        destination.write(data)
    os.chmod(path, 0o600)
    sync_storage_path(path, root=storage_root)
    storage_budget.written(reservation)
    return {"token": token, "filename": filename, "mime": mime or "application/octet-stream",
            "storage_path": str(path), "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}


async def store_upload(upload, *, root=None, max_bytes=MAX_FILE_BYTES, quota_context=None):
    max_bytes = min(MAX_FILE_BYTES, max(1, int(max_bytes)))
    chunks = bytearray()
    while True:
        data = await upload.read(64 * 1024)
        if not data:
            break
        chunks.extend(data)
        if len(chunks) > max_bytes:
            raise ValueError("file_size_limit")
    return store_bytes(bytes(chunks), upload.filename, upload.content_type, root=root, quota_context=quota_context)


def enqueue(db, metadata, *, source, **links):
    from app.services.storage_budget import require_job_allocation
    require_job_allocation(metadata['storage_path'], metadata['size_bytes'])
    job = DocumentIngest(**metadata, source=source, **links)
    if Path(job.filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        job.scan_status = "FAILED"
        job.work_status = "BLOCKED"
        job.error_code = "unsupported_file_type"
    db.add(job)
    db.flush()
    # Caller commits outbox + source row in one transaction.
    return job


def verified_bytes(job):
    root = get_imap_storage_dir().resolve() / "document_pipeline"
    original_path = Path(job.storage_path)
    path = original_path.resolve()
    expected = {root / stage / job.token / "original" for stage in ("TEMP", "CLEAN", "QUARANTINE")}
    if path not in expected or original_path.is_symlink():
        raise ValueError("invalid_storage_path")
    with path.open("rb") as source:
        data = source.read(MAX_FILE_BYTES + 1)
    if len(data) != job.size_bytes or hashlib.sha256(data).hexdigest() != job.sha256:
        raise ValueError("source_digest_mismatch")
    return data


def _promote(job, data):
    stage = "CLEAN" if job.scan_status == "CLEAN" else "QUARANTINE"
    if not get_imap_storage_dir().resolve().is_dir():
        raise ValueError("storage_root_not_initialized")
    folder = get_imap_storage_dir().resolve() / "document_pipeline" / stage / job.token
    target = folder / "original"
    if target.exists():
        if target.read_bytes() != data:
            raise ValueError("promotion_digest_mismatch")
    else:
        from app.services import storage_budget
        reservation = storage_budget.claim_publication(job.storage_path, target, len(data))
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with target.open("xb") as destination:
            destination.write(data)
        os.chmod(target, 0o600)
        sync_storage_path(target, root=get_imap_storage_dir().resolve())
        if reservation is not None:
            storage_budget.written(reservation)
    sync_storage_path(target, root=get_imap_storage_dir().resolve())
    # Retain the inert TEMP original for crash recovery; publication is DB gated.
    job.storage_path = str(target)


def clean_job_for_path(db, path, sha256=None):
    job = db.scalar(select(DocumentIngest).where(DocumentIngest.storage_path == str(Path(path).resolve())))
    if not job or job.scan_status != "CLEAN" or (sha256 and job.sha256 != sha256):
        raise ValueError("document_scan_required")
    verified_bytes(job)
    return job


def clean_draft_sources(db, draft_id):
    draft = db.scalar(select(OrderDraft).where(OrderDraft.id == draft_id).with_for_update())
    if not draft:
        raise ValueError("draft_not_found")
    sources = []
    for doc in db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft_id).order_by(DraftDocument.id)):
        if doc.status in {"pending", "blocked"}:
            raise ValueError("document_scan_required")
        clean_job_for_path(db, get_imap_storage_dir() / (doc.storage_key or ""), doc.sha256)
        sources.append({"id": doc.id, "sha256": doc.sha256})
    return sources


def _package_hash(path):
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            size += len(chunk)
            if size > MAX_MESSAGE_BYTES:
                raise ValueError("document_package_size_limit")
            digest.update(chunk)
    return digest.hexdigest()


def record_clean_package(path, sources):
    # Proof for a server-generated archive of already verified source files;
    # never an antivirus verdict for an uploaded archive.
    proof = path.with_suffix(path.suffix + ".sources.json")
    proof.write_text(json.dumps({"sha256": _package_hash(path), "sources": sources}), encoding="utf-8")
    os.chmod(proof, 0o600)


def verify_clean_package(path, sources):
    proof_path = path.with_suffix(path.suffix + ".sources.json")
    with proof_path.open("rb") as source:
        proof = json.loads(source.read(64 * 1024 + 1))
    if proof != {"sha256": _package_hash(path), "sources": sources}:
        raise ValueError("document_package_scan_required")


def request_reprocess(db, doc, *, authorized_client_id):
    if type(authorized_client_id) is not int or authorized_client_id <= 0:
        raise ValueError('document_reprocess_client_required')
    job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == doc.id))
    if job is None and doc.inbound_message_attachment_id:
        job = db.scalar(select(DocumentIngest).where(DocumentIngest.inbound_attachment_id == doc.inbound_message_attachment_id))
    initial_ingest = (job is not None and job.work_status == "QUEUED"
                      and job.extraction is None and doc.status == "pending"
                      and doc.extracted_fields == {})
    if job is None:
        # Legacy files never acquire trust implicitly. Explicit reprocess queues a scan.
        path = (get_imap_storage_dir() / (doc.storage_key or "")).resolve()
        path.relative_to(get_imap_storage_dir().resolve())
        with path.open("rb") as source:
            data = source.read(MAX_FILE_BYTES + 1)
        meta = store_bytes(data, doc.filename, doc.mime_type,
                           quota_context={'client_id': authorized_client_id})
        if doc.sha256 and meta["sha256"] != doc.sha256:
            raise ValueError("source_digest_mismatch")
        job = enqueue(db, meta, source="draft_upload", draft_document_id=doc.id,
                      client_id=authorized_client_id)
        doc.storage_key = Path(job.storage_path).relative_to(get_imap_storage_dir().resolve()).as_posix()
    elif job.work_status == "RUNNING":
        return job
    elif job.scan_status == "INFECTED":
        raise ValueError("infected_document_blocked")
    elif Path(job.filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError("unsupported_file_type")
    else:
        job.work_status = "QUEUED"
        job.error_code = None
    # Explicit OCR refresh must not overwrite staff summary decisions. Keep the
    # marker in durable extraction through failures/retries, without changing
    # the prior evidence or relying on caller-controlled extraction results.
    if not initial_ingest:
        extraction = deepcopy(job.extraction) if isinstance(job.extraction, dict) else {}
        extraction[_REPROCESS_PRESERVE_SUMMARY] = True
        job.extraction = extraction
    doc.status = "pending"
    doc.extracted_fields = {"_warnings": ["document_pending: Dokumentas laukia saugos patikros ir nuskaitymo."]}
    return job


def _claim(db):
    now = datetime.utcnow()
    # No silent retries after a worker crash; stale work remains blocked for review.
    expired = list(db.scalars(select(DocumentIngest.id).where(DocumentIngest.work_status == "RUNNING", DocumentIngest.lease_until < now)))
    for job_id in expired:
        changed = db.execute(update(DocumentIngest).where(DocumentIngest.id == job_id, DocumentIngest.work_status == "RUNNING", DocumentIngest.lease_until < now)
                             .values(work_status="FAILED", scan_status="FAILED", error_code="worker_lease_expired", claim_token=None, lease_until=None, worker_slot=None))
        if changed.rowcount == 1:
            job = db.get(DocumentIngest, job_id)
            db.refresh(job)
            _publish(db, job)
            log_event_system(db, "document.scan_failed", client_id=job.client_id,
                             meta_dict={"ingest_id": job.id, "error_code": "worker_lease_expired"})
    db.commit()
    occupied = set(db.scalars(select(DocumentIngest.worker_slot).where(DocumentIngest.work_status == "RUNNING")))
    available_slots = [slot for slot in (0, 1) if slot not in occupied]
    if not available_slots:
        return None
    candidates = list(db.scalars(select(DocumentIngest.id).where(DocumentIngest.work_status == "QUEUED").order_by(DocumentIngest.id).limit(10)))
    for job_id in candidates:
        for slot in available_slots:
            token = uuid4().hex
            try:
                result = db.execute(update(DocumentIngest).where(DocumentIngest.id == job_id, DocumentIngest.work_status == "QUEUED")
                                    .values(work_status="RUNNING", claim_token=token, worker_slot=slot, lease_until=now + timedelta(seconds=120)))
                db.commit()
                if result.rowcount == 1:
                    return job_id, token
            except IntegrityError:
                db.rollback()  # A different worker owns this globally unique slot.
    return None


def run_one(db, scanner, *, extractor=None):
    claim = _claim(db)
    if claim is None:
        return False
    job_id, claim_token = claim
    job = db.get(DocumentIngest, job_id)
    preserve_summary = isinstance(job.extraction, dict) and job.extraction.get(_REPROCESS_PRESERVE_SUMMARY) is True
    try:
        data = verified_bytes(job)
        verdict = scanner.scan(data)
        job = db.scalar(select(DocumentIngest).where(DocumentIngest.id == job_id,
                        DocumentIngest.claim_token == claim_token).with_for_update())
        if job is None or job.lease_until < datetime.utcnow():
            db.rollback()
            return True
        job.scan_status = verdict.status if verdict.status in {"CLEAN", "INFECTED"} else "FAILED"
        job.scanner_version = verdict.version
        job.error_code = verdict.error
        if job.scan_status != "CLEAN":
            job.work_status = "BLOCKED"
            _promote(job, data)
        else:
            # Recheck original after scan; no parser ever receives a changed file.
            if verified_bytes(job) != data:
                raise ValueError("source_digest_mismatch")
            _promote(job, data)
            from app.domain.drafts.text_extract import extract_clean_document
            artifact_directory, artifact_reservation = None, None
            if extractor is None and Path(job.filename).suffix.lower() in {'.png','.jpg','.jpeg'}:
                from app.services import storage_budget
                artifact_directory = Path(job.storage_path).parent / 'artifacts' / uuid4().hex
                artifact_path = artifact_directory / 'normalized.pdf'
                artifact_reservation = storage_budget.reserve_artifact(
                    job.storage_path, artifact_path, MAX_NORMALIZED_ARTIFACT_BYTES,
                    client_id=job.client_id)
                artifact_directory.mkdir(parents=True, exist_ok=False, mode=0o700)
            result = extractor(data, job.filename, job.mime) if extractor else extract_clean_document(
                data, job.filename, job.mime, artifact_directory=artifact_directory)
            result = dict(result)
            if artifact_reservation is not None and result.get('normalized_artifact') is not None:
                artifact = result['normalized_artifact']
                with artifact_path.open('rb') as source:
                    encoded = source.read(MAX_NORMALIZED_ARTIFACT_BYTES + 1)
                if (not encoded or len(encoded) > MAX_NORMALIZED_ARTIFACT_BYTES
                        or artifact.get('filename') != 'normalized.pdf'
                        or artifact.get('size_bytes') != len(encoded)
                        or artifact.get('sha256') != hashlib.sha256(encoded).hexdigest()):
                    raise ValueError('normalized_artifact_binding_invalid')
                sync_storage_path(artifact_path, root=get_imap_storage_dir().resolve())
                storage_budget.written(artifact_reservation)
                artifact['storage_key'] = artifact_path.relative_to(get_imap_storage_dir().resolve()).as_posix()
            result.pop(_REPROCESS_PRESERVE_SUMMARY, None)
            if preserve_summary:
                result[_REPROCESS_PRESERVE_SUMMARY] = True
            job.extraction = result
            job.work_status = "COMPLETE"
        final_status = job.work_status
        # Persist scan evidence before any import. Retain the lease until the
        # publish transaction; a crash between these commits stays fail-closed.
        job.work_status = "RUNNING"
        log_event_system(db, event_type={"CLEAN": "document.scan_clean", "INFECTED": "document.scan_infected"}.get(job.scan_status, "document.scan_failed"),
                         client_id=job.client_id, user_id=job.actor_user_id,
                         meta_dict={"ingest_id": job.id, "sha256": job.sha256, "source": job.source, "error_code": job.error_code})
        job = db.scalar(select(DocumentIngest).where(DocumentIngest.id == job_id,
                        DocumentIngest.claim_token == claim_token).with_for_update())
        if job is None or job.lease_until < datetime.utcnow():
            db.rollback()
            return True
        job.work_status, job.claim_token, job.lease_until, job.worker_slot = final_status, None, None, None
        draft_ids = _publish(db, job)
        db.commit()
        log_event_system(db, "document.processing_completed" if final_status == "COMPLETE" else "document.processing_blocked",
                         client_id=job.client_id, user_id=job.actor_user_id,
                         meta_dict={"ingest_id": job.id, "order_document_id": job.order_document_id})
        from app.domain.drafts.service import _build_draft_summary
        for draft_id in draft_ids:
            if preserve_summary:
                # Recheck under the same row lock held by the builder. A staff
                # edit committed during extraction must win over initial build.
                draft = db.scalar(select(OrderDraft).where(OrderDraft.id == draft_id)
                                  .with_for_update().execution_options(populate_existing=True))
                payload = draft.extracted_data if draft is not None else None
                if draft is None or (isinstance(payload, dict) and payload.get("summary")):
                    db.commit()
                    continue
            _build_draft_summary(db, draft_id=draft_id, actor_user_id=job.actor_user_id)
    except Exception:
        db.rollback()
        job = db.scalar(select(DocumentIngest).where(DocumentIngest.id == job_id, DocumentIngest.claim_token == claim_token))
        if job:
            job.scan_status, job.work_status, job.error_code = "FAILED", "FAILED", "document_processing_failed"
            job.claim_token, job.lease_until, job.worker_slot = None, None, None
            _publish(db, job)
            db.commit()
            log_event_system(db, "document.scan_failed", client_id=job.client_id,
                             meta_dict={"ingest_id": job.id, "error_code": job.error_code})
    return True


def _publish(db, job):
    if job.source == "legacy_order_rescan":
        from app.services.legacy_order_documents import publish
        publish(db, job)
        return set()
    from app.domain.drafts.service import _classify_document
    draft_ids = set()
    docs = list(db.scalars(select(DraftDocument).where(DraftDocument.id == job.draft_document_id))) if job.draft_document_id else []
    if job.inbound_attachment_id:
        docs.extend(db.scalars(select(DraftDocument).where(DraftDocument.inbound_message_attachment_id == job.inbound_attachment_id)))
    for doc in docs:
        draft = db.scalar(select(OrderDraft).where(OrderDraft.id == doc.draft_id).with_for_update())
        if not draft or draft.status != "draft":
            continue
        draft_ids.add(draft.id)
        doc.storage_key = Path(job.storage_path).relative_to(get_imap_storage_dir().resolve()).as_posix()
        if job.scan_status == "CLEAN":
            artifact = job.extraction or {}
            classified = _classify_document(filename=job.filename, mime_type=job.mime, extracted_text=artifact.get("text", ""))
            fields = dict(classified.extracted_fields)
            fields["_warnings"] = artifact.get("warnings", []) + classified.warnings
            fields["_source"] = {"ingest_id": job.id, "sha256": job.sha256, "method": artifact.get("method"),
                                 "locations": artifact.get("locations", []), "requires_review": True,
                                 "normalized_artifact": artifact.get("normalized_artifact")}
            if "review" in artifact:
                from app.domain.drafts.text_extract import validate_ocr_review
                fields["_source"]["review"] = validate_ocr_review(artifact["review"],
                    source_sha256=job.sha256, trusted_text=artifact.get("text", ""))
            doc.doc_code, doc.status, doc.extracted_fields = classified.doc_code, classified.status, fields
        else:
            doc.status = "blocked"
            doc.extracted_fields = {"_warnings": [f"document_{job.scan_status.lower()}: Failo naudoti negalima; reikalinga darbuotojo peržiūra."]}
    if job.inbound_attachment_id:
        attachment = db.get(InboundMessageAttachment, job.inbound_attachment_id)
        if attachment:
            attachment.storage_path = job.storage_path
    if job.source == "order_upload" and job.scan_status == "CLEAN" and not job.order_document_id:
        from app.api.v1.endpoints.order_documents import publish_clean_upload
        job.order_document_id = publish_clean_upload(db, job)
    return draft_ids
