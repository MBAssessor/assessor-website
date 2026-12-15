from app.core.client_resource_access import (
    ResourceOwnershipError,
    can_access_client,
    require_draft_resource,
    require_inbound_resource,
    validated_draft_document_job,
)
from app.models.user import User
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_imap_storage_dir
from app.db.session import SessionLocal
from app.domain.documents.classifier import classify
from app.domain.drafts.text_extract import extract_text_from_file, is_pdf_file
from app.domain.extractors.registry import get_extractor
from app.domain.extractors.invoice import extract_pdf_invoice
from app.domain.drafts.storage import DraftUploadStorageError, save_upload
from app.models.draft_document import DraftDocument
from app.models.client import Client
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.order import Order
from app.models.order_draft import OrderDraft
from app.models.order_document import OrderDocument  # noqa: F401
from app.services.audit import log_event_system


class DraftServiceError(Exception):
    pass


class DraftAlreadyExistsError(DraftServiceError):
    pass


class DraftPreconditionError(DraftServiceError):
    pass


class DraftConflictError(DraftServiceError):
    pass


class DraftUploadError(DraftServiceError):
    pass


class DraftValidationError(DraftServiceError):
    def __init__(self, *, missing: list[str], source: str, hint: str):
        super().__init__("draft_validation_failed")
        self.missing = missing
        self.source = source
        self.hint = hint


@dataclass(frozen=True)
class _ClassifiedAttachment:
    attachment_id: int | None
    filename: str | None
    mime_type: str | None
    doc_code: str
    extracted_fields: dict
    warnings: list[str]
    status: str


def _require_authorized_client(
    db: Session,
    *,
    actor_user_id: int,
    authorized_client_id: int,
) -> User:
    actor = db.get(User, actor_user_id) if type(actor_user_id) is int else None
    if not can_access_client(actor, authorized_client_id, staff_only=True, db=db):
        raise DraftPreconditionError("client_resource_access_denied")
    return actor


def _require_authorized_draft(
    db: Session,
    *,
    draft: OrderDraft | None,
    actor_user_id: int,
    authorized_client_id: int,
    docs: list[DraftDocument] | None = None,
) -> int:
    actor = db.get(User, actor_user_id) if type(actor_user_id) is int else None
    try:
        client_id = require_draft_resource(db, draft, actor, docs)
    except ResourceOwnershipError as exc:
        raise DraftPreconditionError("draft_resource_access_denied") from exc
    if client_id != authorized_client_id:
        raise DraftPreconditionError("draft_resource_access_denied")
    return client_id


def create_draft_from_inbound(
    inbound_message_id: int,
    *,
    actor_user_id: int,
    authorized_client_id: int,
    force_recreate: bool = False,
) -> OrderDraft:
    with SessionLocal() as db:
        return _create_draft_from_inbound(
            db,
            inbound_message_id=inbound_message_id,
            force_recreate=force_recreate,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )


def confirm_draft(
    draft_id: int,
    overrides: dict | None = None,
    *,
    actor_user_id: int | None = None,
    db: Session | None = None,
) -> dict:
    if db is not None:
        # Caller owns commit/rollback, including the final HTTP audit.
        return _confirm_draft(db, draft_id=draft_id, overrides=overrides or {}, actor_user_id=actor_user_id)
    with SessionLocal() as owned_db:
        try:
            result = _confirm_draft(owned_db, draft_id=draft_id, overrides=overrides or {}, actor_user_id=actor_user_id)
            owned_db.commit()
            return result
        except BaseException:
            owned_db.rollback()
            raise


def create_empty_draft(client_id: int, *, actor_user_id: int) -> int:
    with SessionLocal() as db:
        return _create_empty_draft(db, client_id=client_id, actor_user_id=actor_user_id)


def reprocess_draft_document(
    draft_document_id: int,
    *,
    actor_user_id: int,
    authorized_client_id: int,
) -> dict:
    with SessionLocal() as db:
        return _reprocess_draft_document(
            db,
            draft_document_id=draft_document_id,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )


def reprocess_draft(
    draft_id: int,
    *,
    actor_user_id: int,
    authorized_client_id: int,
) -> dict:
    with SessionLocal() as db:
        return _reprocess_draft(
            db,
            draft_id=draft_id,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )


