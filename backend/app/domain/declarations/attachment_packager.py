"""Versioned internal attachment preparation. No customs transport or deletion."""
from __future__ import annotations
from app.core.client_resource_access import validated_draft_document_job
from app.core.client_resource_access import can_access_client, require_draft_resource, ResourceOwnershipError

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from collections import OrderedDict
from datetime import datetime, timezone
from threading import BoundedSemaphore, Lock
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, BadZipFile

from sqlalchemy import select
from app.core.config import get_imap_storage_dir, settings
from app.db.session import SessionLocal
from app.models.draft_document import DraftDocument
from app.models.order_draft import OrderDraft
from app.models.user import User
from app.models.inbound_message import InboundMessage
from app.models.order import Order
from app.services.audit import log_event_system
from app.services.document_pipeline import clean_job_for_path, verified_bytes, record_clean_package, verify_clean_package
from app.domain.declarations.attachment_schemas import AttachmentPlanIn
from app.domain.declarations import attachment_numbering

CONTROL_KEYS = {"_attachment_plan", "_attachment_package", "_preparation_clarifications", "_preparation_review_artifact", "_preparation_form_saves", "_preparation_draft_reviews", "_preparation_reference_applies", "_preparation_business_assessments_v1", "_preparation_line_choices_v1", "_preparation_mass_applies_v1"}
CONTROL_KEYS.add('_preparation_description_reviews_v1')
CONTROL_KEYS.add('_preparation_description_reviews_v2')
CONTROL_KEYS.add('_preparation_description_reviews_v3')
CONTROL_KEYS.add('_preparation_description_choices_v1')
CONTROL_KEYS.add('_preparation_description_applies_v1')
CONTROL_KEYS.add('_preparation_form_review_completions')
CONTROL_KEYS.add('_document_register_ledger_v1')
CONTROL_KEYS.add('_document_register_goods_v1')
CONTROL_KEYS.add('_document_attachment_jobs_v1')
CONTROL_KEYS.add('_document_attachment_bundles_v1')
CONTROL_KEYS.add('_document_register_shipment_v1')
CONTROL_KEYS.add('_document_reconciliation_jobs_v1')
CONTROL_KEYS.add('_document_reconciliation_answers_v1')
CONTROL_KEYS.add('_document_customs_locations_v1')
CONTROL_KEYS.add('_document_goods_descriptions_v1')
CONTROL_KEYS.add('_document_register_links_v1')
CONTROL_KEYS.add('_document_register_carrier_decisions_v1')
FORMATS = {".pdf", ".png", ".jpg", ".jpeg", ".doc", ".docx", ".xls", ".xlsx"}
MIMES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".doc": "application/msword", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
MAX_TOTAL_BYTES = 35 * 1024 * 1024
_PAGE_COUNTS = OrderedDict()
_PAGE_CACHE_LOCK = Lock()
_PAGE_SLOTS = BoundedSemaphore(2)


class DeclarationAttachmentError(Exception):
    pass


class DeclarationAttachmentNotFoundError(DeclarationAttachmentError):
    pass


class DeclarationAttachmentValidationError(DeclarationAttachmentError):
    def __init__(self, errors, rejected=None, package_filename=None):
        super().__init__("declaration_attachment_validation_failed")
        self.errors, self.rejected, self.package_filename = errors, rejected or [], package_filename


class DeclarationAttachmentConflictError(DeclarationAttachmentError):
    pass


class DeclarationAttachmentAccessError(DeclarationAttachmentError):
    pass


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _context(db, draft_id, actor_user_id, *, lock=True):
    query = select(OrderDraft).where(OrderDraft.id == draft_id)
    if lock:
        query = query.with_for_update()
    draft = db.scalar(query)
    if draft is None:
        raise DeclarationAttachmentNotFoundError(f"draft_not_found:{draft_id}")
    actor = db.get(User, actor_user_id)
    client_id = (draft.extracted_data or {}).get("client_id")
    if not can_access_client(actor, client_id, staff_only=True, db=db):
        raise DeclarationAttachmentAccessError("attachment_access_denied")
    if draft.status != "draft":
        raise DeclarationAttachmentConflictError("draft_not_packable")
    for model, identity in ((InboundMessage, draft.inbound_message_id), (Order, draft.order_id)):
        if identity is not None:
            owner = db.get(model, identity)
            if owner is None or owner.client_id != client_id:
                raise DeclarationAttachmentAccessError("attachment_owner_mismatch")
    docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft_id).order_by(DraftDocument.id)))
    if len(docs) > 30:
        raise DeclarationAttachmentValidationError(["attachment_count_limit"])
    try:
        require_draft_resource(db, draft, actor, docs)
    except ResourceOwnershipError as exc:
        raise DeclarationAttachmentAccessError("attachment_owner_mismatch") from exc
    return draft, docs, client_id




def _snapshot(draft, docs):
    return {"draft_id": draft.id, "order_id": draft.order_id, "inbound_message_id": draft.inbound_message_id,
            "data": {k: v for k, v in (draft.extracted_data or {}).items() if k not in CONTROL_KEYS},
            "documents": [{"id": d.id, "sha256": d.sha256, "size": d.size_bytes, "storage_key": d.storage_key,
                "filename": d.filename, "mime": d.mime_type, "doc_code": d.doc_code, "status": d.status,
                "fields": d.extracted_fields, "inbound_id": d.inbound_message_attachment_id,
                "order_document_id": d.order_document_id} for d in docs]}


def _plan(draft, docs):
    stored = (draft.extracted_data or {}).get("_attachment_plan")
    if not isinstance(stored, dict):
        raise DeclarationAttachmentConflictError("attachment_plan_required")
    if stored.get("source_fingerprint") != _digest(_snapshot(draft, docs)):
        raise DeclarationAttachmentConflictError("attachment_plan_stale")
    plan = AttachmentPlanIn.model_validate(stored["selection"])
    submission_references(plan)  # Reject ambiguous source aliases even when loading a plan.
    return stored, plan


def submission_references(plan):
    try:
        return attachment_numbering.submission_references(plan)
    except ValueError as exc:
        raise DeclarationAttachmentValidationError([str(exc)]) from exc


def _audit(db, event, draft, client_id, actor_id, fingerprint):
    actor = db.get(User, actor_id)
    meta = {"draft_id": draft.id, "fingerprint": fingerprint, "actor_client_id": actor.client_id if actor else None}
    if event == "declaration_attachment_plan_saved":
        plan = AttachmentPlanIn.model_validate(draft.extracted_data["_attachment_plan"]["selection"])
        meta["submission_numbering"] = attachment_numbering.numbering_map(plan)
        meta["submission_numbering_policy"] = attachment_numbering.POLICY
    log_event_system(db, event, client_id=client_id, user_id=actor_id, meta_dict=meta)


def save_attachment_plan(draft_id, actor_user_id, selection, expected_fingerprint=None):
    plan = AttachmentPlanIn.model_validate(selection)
    with SessionLocal() as db:
        draft, docs, client_id = _context(db, draft_id, actor_user_id)
        previous = (draft.extracted_data or {}).get("_attachment_plan")
        if (previous or {}).get("fingerprint") != expected_fingerprint:
            raise DeclarationAttachmentConflictError("attachment_plan_changed")
        available = {d.id for d in docs}
        selected = {f.document_id for r in plan.references for f in r.files}
        excluded = {e.document_id for e in plan.excluded}
        if selected & excluded or selected | excluded != available or len(excluded) != len(plan.excluded):
            raise DeclarationAttachmentValidationError(["every_document_must_be_selected_or_excluded_once"])
        submission_references(plan)
        source_fingerprint = _digest(_snapshot(draft, docs))
        body = {"source_fingerprint": source_fingerprint, "selection": plan.model_dump(mode="json")}
        fingerprint = _digest(body)
        if previous and previous.get("fingerprint") == fingerprint:
            return _state(db, draft, docs, client_id)
        stored = dict(body, fingerprint=fingerprint, saved_by=actor_user_id, saved_at=_now())
        draft.extracted_data = dict(draft.extracted_data or {}, _attachment_plan=stored)
        # Previous package remains on disk and in metadata, but no longer matches.
        state = _state(db, draft, docs, client_id)
        # The audit logger commits this state and its AuditLog row together.
        _audit(db, "declaration_attachment_plan_saved", draft, client_id, actor_user_id, fingerprint)
        return state