def build_draft_summary(
    draft_id: int,
    *,
    actor_user_id: int,
    authorized_client_id: int,
) -> dict:
    """
    Deterministic, no-guess summary builder.
    - Reads draft + documents
    - Aggregates extracted_fields into a single summary dict
    - Writes summary into OrderDraft.extracted_data["summary"]
    - Audit: draft_summary_built
    - Returns summary (primitive dict)
    """
    with SessionLocal() as db:
        return _build_draft_summary(
            db,
            draft_id=draft_id,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )


def apply_summary_patch(draft_id: int, summary_patch: dict, *, actor_user_id: int) -> dict:
    with SessionLocal() as db:
        return _apply_summary_patch(
            db,
            draft_id=draft_id,
            summary_patch=summary_patch,
            actor_user_id=actor_user_id,
        )


async def add_uploaded_document(
    draft_id: int,
    *,
    upload_file,
    actor_user_id: int,
    authorized_client_id: int,
) -> dict:
    with SessionLocal() as check_db:
        draft = check_db.get(OrderDraft, draft_id)
        if draft is None:
            raise DraftPreconditionError(f"draft_not_found:{draft_id}")
        _require_authorized_draft(
            check_db,
            draft=draft,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )
        from app.domain.drafts.working_sources import relation as working_relation
        if working_relation(check_db, draft.id) is not None:
            raise DraftConflictError("working_version_originals_are_references")
        if draft.status != "draft":
            raise DraftConflictError("draft_not_uploadable")
    try:
        file_meta = await save_upload(draft_id, upload_file, authorized_client_id=authorized_client_id)
    except DraftUploadStorageError as exc:
        raise DraftUploadError(str(exc)) from exc
    with SessionLocal() as db:
        return _add_uploaded_document(
            db,
            draft_id=draft_id,
            file_meta=file_meta,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )


def _create_draft_from_inbound(
    db: Session,
    *,
    inbound_message_id: int,
    force_recreate: bool,
    authorized_client_id: int,
    actor_user_id: int | None = None,
) -> OrderDraft:
    actor = None
    if actor_user_id is not None:
        actor = _require_authorized_client(
            db,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )
    inbound = (
        db.query(InboundMessage)
        .filter(
            InboundMessage.id == inbound_message_id,
            InboundMessage.client_id == authorized_client_id,
        )
        .with_for_update()
        .first()
    )
    if inbound is None:
        raise DraftPreconditionError(f"inbound_message_not_found:{inbound_message_id}")
    if actor is not None:
        try:
            if require_inbound_resource(db, inbound, actor) != authorized_client_id:
                raise ResourceOwnershipError("inbound_resource_owner_mismatch")
        except ResourceOwnershipError as exc:
            raise DraftPreconditionError("inbound_resource_access_denied") from exc

    existing_rows = (
        db.query(OrderDraft)
        .filter(OrderDraft.inbound_message_id == inbound_message_id)
        .with_for_update()
        .limit(2)
        .all()
    )
    if len(existing_rows) > 1:
        raise DraftPreconditionError("inbound_draft_owner_mismatch")
    existing = existing_rows[0] if existing_rows else None
    if existing is not None:
        data = existing.extracted_data if isinstance(existing.extracted_data, dict) else None
        if data is None or data.get("client_id") != authorized_client_id:
            raise DraftPreconditionError("inbound_draft_owner_mismatch")
        if actor_user_id is not None:
            _require_authorized_draft(
                db,
                draft=existing,
                actor_user_id=actor_user_id,
                authorized_client_id=authorized_client_id,
            )
    if existing is not None and not force_recreate:
        raise DraftAlreadyExistsError(f"draft_already_exists_for_inbound:{inbound_message_id}")
    if existing is not None and force_recreate:
        if actor_user_id is None:
            raise DraftPreconditionError("inbound_resource_access_denied")
        db.delete(existing)
        db.flush()

    attachments = (
        db.query(InboundMessageAttachment)
        .filter(InboundMessageAttachment.inbound_message_id == inbound_message_id)
        .order_by(InboundMessageAttachment.id.asc())
        .all()
    )

    classified = [_classify_attachment(a) for a in attachments]

    draft = OrderDraft(
        order_id=inbound.order_id,
        inbound_message_id=inbound_message_id,
        status="draft",
        extracted_data={"client_id": inbound.client_id, "source": "email"},
        reviewer_notes=None,
    )
    db.add(draft)
    db.flush()

    from app.services.document_pipeline import request_reprocess
    for attachment, row in zip(attachments, classified):
        path = Path(attachment.storage_path).resolve()
        try:
            key = path.relative_to(get_imap_storage_dir().resolve()).as_posix()
        except ValueError:
            raise DraftPreconditionError("inbound_attachment_storage_invalid")
        doc = DraftDocument(draft_id=draft.id, inbound_message_attachment_id=attachment.id,
                            doc_code=row.doc_code, filename=row.filename, mime_type=row.mime_type,
                            size_bytes=attachment.size, sha256=attachment.sha256, storage_key=key,
                            extracted_fields={}, status="pending")
        db.add(doc)
        db.flush()
        request_reprocess(db, doc, authorized_client_id=authorized_client_id)

    log_event_system(
        db,
        event_type="draft_created",
        client_id=inbound.client_id,
        user_id=None,
        meta_dict={
            "draft_id": draft.id,
            "inbound_message_id": inbound_message_id,
            "attachment_count": len(classified),
        },
    )

    db.refresh(draft)
    return draft


def _confirm_draft(
    db: Session,
    *,
    draft_id: int,
    overrides: dict,
    actor_user_id: int | None,
) -> dict:
    draft = (
        db.execute(
            select(OrderDraft)
            .options(selectinload(OrderDraft.documents))
            .where(OrderDraft.id == draft_id)
            .with_for_update()
        )
        .scalars()
        .first()
    )
    if draft is None:
        raise DraftPreconditionError(f"draft_not_found:{draft_id}")

    actor = db.get(User, actor_user_id) if type(actor_user_id) is int else None
    try:
        target_client_id = require_draft_resource(db, draft, actor, draft.documents)
    except ResourceOwnershipError as exc:
        raise DraftPreconditionError("draft_resource_access_denied") from exc
    requested_client = overrides.get("client_id")
    if requested_client not in (None, ""):
        if isinstance(requested_client, str) and requested_client.isdecimal():
            requested_client = int(requested_client)
        if type(requested_client) is not int or requested_client != target_client_id:
            raise DraftPreconditionError("draft_client_override_mismatch")

    from app.domain.drafts.working_sources import relation as working_relation
    if working_relation(db, draft.id) is not None:
        raise DraftConflictError("working_version_cannot_confirm_new_order_use_records")
    if draft.status == "rejected":
        raise DraftConflictError("draft_rejected")
    if draft.status == "confirmed":
        if draft.order_id is not None:
            summary_warnings = []
            if isinstance(draft.extracted_data, dict):
                summary = draft.extracted_data.get("summary")
                if isinstance(summary, dict):
                    raw = summary.get("_warnings")
                    if isinstance(raw, list):
                        summary_warnings = [item for item in raw if isinstance(item, str)]
            return {"order_id": int(draft.order_id), "client_id": target_client_id, "summary_warnings": summary_warnings}
        raise DraftConflictError("draft_confirmed_without_order_id")

    inbound: InboundMessage | None = None
    if draft.inbound_message_id is not None:
        inbound = db.query(InboundMessage).filter(InboundMessage.id == draft.inbound_message_id).first()

    missing: list[str] = []

    from app.services.document_pipeline import verified_bytes
    for document in draft.documents or []:
        try:
            if document.status in {"pending", "blocked"}:
                raise ValueError("document_not_ready")
            job = validated_draft_document_job(db, document, target_client_id,
                get_imap_storage_dir() / (document.storage_key or ""))
            verified_bytes(job)
        except (ValueError, OSError):
            missing.append(f"documents.{document.id}.scan_or_processing")

    client_id = target_client_id

    # A physical PDF can contain CMR/invoice/certificates/packing pages. A
    # source-current explicit logical invoice never changes its doc_code.
    from app.domain.document_register.order_invoice import (
        resolve_for_confirm, require_legacy_agreement, InvoiceReadinessError)
    try:
        reviewed_invoice = resolve_for_confirm(db, draft, actor_user_id)
        require_legacy_agreement(draft.documents or [], reviewed_invoice)
    except InvoiceReadinessError as exc:
        raise DraftPreconditionError(str(exc)) from exc
    invoice_doc = next((d for d in (draft.documents or []) if (d.doc_code or "").upper() in {"INV", "PROFORMA"}), None)
    if reviewed_invoice is not None:
        invoice_fields = reviewed_invoice["fields"]
    elif invoice_doc is None:
        missing.append("invoice.document")
        invoice_fields: dict = {}
    else:
        invoice_fields = invoice_doc.extracted_fields or {}

    total_amount = invoice_fields.get("total_amount")
    currency = invoice_fields.get("currency")
    invoice_date = invoice_fields.get("invoice_date") or invoice_fields.get("date")
    if total_amount in ("", None):
        missing.append("invoice.total_amount")
    if currency in ("", None):
        missing.append("invoice.currency")
    if invoice_date in ("", None):
        missing.append("invoice.invoice_date")

    effective_actor_user_id = actor.id

    if missing:
        raise DraftValidationError(
            missing=missing,
            source="draft_documents",
            hint="Provide overrides.client_id and ensure invoice/proforma extraction contains required fields.",
        )

    order = Order(
        client_id=int(client_id),
        order_no=_generate_order_no(db),
        title=_build_order_title(draft_id=draft.id, inbound=inbound),
        status="new",
        created_by_user_id=int(effective_actor_user_id),
    )
    db.add(order)
    db.flush()

    draft.order_id = order.id
    draft.status = "confirmed"
    db.flush()

    log_event_system(
        db,
        commit=False,
        event_type="draft_confirmed",
        client_id=int(client_id),
        user_id=int(effective_actor_user_id),
        meta_dict={"actor_client_id": actor.client_id, "draft_id": draft.id, "order_id": order.id, "inbound_message_id": draft.inbound_message_id,
                   **({"invoice_readiness_source": reviewed_invoice["source"]} if reviewed_invoice is not None else {})},
    )
    log_event_system(
        db,
        commit=False,
        event_type="order_created_from_draft",
        client_id=int(client_id),
        user_id=int(effective_actor_user_id),
        meta_dict={"actor_client_id": actor.client_id, "draft_id": draft.id, "order_id": order.id, "inbound_message_id": draft.inbound_message_id,
                   **({"invoice_readiness_source": reviewed_invoice["source"]} if reviewed_invoice is not None else {})},
    )

    summary_warnings = []
    if isinstance(draft.extracted_data, dict):
        summary = draft.extracted_data.get("summary")
        if isinstance(summary, dict):
            raw = summary.get("_warnings")
            if isinstance(raw, list):
                summary_warnings = [item for item in raw if isinstance(item, str)]

    return {"order_id": int(order.id), "client_id": target_client_id, "summary_warnings": summary_warnings}