def _safe_folder(draft_id):
    root = get_imap_storage_dir().resolve()
    folder = root / settings.DECLARATION_ATTACHMENTS_DIRNAME / f"draft_{draft_id}"
    try:
        folder.resolve().relative_to(root)
    except ValueError as exc:
        raise DeclarationAttachmentValidationError(["invalid_package_path"]) from exc
    current = folder
    while current != root:
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise DeclarationAttachmentValidationError(["invalid_package_path"])
        current = current.parent
    return folder


def _page_count(data):
    digest = hashlib.sha256(data).hexdigest()
    with _PAGE_CACHE_LOCK:
        if digest in _PAGE_COUNTS:
            _PAGE_COUNTS.move_to_end(digest)
            return _PAGE_COUNTS[digest]
    if not _PAGE_SLOTS.acquire(blocking=False):
        raise DeclarationAttachmentValidationError(["pdf_page_inspection_busy"])
    try:
        result = subprocess.run([sys.executable, str(Path(__file__).with_name("attachment_pdf_worker.py"))],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0, check=False)
        if result.returncode or len(result.stdout) > 1024:
            raise ValueError("page_inspection_failed")
        count = json.loads(result.stdout)["page_count"]
        if type(count) is not int or not 1 <= count <= 20:
            raise ValueError("page_inspection_failed")
        with _PAGE_CACHE_LOCK:
            _PAGE_COUNTS[digest] = count
            while len(_PAGE_COUNTS) > 128:
                _PAGE_COUNTS.popitem(last=False)
        return count
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        raise DeclarationAttachmentValidationError(["pdf_page_inspection_failed"]) from exc
    finally:
        _PAGE_SLOTS.release()


def _sources(db, docs, plan, client_id):
    selected = {f.document_id for r in plan.references for f in r.files}
    if any(not r.files for r in plan.references):
        raise DeclarationAttachmentValidationError(["reference_without_file"])
    if not selected:
        raise DeclarationAttachmentValidationError(["no_accepted_attachments"])
    root = get_imap_storage_dir().resolve()
    snapshots, proof, total = {}, [], 0
    limit = min(15 * 1024 * 1024, int(getattr(settings, "DECLARATION_ATTACHMENT_MAX_BYTES", 15 * 1024 * 1024)))
    for doc in docs:
        if doc.id not in selected:
            continue
        suffix = Path(doc.filename or "").suffix.lower()
        if suffix not in FORMATS:
            raise DeclarationAttachmentValidationError(["unsupported_extension"])
        if doc.status in {"pending", "blocked"}:
            raise DeclarationAttachmentValidationError(["document_scan_required"])
        try:
            path = root / (doc.storage_key or "")
            job = validated_draft_document_job(db, doc, client_id, path)
            if job.client_id != client_id or (job.draft_document_id != doc.id
                    and not (doc.inbound_message_attachment_id and job.inbound_attachment_id == doc.inbound_message_attachment_id)):
                raise DeclarationAttachmentAccessError("attachment_owner_mismatch")
            if job.work_status != "COMPLETE":
                raise ValueError("document_scan_required")
            data = verified_bytes(job)
            if len(data) != doc.size_bytes or hashlib.sha256(data).hexdigest() != doc.sha256:
                raise ValueError("source_digest_mismatch")
        except (ValueError, OSError) as exc:
            raise DeclarationAttachmentValidationError(["document_scan_or_digest_required"]) from exc
        if not 0 < len(data) <= limit:
            raise DeclarationAttachmentValidationError(["file_too_large"])
        mime = (doc.mime_type or "application/octet-stream").lower().split(";")[0].strip()
        signatures = {".pdf": b"%PDF-", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8", ".jpeg": b"\xff\xd8",
                      ".doc": bytes.fromhex("d0cf11e0a1b11ae1"), ".xls": bytes.fromhex("d0cf11e0a1b11ae1"),
                      ".docx": b"PK\x03\x04", ".xlsx": b"PK\x03\x04"}
        if mime not in {"application/octet-stream", MIMES[suffix]} or not data.startswith(signatures[suffix]):
            raise DeclarationAttachmentValidationError(["file_format_mismatch"])
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise DeclarationAttachmentValidationError(["package_size_limit"])
        bindings = [f for r in plan.references for f in r.files if f.document_id == doc.id]
        if any(f.pages for f in bindings):
            if suffix != ".pdf":
                raise DeclarationAttachmentValidationError(["page_binding_requires_pdf"])
            count = _page_count(data)
            if any(n > count for f in bindings for n in f.pages):
                raise DeclarationAttachmentValidationError(["page_out_of_range"])
        proof.append({"id": doc.id, "sha256": doc.sha256})
        snapshots[doc.id] = {"id": doc.id, "filename": doc.filename, "suffix": suffix,
                             "sha256": doc.sha256, "size_bytes": len(data), "data": data}
    if set(snapshots) != selected:
        raise DeclarationAttachmentValidationError(["attachment_not_in_draft"])
    return snapshots, proof