def _create_empty_draft(db: Session, *, client_id: int, actor_user_id: int) -> int:
    exists = db.query(Client.id).filter(Client.id == int(client_id)).first()
    if not exists:
        raise DraftPreconditionError(f"client_not_found:{client_id}")
    _require_authorized_client(
        db,
        actor_user_id=actor_user_id,
        authorized_client_id=client_id,
    )

    draft = OrderDraft(
        order_id=None,
        inbound_message_id=None,
        status="draft",
        extracted_data={"client_id": int(client_id), "source": "upload"},
        reviewer_notes=None,
    )
    db.add(draft)
    db.flush()
    draft_id = int(draft.id)
    db.commit()

    log_event_system(
        db,
        event_type="draft_created_upload",
        client_id=int(client_id),
        user_id=int(actor_user_id),
        meta_dict={"draft_id": draft_id, "source": "upload"},
    )
    return draft_id


def _add_uploaded_document(
    db: Session,
    *,
    draft_id: int,
    file_meta: dict,
    actor_user_id: int,
    authorized_client_id: int,
) -> dict:
    draft = db.query(OrderDraft).filter(OrderDraft.id == draft_id).with_for_update().first()
    if draft is None:
        raise DraftPreconditionError(f"draft_not_found:{draft_id}")
    _require_authorized_draft(
        db,
        draft=draft,
        actor_user_id=actor_user_id,
        authorized_client_id=authorized_client_id,
    )
    from app.domain.drafts.working_sources import relation as working_relation
    if working_relation(db, draft.id) is not None:
        raise DraftConflictError("working_version_originals_are_references")
    if draft.status != "draft":
        raise DraftConflictError("draft_not_uploadable")

    # Store only an inert review row here; scan and extraction run in the worker.
    from app.services.document_pipeline import enqueue
    classified = _classify_document(filename=file_meta.get("filename"), mime_type=file_meta.get("mime_type"), extracted_text="")
    extracted_fields = {"_warnings": ["document_pending: Laukiama antivirusinės patikros ir nuskaitymo."]}

    doc = DraftDocument(
        draft_id=draft.id,
        inbound_message_attachment_id=None,
        order_document_id=None,
        doc_code=classified.doc_code,
        filename=file_meta.get("filename"),
        mime_type=file_meta.get("mime_type"),
        size_bytes=file_meta.get("size_bytes"),
        sha256=file_meta.get("sha256"),
        storage_key=file_meta.get("storage_key"),
        extracted_fields=extracted_fields,
        status="pending",
    )
    db.add(doc)
    db.flush()
    draft_document_id = int(doc.id)
    enqueue(db, file_meta["ingest_metadata"], source="draft_upload", draft_document_id=doc.id,
            client_id=(draft.extracted_data or {}).get("client_id"), actor_user_id=actor_user_id)
    filename = doc.filename
    doc_code = doc.doc_code
    status = doc.status
    db.commit()

    source_client_id = None
    if isinstance(draft.extracted_data, dict):
        source_client_id = draft.extracted_data.get("client_id")

    log_event_system(
        db,
        event_type="draft_file_uploaded",
        client_id=int(source_client_id) if source_client_id else None,
        user_id=int(actor_user_id),
        meta_dict={
            "draft_id": draft.id,
            "draft_document_id": draft_document_id,
            "filename": filename,
            "doc_code": doc_code,
            "storage_key": doc.storage_key,
            "size_bytes": doc.size_bytes,
        },
    )
    return {
        "draft_document_id": draft_document_id,
        "filename": filename,
        "doc_code": doc_code,
        "status": status,
    }


def _reprocess_draft_document(
    db: Session,
    *,
    draft_document_id: int,
    actor_user_id: int,
    authorized_client_id: int,
) -> dict:
    doc = (
        db.execute(
            select(DraftDocument)
            .options(selectinload(DraftDocument.draft))
            .where(DraftDocument.id == draft_document_id)
        )
        .scalars()
        .first()
    )
    if doc is None:
        raise DraftPreconditionError(f"draft_document_not_found:{draft_document_id}")

    draft = doc.draft
    if draft is None:
        raise DraftPreconditionError(f"draft_not_found:{doc.draft_id}")
    db.refresh(draft, with_for_update=True)
    _require_authorized_draft(
        db,
        draft=draft,
        actor_user_id=actor_user_id,
        authorized_client_id=authorized_client_id,
        docs=[doc],
    )
    from app.domain.drafts.working_sources import relation as working_relation
    if working_relation(db, draft.id) is not None:
        raise DraftConflictError("working_version_originals_are_references")
    if draft.status != "draft":
        raise DraftConflictError("draft_not_reprocessable")

    storage_key = (doc.storage_key or "").strip()
    if not storage_key:
        raise DraftPreconditionError(f"draft_document_file_not_found:{draft_document_id}")

    runtime_root = get_imap_storage_dir().resolve()
    absolute_path = (runtime_root / storage_key).resolve()
    try:
        absolute_path.relative_to(runtime_root)
    except ValueError as exc:
        raise DraftPreconditionError(f"draft_document_file_not_found:{draft_document_id}") from exc

    if not absolute_path.exists() or not absolute_path.is_file():
        raise DraftPreconditionError(f"draft_document_file_not_found:{draft_document_id}")

    from app.services.document_pipeline import request_reprocess
    try:
        request_reprocess(db, doc, authorized_client_id=authorized_client_id)
    except (ValueError, OSError) as exc:
        raise DraftPreconditionError("document_reprocess_blocked") from exc
    db.commit()

    source_client_id = None
    if isinstance(draft.extracted_data, dict):
        source_client_id = draft.extracted_data.get("client_id")

    log_event_system(
        db,
        event_type="draft_document_reprocessed",
        client_id=int(source_client_id) if source_client_id else None,
        user_id=int(actor_user_id),
        meta_dict={"draft_document_id": doc.id, "draft_id": draft.id},
    )
    return {
        "draft_document_id": int(doc.id),
        "doc_code": doc.doc_code,
        "status": doc.status,
    }