def _verified_package(db, draft, docs, client_id):
    stored, plan = _plan(draft, docs)
    package = (draft.extracted_data or {}).get("_attachment_package")
    if not package or package.get("fingerprint") != stored["fingerprint"]:
        raise DeclarationAttachmentConflictError("attachment_package_stale_or_missing")
    name = package.get("package_filename", "")
    if not re.fullmatch(r"attachments-[0-9a-f]{64}-[0-9a-f]{32}\.zip", name):
        raise DeclarationAttachmentValidationError(["invalid_package_path"])
    path = _safe_folder(draft.id) / name
    if path.is_symlink() or not path.is_file():
        raise DeclarationAttachmentValidationError(["package_missing_or_unsafe"])
    # Revalidate the projection as well as the unchanged source fingerprint.
    # Historical ZIPs remain on disk; outdated numbering is never reused.
    from app.domain.preparation.attachment_preflight import _manifest_sha
    try:
        _manifest_sha(path, stored, plan, draft.id, client_id, _snapshot(draft, docs)["data"])
    except (ValueError, KeyError, OSError, BadZipFile) as exc:
        raise DeclarationAttachmentValidationError(["package_manifest_or_numbering_requires_review"]) from exc
    _, proof = _sources(db, docs, plan, client_id)
    try:
        verify_clean_package(path, proof)
    except (ValueError, OSError) as exc:
        raise DeclarationAttachmentValidationError(["document_package_scan_required"]) from exc
    return path, package


def _state(db, draft, docs, client_id):
    stored = (draft.extracted_data or {}).get("_attachment_plan")
    if not stored:
        return {"state": "unplanned", "fingerprint": None, "selection": None, "package_ready": False}
    state, issues, filename = "planned", [], None
    numbering = None
    try:
        _, plan = _plan(draft, docs)
        numbering = attachment_numbering.numbering_map(plan)
        _sources(db, docs, plan, client_id)
        package = (draft.extracted_data or {}).get("_attachment_package")
        if package:
            if package.get("fingerprint") != stored["fingerprint"]:
                issues.append("previous_package_stale")
            else:
                path, package = _verified_package(db, draft, docs, client_id)
                state, filename = package["state"], path.name
    except DeclarationAttachmentConflictError as exc:
        state, issues = "stale", [str(exc)]
    except DeclarationAttachmentValidationError as exc:
        state, issues = "blocked", exc.errors
    return {"state": state, "fingerprint": stored["fingerprint"], "selection": stored["selection"],
            "submission_numbering": numbering,
            "submission_numbering_policy": attachment_numbering.POLICY,
            "issues": issues, "package_filename": filename, "package_ready": state in {"prepared", "approved"},
            "sent": False, "accepted_by_customs": False}


def get_attachment_plan(draft_id, actor_user_id):
    from app.domain.document_register.preview import readonly_session
    with readonly_session(draft_id, actor_user_id) as db:
        draft, docs, client_id = _context(db, draft_id, actor_user_id, lock=False)
        return _state(db, draft, docs, client_id)