def _reprocess_draft(
    db: Session,
    *,
    draft_id: int,
    actor_user_id: int,
    authorized_client_id: int,
) -> dict:
    draft = (
        db.execute(
            select(OrderDraft)
            .options(selectinload(OrderDraft.documents))
            .where(OrderDraft.id == draft_id)
            .with_for_update()
        )
        .scalars()
        .first()
    )
    if draft is None:
        raise DraftPreconditionError(f"draft_not_found:{draft_id}")
    _require_authorized_draft(
        db,
        draft=draft,
        actor_user_id=actor_user_id,
        authorized_client_id=authorized_client_id,
        docs=list(draft.documents or []),
    )
    from app.domain.drafts.working_sources import relation as working_relation
    if working_relation(db, draft.id) is not None:
        raise DraftConflictError("working_version_originals_are_references")
    if draft.status != "draft":
        raise DraftConflictError("draft_not_reprocessable")

    document_ids = [int(doc.id) for doc in (draft.documents or [])]
    for document_id in document_ids:
        _reprocess_draft_document(
            db,
            draft_document_id=document_id,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
        )

    source_client_id = None
    if isinstance(draft.extracted_data, dict):
        source_client_id = draft.extracted_data.get("client_id")

    log_event_system(
        db,
        event_type="draft_reprocessed",
        client_id=int(source_client_id) if source_client_id else None,
        user_id=int(actor_user_id),
        meta_dict={"draft_id": int(draft.id), "document_count": len(document_ids)},
    )
    _build_draft_summary(
        db,
        draft_id=int(draft.id),
        actor_user_id=actor_user_id,
        authorized_client_id=authorized_client_id,
    )
    return {"draft_id": int(draft.id), "reprocessed": len(document_ids)}


def _normalize_scalar(value):
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    return str(value)


def _extract_single_value(*, docs: list[DraftDocument], keys: list[str], warning_key: str):
    values: list[str] = []
    seen: set[str] = set()
    for doc in docs:
        fields = doc.extracted_fields if isinstance(doc.extracted_fields, dict) else {}
        for key in keys:
            candidate = _normalize_scalar(fields.get(key))
            if candidate is not None and candidate not in seen:
                seen.add(candidate)
                values.append(candidate)
    if len(values) == 1:
        return values[0], None
    if len(values) > 1:
        return None, f"multiple_candidates:{warning_key}"
    return None, None


def _collect_distinct_values(*, docs: list[DraftDocument], keys: list[str]) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for doc in docs:
        fields = doc.extracted_fields if isinstance(doc.extracted_fields, dict) else {}
        for key in keys:
            candidate = _normalize_scalar(fields.get(key))
            if candidate is not None and candidate not in seen:
                seen.add(candidate)
                values.append(candidate)
    return values


def _build_draft_summary(
    db: Session,
    *,
    draft_id: int,
    actor_user_id: int | None,
    authorized_client_id: int | None = None,
) -> dict:
    draft = (
        db.execute(
            select(OrderDraft)
            .options(selectinload(OrderDraft.documents))
            .where(OrderDraft.id == draft_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        .scalars()
        .first()
    )
    if draft is None:
        raise DraftPreconditionError(f"draft_not_found:{draft_id}")
    if authorized_client_id is not None:
        if actor_user_id is None:
            raise DraftPreconditionError("draft_resource_access_denied")
        _require_authorized_draft(
            db,
            draft=draft,
            actor_user_id=actor_user_id,
            authorized_client_id=authorized_client_id,
            docs=list(draft.documents or []),
        )

    docs = list(draft.documents or [])
    docs_by_code: dict[str, list[DraftDocument]] = {}
    warnings_seen: set[str] = set()
    warnings: list[str] = []

    for doc in docs:
        code = (doc.doc_code or "").strip().upper()
        docs_by_code.setdefault(code, []).append(doc)
        fields = doc.extracted_fields if isinstance(doc.extracted_fields, dict) else {}
        doc_warnings = fields.get("_warnings")
        if isinstance(doc_warnings, list):
            for item in doc_warnings:
                if isinstance(item, str):
                    normalized = item.strip()
                    if normalized and normalized not in warnings_seen:
                        warnings_seen.add(normalized)
                        warnings.append(normalized)

    inv_docs = docs_by_code.get("INV", []) + docs_by_code.get("PROFORMA", [])
    packing_docs = docs_by_code.get("PACKING", [])
    cmr_docs = docs_by_code.get("CMR", [])
    awb_docs = docs_by_code.get("AWB", [])
    n760_docs = docs_by_code.get("N760", [])

    invoice_number, w = _extract_single_value(
        docs=inv_docs,
        keys=["invoice_number"],
        warning_key="invoice.invoice_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    invoice_date, w = _extract_single_value(
        docs=inv_docs,
        keys=["invoice_date", "date"],
        warning_key="invoice.invoice_date",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    total_amount, w = _extract_single_value(
        docs=inv_docs,
        keys=["total_amount"],
        warning_key="invoice.total_amount",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    currency_values = _collect_distinct_values(docs=inv_docs, keys=["currency"])
    if len(currency_values) == 1:
        currency, w = currency_values[0], None
    elif len(currency_values) > 1:
        currency, w = None, "multiple_candidates:invoice.currency"
        if "inconsistent_invoice_currency" not in warnings_seen:
            warnings_seen.add("inconsistent_invoice_currency")
            warnings.append("inconsistent_invoice_currency")
    else:
        currency, w = None, None
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    incoterm, w = _extract_single_value(
        docs=inv_docs,
        keys=["incoterm"],
        warning_key="invoice.incoterm",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    net_weight, w = _extract_single_value(
        docs=packing_docs,
        keys=["net_weight"],
        warning_key="packing.net_weight",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    gross_weight, w = _extract_single_value(
        docs=packing_docs,
        keys=["gross_weight"],
        warning_key="packing.gross_weight",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    package_count, w = _extract_single_value(
        docs=packing_docs,
        keys=["package_count"],
        warning_key="packing.package_count",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    cmr_number, w = _extract_single_value(
        docs=cmr_docs,
        keys=["cmr_number", "transport_doc_number"],
        warning_key="transport.cmr_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    awb_number, w = _extract_single_value(
        docs=awb_docs,
        keys=["awb_number", "transport_doc_number"],
        warning_key="transport.awb_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    n760_number, w = _extract_single_value(
        docs=n760_docs,
        keys=["n760_number", "transport_doc_number"],
        warning_key="transport.n760_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    eur1_number, w = _extract_single_value(
        docs=docs_by_code.get("EUR1", []),
        keys=["eur1_number", "document_number", "certificate_number"],
        warning_key="certificates.eur1_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    chedpp_number, w = _extract_single_value(
        docs=docs_by_code.get("CHEDPP", []),
        keys=["chedpp_number", "document_number", "certificate_number"],
        warning_key="certificates.chedpp_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    veterinary_cert_number, w = _extract_single_value(
        docs=docs_by_code.get("VETERINARY_CERT", []),
        keys=["veterinary_cert_number", "document_number", "certificate_number"],
        warning_key="certificates.veterinary_cert_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    phytosanitary_cert_number, w = _extract_single_value(
        docs=docs_by_code.get("PHYTOSANITARY_CERT", []),
        keys=["phytosanitary_cert_number", "document_number", "certificate_number"],
        warning_key="certificates.phytosanitary_cert_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    eu001_number, w = _extract_single_value(
        docs=docs_by_code.get("EU001", []),
        keys=["eu001_number", "document_number", "certificate_number"],
        warning_key="certificates.eu001_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    x061_number, w = _extract_single_value(
        docs=docs_by_code.get("X061", []),
        keys=["x061_number", "document_number", "certificate_number"],
        warning_key="certificates.x061_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    arrival_decl_number, w = _extract_single_value(
        docs=docs_by_code.get("ARRIVAL_DECL", []),
        keys=["arrival_decl_number", "document_number", "certificate_number"],
        warning_key="certificates.arrival_decl_number",
    )
    if w and w not in warnings_seen:
        warnings_seen.add(w)
        warnings.append(w)

    summary = {
        "invoice": {
            "invoice_number": invoice_number,
            "invoice_date": invoice_date,
            "total_amount": total_amount,
            "currency": currency,
            "incoterm": incoterm,
        },
        "packing": {
            "net_weight": net_weight,
            "gross_weight": gross_weight,
            "package_count": package_count,
        },
        "transport": {
            "cmr_number": cmr_number,
            "awb_number": awb_number,
            "n760_number": n760_number,
        },
        "certificates": {
            "eur1_number": eur1_number,
            "chedpp_number": chedpp_number,
            "veterinary_cert_number": veterinary_cert_number,
            "phytosanitary_cert_number": phytosanitary_cert_number,
            "eu001_number": eu001_number,
            "x061_number": x061_number,
            "arrival_decl_number": arrival_decl_number,
        },
        "_warnings": warnings,
    }

    payload = dict(draft.extracted_data or {})
    # Retain the staff-owned registry projection across ordinary extraction builds.
    # Consumers must still recheck its ledger/source fingerprint before using it.
    previous_summary = payload.get("summary")
    previous_register = previous_summary.get("document_register") if isinstance(previous_summary, dict) else None
    if isinstance(previous_register, dict) and previous_register.get("scope") == "document_register_human_decisions":
        summary["document_register"] = previous_register
    previous_shipment = previous_summary.get("document_shipment") if isinstance(previous_summary, dict) else None
    if isinstance(previous_shipment, dict) and previous_shipment.get("scope") == "document_register_shipment":
        # Retain reviewed work. Source/revision checks determine currentness;
        # an OCR rebuild cannot erase it or confer a new confirmation.
        summary["document_shipment"] = previous_shipment
    payload["summary"] = summary
    draft.extracted_data = payload
    db.commit()

    source_client_id = payload.get("client_id") if isinstance(payload, dict) else None
    log_event_system(
        db,
        event_type="draft_summary_built",
        client_id=int(source_client_id) if source_client_id else None,
        user_id=int(actor_user_id) if actor_user_id is not None else None,
        meta_dict={"draft_id": int(draft.id), "document_count": len(docs)},
    )
    return summary


def _apply_summary_patch(
    db: Session,
    *,
    draft_id: int,
    summary_patch: dict,
    actor_user_id: int,
) -> dict:
    draft = db.query(OrderDraft).filter(OrderDraft.id == draft_id).with_for_update().populate_existing().first()
    if draft is None:
        raise DraftPreconditionError(f"draft_not_found:{draft_id}")
    if draft.status != "draft":
        raise DraftConflictError("draft_not_patchable")
    if not isinstance(summary_patch, dict):
        raise DraftPreconditionError("invalid_summary_patch")

    data = dict(draft.extracted_data or {})
    existing_summary = data.get("summary")
    if not isinstance(existing_summary, dict):
        existing_summary = {}
    merged_summary = dict(existing_summary)
    merged_summary.update(summary_patch)
    data["summary"] = merged_summary
    draft.extracted_data = data
    db.commit()

    return {"ok": True, "keys_applied": sorted(list(summary_patch.keys()))}


def _generate_order_no(db: Session) -> str:
    year = datetime.utcnow().year
    last_id = db.execute(select(Order.id).order_by(Order.id.desc())).scalars().first()
    seq = (last_id or 0) + 1
    return f"ASS-{year}-{seq:06d}"


def _build_order_title(*, draft_id: int, inbound: InboundMessage | None) -> str:
    subject = (inbound.subject or "").strip() if inbound is not None else ""
    title = subject or f"Draft #{draft_id}"
    if len(title) > 120:
        title = title[:117].rstrip() + "..."
    return title


def _classify_attachment(attachment: InboundMessageAttachment) -> _ClassifiedAttachment:
    return _classify_document(
        attachment_id=attachment.id,
        filename=attachment.filename,
        mime_type=attachment.content_type,
        extracted_text="",
    )


def _classify_document(
    *,
    attachment_id: int | None = None,
    filename: str | None,
    mime_type: str | None,
    extracted_text: str,
) -> _ClassifiedAttachment:
    cls = classify(filename=filename, extracted_text=extracted_text)
    extractor = get_extractor(cls.doc_code.value)
    if extractor is None:
        extracted_fields: dict = {}
        warnings: list[str] = []
        status = "classified"
    else:
        if cls.doc_code.value == "INV" and Path(filename or "").suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg", ".doc", ".docx", ".xls", ".xlsx"}:
            result = extract_pdf_invoice(extracted_text)
        else:
            result = extractor.extract(extracted_text)
        extracted_fields = result.fields or {}
        warnings = result.warnings or []
        has_any_value = any(value is not None for value in extracted_fields.values())
        status = "extracted" if has_any_value else "classified"

    return _ClassifiedAttachment(
        attachment_id=attachment_id,
        filename=filename,
        mime_type=mime_type,
        doc_code=cls.doc_code.value,
        extracted_fields=extracted_fields,
        warnings=warnings,
        status=status,
    )