def build_declaration_attachment_package(draft_id: int, actor_user_id: int) -> dict:
    with SessionLocal() as db:
        draft, docs, client_id = _context(db, draft_id, actor_user_id)
        stored, plan = _plan(draft, docs)
        snapshots, proof = _sources(db, docs, plan, client_id)
        previous = (draft.extracted_data or {}).get("_attachment_package")
        if previous and previous.get("fingerprint") == stored["fingerprint"]:
            path, package = _verified_package(db, draft, docs, client_id)
            return _build_result(path, package)
        folder = _safe_folder(draft_id)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        filename = f"attachments-{stored['fingerprint']}-{uuid4().hex}.zip"
        path = folder / filename
        accepted, by_hash = [], {}
        for identity, item in sorted(snapshots.items()):
            # Deduplicate physical bytes while retaining every source identity.
            sha = item["sha256"]
            if sha in by_hash:
                by_hash[sha]["document_ids"].append(identity)
                continue
            entry = {"document_ids": [identity], "sha256": sha, "size_bytes": item["size_bytes"],
                "original_filename": item["filename"], "representation": "unchanged_original",
                "packaged_name": f"{len(accepted)+1:02d}-{sha[:16]}{item['suffix']}"}
            accepted.append(entry)
            by_hash[sha] = entry
        manifest = {"schema_version": 2, "state": "prepared", "draft_id": draft_id, "client_id": client_id,
                    "fingerprint": stored["fingerprint"], "source_fingerprint": stored["source_fingerprint"],
                    "declaration_version": plan.declaration_version, "lrn": plan.lrn, "mrn": plan.mrn,
                    "declaration_snapshot": _snapshot(draft, docs)["data"],
                    "references": [r.model_dump(mode="json") for r in plan.references],
                    **({"submission_numbering_policy": attachment_numbering.POLICY,
                        "submission_numbering": attachment_numbering.numbering_map(plan),
                        "submission_references": [r.model_dump(mode="json") for r in submission_references(plan)]}
                       if any(a.number != b.number for a,b in zip(plan.references, submission_references(plan))) else {}),
                    "excluded": [e.model_dump(mode="json") for e in plan.excluded],
                    "accepted": accepted, "generated_at_utc": _now(), "prepared_by": actor_user_id,
                    "delivery": {"state": "not_sent", "customs_acceptance": None}}
        # Exclusive create: neither prior packages nor source originals are replaced.
        with path.open("xb") as output:
            os.chmod(path, 0o600)
            with ZipFile(output, mode="w", compression=ZIP_DEFLATED) as archive:
                for item in accepted:
                    archive.writestr(item["packaged_name"], snapshots[item["document_ids"][0]]["data"])
                archive.writestr("manifest.json", _json(manifest))
        record_clean_package(path, proof)
        package = {"fingerprint": stored["fingerprint"], "package_filename": filename, "state": "prepared",
                   "accepted_count": len(accepted), "prepared_by": actor_user_id, "prepared_at": _now()}
        draft.extracted_data = dict(draft.extracted_data or {}, _attachment_package=package)
        # An audit failure rolls back this pointer; the immutable ZIP is retained.
        _audit(db, "declaration_attachment_package_prepared", draft, client_id, actor_user_id, stored["fingerprint"])
        return _build_result(path, package)


def _build_result(path, package):
    return {"ok": True, "package_ready": True, "package_filename": path.name,
            "accepted_count": package["accepted_count"], "rejected_count": 0, "errors": [],
            "fingerprint": package["fingerprint"], "state": package["state"]}


def approve_attachment_package(draft_id, actor_user_id, fingerprint):
    with SessionLocal() as db:
        draft, docs, client_id = _context(db, draft_id, actor_user_id)
        stored, _ = _plan(draft, docs)
        if stored["fingerprint"] != fingerprint:
            raise DeclarationAttachmentConflictError("attachment_plan_changed")
        path, package = _verified_package(db, draft, docs, client_id)
        if package["state"] != "approved":
            package = dict(package, state="approved", approved_by=actor_user_id, approved_at=_now())
            draft.extracted_data = dict(draft.extracted_data or {}, _attachment_package=package)
            # Approval and its audit event share the audit logger's commit.
            _audit(db, "declaration_attachment_package_approved", draft, client_id, actor_user_id, fingerprint)
        return _build_result(path, package)


def get_declaration_attachment_package_path(draft_id: int, actor_user_id: int | None = None) -> Path | None:
    if actor_user_id is None:
        raise DeclarationAttachmentAccessError("actor_required")
    with SessionLocal() as db:
        draft, docs, client_id = _context(db, draft_id, actor_user_id)
        path, _ = _verified_package(db, draft, docs, client_id)
        return path
