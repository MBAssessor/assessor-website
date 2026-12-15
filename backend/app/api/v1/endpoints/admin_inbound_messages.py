from app.core.global_mb_policy import is_designated_global_mb_admin
from app.core.client_resource_access import can_access_client, require_inbound_resource, require_draft_resource, ResourceOwnershipError
from datetime import datetime, timezone
import re
import os
from pathlib import Path
from email.utils import parseaddr
from email.header import decode_header, make_header

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_roles
from app.models.client import Client
from app.models.client_contact import ClientContact
from app.models.client_email import ClientEmail
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.order_status_event import OrderStatusEvent
from app.models.user import User
from app.models.document_ingest import DocumentIngest
from app.services import document_pipeline as document_pipeline
from app.core.config import get_imap_storage_dir
from app.domain.inbound_status_machine import (
    ALLOWED_TRANSITIONS,
    INBOUND_STATUSES,
    validate_transition,
)
from app.schemas.inbound_message import (
    InboundAssignOrderRequest,
    InboundMessageAssignIn,
    InboundMessageDetailOut,
    InboundMessageOut,
    InboundMessageStatusUpdateIn,
)
from app.schemas.order import OrderOut
from app.services.audit import log_event
from app.utils.email_parse import build_body_preview, decode_mime_header, extract_email_body_text_from_eml

router = APIRouter()


def _load_inbound_for_mutation(db: Session, message_id: int, actor: User) -> InboundMessage:
    """Lock and authorize the current owner before an inbound-message write."""
    message = db.execute(
        select(InboundMessage)
        .where(InboundMessage.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if message is None:
        raise HTTPException(status_code=404, detail="Inbound message not found")

    if message.client_id is None:
        # Unassigned mail has no tenant that can authorize a claim. Only the
        # explicitly designated global operator may perform its first binding.
        if message.order_id is not None or not is_designated_global_mb_admin(actor):
            raise HTTPException(status_code=404, detail="Inbound message not found")
        return message

    try:
        require_inbound_resource(db, message, actor)
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=404, detail="Inbound message not found") from exc
    return message


def _require_inbound_destination(db: Session, actor: User, client_id: int, detail: str) -> None:
    if not can_access_client(actor, client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail=detail)


def _require_stable_inbound_client(message: InboundMessage, client_id: int) -> None:
    # Private source bytes keep their first tenant binding. Mutable workflow
    # fields must never turn reassignment into authorization for those bytes.
    if message.client_id is not None and message.client_id != client_id:
        raise HTTPException(status_code=409, detail="inbound_client_conflict")


def _verified_inbound_receipt(db, message):
    # Read-only reuse of the prepared/final protocol; no system-link audit or
    # hidden COMMIT may replace the explicit human operation below.
    import email
    from app.services import imap_pipeline_recovery as recovery
    from app.services.imap_ingest import ImapIngestService
    root = get_imap_storage_dir().resolve()
    try:
        raw = recovery._read(message.raw_storage_path, root, document_pipeline.MAX_MESSAGE_BYTES)
        parsed = email.message_from_bytes(raw)
        parts = list(ImapIngestService._iter_attachments(None, parsed))
        expected, identity = recovery.manifest(raw, parts)
        attachments, jobs = recovery._verify(db, message, expected, identity, root)
        final = recovery._receipt(db, recovery.FINAL, message.id)
        if (len(final) != 1 or final[0].get("manifest_sha256") != identity
                or final[0].get("provider_message_id") != message.provider_message_id
                or final[0].get("attachment_count") != len(parts)
                or any(job.client_id != message.client_id for job in jobs)):
            raise ValueError("final_receipt_required")
        recovery._verify_draft(db, message, attachments, required=bool(attachments))
    except (OSError, ValueError) as exc:
        raise HTTPException(423, "document_scan_required") from exc


def _verified_inbound_original(db, message, attachment, actor, *, lock=False):
    # Resolve actual parent ownership before touching root/path/scan content.
    if not can_access_client(actor, message.client_id, staff_only=True, db=db):
        raise HTTPException(404, "Attachment not found")
    try:
        require_inbound_resource(db, message, actor)
    except ResourceOwnershipError as exc:
        raise HTTPException(404, "Attachment not found") from exc
    query = select(DocumentIngest).where(DocumentIngest.inbound_attachment_id == attachment.id)
    if lock:
        query = query.with_for_update()
    jobs = list(db.scalars(query.limit(2)))
    if not jobs:
        raise HTTPException(423, "document_scan_required")
    if len(jobs) != 1:
        raise HTTPException(404, "Attachment not found")
    job = jobs[0]
    if (job.source != "inbound_attachment" or job.client_id != message.client_id
            or attachment.inbound_message_id != message.id
            or (job.sha256, job.size_bytes, job.storage_path, job.mime) !=
               (attachment.sha256, attachment.size, attachment.storage_path,
                attachment.content_type or "application/octet-stream")):
        raise HTTPException(404, "Attachment not found")
    if job.scan_status != "CLEAN" or job.work_status != "COMPLETE":
        raise HTTPException(423, "document_scan_required")
    try:
        filename = document_pipeline.safe_filename(attachment.filename)
    except ValueError as exc:
        raise HTTPException(423, "document_scan_required") from exc
    if (job.filename != filename or not re.fullmatch(r"[a-f0-9]{32}", job.token or "")
            or not re.fullmatch(r"[a-f0-9]{64}", job.sha256 or "")):
        raise HTTPException(404, "Attachment not found")
    root = get_imap_storage_dir().resolve()
    expected = root / "document_pipeline" / "CLEAN" / job.token / "original"
    if Path(job.storage_path) != expected:
        raise HTTPException(423, "document_scan_required")
    try:
        current = root
        for part in expected.relative_to(root).parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("invalid_storage_path")
        document_pipeline.verified_bytes(job)
    except (OSError, ValueError) as exc:
        raise HTTPException(423, "document_scan_required") from exc
    return expected, filename


def decode_rfc2047_subject(value: str | None) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw))).strip()
    except Exception:
        return raw


def _log_inbound_status_change(
    *,
    db: Session,
    request: Request,
    current_user: User,
    inbound_id: int,
    from_status: str,
    to_status: str,
) -> None:
    log_event(
        db=db,
        event_type="admin.inbound_message.status_changed",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"inbound_id": inbound_id, "from": from_status, "to": to_status},
    )


def _generate_order_no(db: Session) -> str:
    year = datetime.utcnow().year
    last_id = db.execute(select(Order.id).order_by(Order.id.desc())).scalars().first()
    seq = (last_id or 0) + 1
    return f"ASS-{year}-{seq:06d}"


_EMAIL_RE = re.compile(r"([a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,})", re.IGNORECASE)
_ORDER_NO_RE = re.compile(r"\bASS-\d{4}-\d{6}\b", re.IGNORECASE)
_ORDER_ID_RE = re.compile(r"#(\d{1,9})\b")


def _normalize_email(value: str | None) -> str:
    raw = (value or "").strip()

    # 1) Try parseaddr
    _, addr = parseaddr(raw)
    if addr:
        return addr.strip().lower()

    # 2) Token fallback: pick first token that looks like an email
    cleaned = raw.replace("<", " ").replace(">", " ").replace('"', " ").replace("'", " ")
    for token in cleaned.split():
        t = token.strip().lower()
        if "@" in t and "." in t and len(t) >= 6:
            return t

    # 3) Last resort
    return raw.lower()


def _email_domain(email: str) -> str:
    if "@" not in email:
        return ""
    return email.split("@", 1)[1].strip().lower()


def _suggest_contact_for_inbound_message(db: Session, msg: InboundMessage) -> dict:
    """
    Shared logic:
    - exact match by ClientContact.email (active)
    - exact match by ClientEmail.email (active)
      -> suggested_contact only when single match for single client (very strict)
    - domain fallback -> candidates only, no suggested auto-pick
    """
    from_email = _normalize_email(msg.from_email)
    if not from_email or "@" not in from_email:
        raise HTTPException(status_code=400, detail="Inbound message has invalid from_email")

    candidates: list[dict] = []
    suggested: dict | None = None
    strategy = "none"

    # 1) Exact email match in client_contacts (active)
    exact_rows = (
        db.execute(
            select(ClientContact).where(
                ClientContact.email == from_email,
                ClientContact.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )

    if exact_rows:
        strategy = "exact_email"
        unique_client_ids = sorted({c.client_id for c in exact_rows})

        for c in exact_rows:
            candidates.append(
                {
                    "score": 1.0,
                    "reason": "exact_email",
                    "contact": {
                        "id": c.id,
                        "client_id": c.client_id,
                        "full_name": c.full_name,
                        "email": c.email,
                        "phone": c.phone,
                        "role_title": c.role_title,
                        "is_active": c.is_active,
                    },
                }
            )

        # Strict: only suggest if exactly one row and one client
        if len(unique_client_ids) == 1 and len(exact_rows) == 1:
            suggested = candidates[0]["contact"]

    # 1b) Exact email match in client_emails (active) if no contact match
    if not exact_rows:
        exact_email_rows = (
            db.execute(
                select(ClientEmail).where(
                    ClientEmail.email == from_email,
                    ClientEmail.is_active.is_(True),
                )
            )
            .scalars()
            .all()
        )

        if exact_email_rows:
            strategy = "client_email"
            unique_client_ids = sorted({c.client_id for c in exact_email_rows})
            for ce in exact_email_rows:
                client = db.execute(select(Client).where(Client.id == ce.client_id)).scalar_one_or_none()
                candidates.append(
                    {
                        "score": 1.0,
                        "reason": "client_email",
                        "contact": {
                            "id": None,
                            "client_id": ce.client_id,
                            "full_name": client.name if client else None,
                            "email": ce.email,
                            "phone": None,
                            "role_title": None,
                            "is_active": True,
                        },
                    }
                )

            if len(unique_client_ids) == 1 and len(exact_email_rows) == 1:
                suggested = candidates[0]["contact"]

    # 2) Domain match fallback (only if no exact match)
    if not exact_rows and not suggested:
        domain = _email_domain(from_email)
        if domain:
            strategy = "domain"
            like_pattern = f"%@{domain}"
            domain_rows = (
                db.execute(
                    select(ClientContact).where(
                        ClientContact.email.like(like_pattern),
                        ClientContact.is_active.is_(True),
                    )
                )
                .scalars()
                .all()
            )

            for c in sorted(domain_rows, key=lambda x: (x.client_id, x.full_name.lower(), x.email.lower())):
                candidates.append(
                    {
                        "score": 0.6,
                        "reason": "domain",
                        "contact": {
                            "id": c.id,
                            "client_id": c.client_id,
                            "full_name": c.full_name,
                            "email": c.email,
                            "phone": c.phone,
                            "role_title": c.role_title,
                            "is_active": c.is_active,
                        },
                    }
                )

            # No suggested auto-pick for domain

    return {
        "from_email": from_email,
        "strategy": strategy,
        "suggested_contact": suggested,
        "candidates": candidates,
    }


def _suggest_order_for_inbound_message(db: Session, msg: InboundMessage) -> dict | None:
    if msg.order_id:
        current = db.execute(select(Order).where(Order.id == msg.order_id)).scalar_one_or_none()
        if current:
            return {
                "id": current.id,
                "order_no": current.order_no,
                "title": current.title,
                "status": current.status,
                "reason": "already_linked",
            }

    subject = decode_rfc2047_subject(msg.subject or "")
    subject_upper = subject.upper()

    order_no_match = _ORDER_NO_RE.search(subject_upper)
    if order_no_match:
        order_no = order_no_match.group(0).upper()
        order = db.execute(select(Order).where(Order.order_no == order_no)).scalar_one_or_none()
        if order:
            return {
                "id": order.id,
                "order_no": order.order_no,
                "title": order.title,
                "status": order.status,
                "reason": "subject_order_no",
            }

    order_id_match = _ORDER_ID_RE.search(subject_upper)
    if order_id_match:
        parsed_id = int(order_id_match.group(1))
        order = db.execute(select(Order).where(Order.id == parsed_id)).scalar_one_or_none()
        if order:
            return {
                "id": order.id,
                "order_no": order.order_no,
                "title": order.title,
                "status": order.status,
                "reason": "subject_order_id",
            }

    from_email = _normalize_email(msg.from_email)
    if from_email and "@" in from_email:
        client_email = (
            db.execute(
                select(ClientEmail).where(
                    ClientEmail.email == from_email,
                    ClientEmail.is_active.is_(True),
                )
            )
            .scalars()
            .first()
        )
        if client_email:
            latest_order = (
                db.execute(
                    select(Order)
                    .where(Order.client_id == client_email.client_id)
                    .order_by(Order.id.desc())
                )
                .scalars()
                .first()
            )
            if latest_order:
                return {
                    "id": latest_order.id,
                    "order_no": latest_order.order_no,
                    "title": latest_order.title,
                    "status": latest_order.status,
                    "reason": "sender_client_match",
                }

    return None


@router.get("/admin/inbound_messages", response_model=list[InboundMessageOut])
def admin_list_inbound_messages(
    request: Request,
    status: str | None = Query(default=None),
    needs_attention: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[InboundMessageOut]:
    if not can_access_client(current_user, current_user.client_id, staff_only=True, db=db):
        raise HTTPException(403, "Forbidden")
    stmt = select(InboundMessage)
    if not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(InboundMessage.client_id == current_user.client_id)
    if status is not None:
        if status not in INBOUND_STATUSES:
            raise HTTPException(status_code=400, detail="Invalid status")
        stmt = stmt.where(InboundMessage.status == status)

    if needs_attention:
        stmt = stmt.where(
            InboundMessage.status.in_(("new", "waiting_client")),
            InboundMessage.order_id.is_(None),
        )

    rows = db.execute(stmt.order_by(InboundMessage.id.desc())).scalars().all()
    try:
        for row in rows:
            require_inbound_resource(db, row, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(404, "Inbound owner mismatch") from exc
    message_ids = [m.id for m in rows]

    attachments_count_map: dict[int, int] = {}
    if message_ids:
        att_rows = (
            db.execute(
                select(
                    InboundMessageAttachment.inbound_message_id,
                    func.count().label("cnt"),
                )
                .where(InboundMessageAttachment.inbound_message_id.in_(message_ids))
                .group_by(InboundMessageAttachment.inbound_message_id)
            )
            .all()
        )
        attachments_count_map = {mid: int(cnt) for mid, cnt in att_rows}

    client_name_map: dict[int, str] = {}
    client_ids = sorted({m.client_id for m in rows if m.client_id is not None})
    if client_ids:
        client_rows = db.execute(select(Client.id, Client.name).where(Client.id.in_(client_ids))).all()
        client_name_map = {cid: name for cid, name in client_rows}

    out: list[dict] = []
    for msg in rows:
        suggested_contact = None
        suggested_order = None
        try:
            suggestion = _validated_contact_suggestion(msg, _suggest_contact_for_inbound_message(db=db, msg=msg))
            suggested_contact = suggestion.get("suggested_contact")
        except Exception:
            suggested_contact = None
        try:
            suggested_order = _suggest_order_for_inbound_message(db=db, msg=msg)
        except Exception:
            suggested_order = None

        body_preview = None
        if msg.status in ("new", "waiting_client") and msg.raw_storage_path:
            try:
                extracted = extract_email_body_text_from_eml(msg.raw_storage_path)
                if extracted:
                    body_preview = build_body_preview(extracted, max_len=160)
            except Exception as exc:
                if os.getenv("IMAP_POLLER_DEBUG", "0").strip().lower() in ("1", "true", "yes", "on"):
                    print(f"[inbound] body_preview extract failed: {exc}")

        msg_out = InboundMessageOut.model_validate(msg)
        decoded_from = decode_mime_header(msg_out.from_email)
        decoded_subject = decode_mime_header(msg_out.subject) if msg_out.subject else None
        msg_out = msg_out.model_copy(update={"from_email": decoded_from, "subject": decoded_subject})
        row_out = msg_out.model_dump()
        row_out["suggested_contact"] = suggested_contact
        row_out["has_suggested_contact"] = bool(suggested_contact)
        row_out["suggested_order"] = suggested_order
        row_out["has_suggested_order"] = bool(suggested_order)
        row_out["body_preview"] = body_preview or None
        row_out["attachments_count"] = attachments_count_map.get(msg.id, 0)
        row_out["client_name"] = client_name_map.get(msg.client_id) if msg.client_id else None
        out.append(row_out)

    log_event(
        db=db,
        event_type="admin.inbound_message.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"count": len(rows), "status": status, "actor_client_id": current_user.client_id, "target_client_ids": sorted({m.client_id for m in rows})},
    )

    return out


@router.get("/admin/inbound_messages/{message_id}", response_model=InboundMessageDetailOut)
def admin_get_inbound_message(
    message_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> InboundMessageDetailOut:
    msg = db.execute(select(InboundMessage).where(InboundMessage.id == message_id)).scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="Inbound message not found")

    try:
        require_inbound_resource(db, msg, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(404, "Inbound message not found") from exc
    # Validate an existing draft link before private body/attachment projection.
    from app.models.order_draft import OrderDraft
    linked_drafts = list(db.scalars(select(OrderDraft).where(OrderDraft.inbound_message_id == message_id).limit(2)))
    if len(linked_drafts) > 1:
        raise HTTPException(404, "Inbound draft ownership ambiguous")
    for linked in linked_drafts:
        try:
            if require_draft_resource(db, linked, current_user) != msg.client_id:
                raise ResourceOwnershipError("inbound_draft_owner_mismatch")
        except ResourceOwnershipError as exc:
            raise HTTPException(404, "Inbound draft owner mismatch") from exc
    attachments = (
        db.execute(
            select(InboundMessageAttachment)
            .where(InboundMessageAttachment.inbound_message_id == message_id)
            .order_by(InboundMessageAttachment.id.asc())
        )
        .scalars()
        .all()
    )

    body_text = None
    if msg.raw_storage_path:
        try:
            extracted = extract_email_body_text_from_eml(msg.raw_storage_path)
            if extracted:
                body_text = extracted[:200000]
        except Exception as exc:
            if os.getenv("IMAP_POLLER_DEBUG", "0").strip().lower() in ("1", "true", "yes", "on"):
                print(f"[inbound] body_text extract failed: {exc}")

    msg_out = InboundMessageOut.model_validate(msg)
    from app.models.order_draft import OrderDraft
    msg_out.draft_id = db.scalar(select(OrderDraft.id).where(OrderDraft.inbound_message_id == message_id).order_by(OrderDraft.id.desc()).limit(1))
    decoded_from = decode_mime_header(msg_out.from_email)
    decoded_subject = decode_mime_header(msg_out.subject) if msg_out.subject else None
    msg_out = msg_out.model_copy(update={"from_email": decoded_from, "subject": decoded_subject})

    log_event(
        db=db,
        event_type="admin.inbound_message.get",
        client_id=msg.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"message_id": message_id, "actor_client_id": current_user.client_id},
    )

    return InboundMessageDetailOut(
        message=msg_out,
        attachments=attachments,
        body_text=body_text,
    )


@router.get("/admin/inbound_messages/{message_id}/attachments/{attachment_id}/content")
def admin_get_inbound_attachment_content(
    message_id: int,
    attachment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    msg = db.execute(select(InboundMessage).where(InboundMessage.id == message_id)).scalar_one_or_none()
    if not msg or not can_access_client(current_user, msg.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Inbound message not found")

    attachment = (
        db.execute(
            select(InboundMessageAttachment).where(
                InboundMessageAttachment.id == attachment_id,
                InboundMessageAttachment.inbound_message_id == message_id,
            )
        )
        .scalars()
        .one_or_none()
    )
    if not attachment:
        raise HTTPException(status_code=404, detail="Attachment not found")

    file_path, filename = _verified_inbound_original(db, msg, attachment, current_user)
    _verified_inbound_receipt(db, msg)
    log_event(db=db, event_type="admin.inbound_message.attachment_downloaded",
              client_id=msg.client_id, user_id=current_user.id, request=request,
              meta_dict={"message_id": message_id, "attachment_id": attachment_id,
                         "sha256": attachment.sha256})
    return FileResponse(path=file_path, media_type="application/octet-stream",
                        filename=filename, content_disposition_type="attachment",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.patch("/admin/inbound_messages/{message_id}/status", response_model=InboundMessageOut)
def admin_update_inbound_message_status(
    message_id: int,
    payload: InboundMessageStatusUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> InboundMessageOut:
    msg = _load_inbound_for_mutation(db, message_id, current_user)

    from_status = msg.status
    to_status = payload.status

    if not validate_transition(from_status, to_status, msg):
        raise HTTPException(status_code=409, detail="invalid_status_transition")

    if to_status != from_status:
        msg.status = to_status
        db.commit()
        db.refresh(msg)

        _log_inbound_status_change(
            db=db,
            request=request,
            current_user=current_user,
            inbound_id=message_id,
            from_status=from_status,
            to_status=to_status,
        )

    return msg


@router.get("/admin/inbound_messages/{message_id}/suggested_contact")
def admin_get_inbound_message_suggested_contact(
    message_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> dict:
    """
    Phase 2.6: Suggestion endpoint (read-only).
    No DB writes. No auto-assign.
    """
    msg = db.execute(select(InboundMessage).where(InboundMessage.id == message_id)).scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="Inbound message not found")

    try:
        require_inbound_resource(db, msg, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(404, "Inbound message not found") from exc
    suggestion = _validated_contact_suggestion(msg, _suggest_contact_for_inbound_message(db=db, msg=msg))

    log_event(
        db=db,
        event_type="admin.inbound_message.suggestion_generated",
        client_id=msg.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "message_id": message_id,
            "actor_client_id": current_user.client_id,
            "from_email": suggestion["from_email"],
            "strategy": suggestion["strategy"],
            "candidates_count": len(suggestion["candidates"]),
            "suggested_contact_id": (suggestion["suggested_contact"] or {}).get("id"),
            "suggested_client_id": (suggestion["suggested_contact"] or {}).get("client_id"),
        },
    )

    return {
        "message_id": message_id,
        **suggestion,
    }


@router.post("/admin/inbound_messages/{message_id}/assign_suggested_contact", response_model=InboundMessageOut)
def admin_assign_suggested_contact(
    message_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> InboundMessageOut:
    """
    Phase 2.7 (confirm): DB write is allowed ONLY because it's explicit admin click.
    Uses suggestion logic and assigns ONLY when suggested_contact is present (strict exact_email single match).
    """
    msg = _load_inbound_for_mutation(db, message_id, current_user)

    suggestion = _suggest_contact_for_inbound_message(db=db, msg=msg)
    suggested = suggestion["suggested_contact"]

    if not suggested:
        raise HTTPException(
            status_code=409,
            detail="No suggested_contact to assign (requires strict exact_email single match)",
        )

    new_client_id = int(suggested["client_id"])
    _require_inbound_destination(
        db, current_user, new_client_id, "Client not found for suggested_contact"
    )
    _require_stable_inbound_client(msg, new_client_id)

    old_client_id = msg.client_id
    msg.client_id = new_client_id

    status_changed = False
    from_status = msg.status
    if msg.status == "unassigned":
        if not validate_transition(msg.status, "new", msg):
            raise HTTPException(status_code=409, detail="invalid_status_transition")
        msg.status = "new"
        status_changed = True

    db.commit()
    db.refresh(msg)

    if status_changed:
        _log_inbound_status_change(
            db=db,
            request=request,
            current_user=current_user,
            inbound_id=message_id,
            from_status=from_status,
            to_status="new",
        )

    log_event(
        db=db,
        event_type="admin.inbound_message.assign_suggested_contact",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "message_id": message_id,
            "from_email": suggestion["from_email"],
            "strategy": suggestion["strategy"],
            "suggested_contact_id": suggested.get("id"),
            "assigned_client_id": new_client_id,
            "previous_client_id": old_client_id,
        },
    )

    return msg


@router.post(
    "/admin/inbound_messages/{message_id}/create_order",
    response_model=OrderOut,
    status_code=201,
)
def admin_create_order_from_inbound(
    message_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderOut:
    msg = _load_inbound_for_mutation(db, message_id, current_user)

    if msg.order_id is not None:
        raise HTTPException(status_code=409, detail="already_linked")

    if not msg.client_id:
        raise HTTPException(status_code=409, detail="client_not_assigned")

    if msg.status not in ALLOWED_TRANSITIONS or "linked" not in ALLOWED_TRANSITIONS[msg.status]:
        raise HTTPException(status_code=409, detail="invalid_status_transition")

    title = decode_rfc2047_subject(msg.subject) or "Inbound email"
    if len(title) > 120:
        title = title[:117].rstrip() + "..."

    order = Order(
        client_id=msg.client_id,
        order_no=_generate_order_no(db),
        title=title,
        status="new",
        created_by_user_id=current_user.id,
    )
    db.add(order)
    db.flush()

    from_status = msg.status
    msg.order_id = order.id
    msg.status = "linked"

    ev = OrderStatusEvent(
        order_id=order.id,
        client_id=order.client_id,
        actor_user_id=current_user.id,
        event_type="order.created_from_inbound",
        from_status=None,
        to_status=None,
        comment=None,
    )
    db.add(ev)
    db.commit()
    db.refresh(order)

    _log_inbound_status_change(
        db=db,
        request=request,
        current_user=current_user,
        inbound_id=message_id,
        from_status=from_status,
        to_status="linked",
    )

    log_event(
        db=db,
        event_type="admin.inbound_message.create_order",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"inbound_id": message_id, "order_id": order.id, "client_id": order.client_id},
    )

    return OrderOut(
        id=order.id,
        client_id=order.client_id,
        order_no=order.order_no,
        title=order.title,
        status=order.status,
        created_at=order.created_at,
        created_by=order.created_by_user_id,
    )


@router.post("/admin/inbound_messages/{message_id}/assign", response_model=InboundMessageOut)
def admin_assign_inbound_message(
    message_id: int,
    payload: InboundMessageAssignIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> InboundMessageOut:
    msg = _load_inbound_for_mutation(db, message_id, current_user)

    if not payload.client_id and not payload.order_id and not payload.create_new_order:
        raise HTTPException(status_code=400, detail="Provide client_id or order_id or create_new_order")

    client_id = payload.client_id
    order_id = payload.order_id

    if order_id is not None:
        order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
        if not order or not can_access_client(
            current_user, order.client_id, staff_only=True, db=db
        ):
            raise HTTPException(status_code=404, detail="Order not found")
        if client_id is not None and order.client_id != client_id:
            raise HTTPException(status_code=400, detail="client_id does not match order.client_id")
        client_id = order.client_id

    if client_id is not None:
        _require_inbound_destination(db, current_user, client_id, "Client not found")
        _require_stable_inbound_client(msg, client_id)

    if payload.create_new_order:
        if not client_id:
            raise HTTPException(status_code=400, detail="client_id is required to create new order")

        title = decode_rfc2047_subject(msg.subject) or "Email order"
        new_order = Order(
            client_id=client_id,
            order_no=_generate_order_no(db),
            title=title,
            status="new",
            created_by_user_id=current_user.id,
        )
        db.add(new_order)
        db.flush()
        order_id = new_order.id

    msg.client_id = client_id
    msg.order_id = order_id
    status_changed = False
    from_status = msg.status
    if msg.status == "unassigned":
        if not validate_transition(msg.status, "new", msg):
            raise HTTPException(status_code=409, detail="invalid_status_transition")
        msg.status = "new"
        status_changed = True

    db.commit()
    db.refresh(msg)

    if status_changed:
        _log_inbound_status_change(
            db=db,
            request=request,
            current_user=current_user,
            inbound_id=message_id,
            from_status=from_status,
            to_status="new",
        )

    log_event(
        db=db,
        event_type="admin.inbound_message.assign",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"message_id": message_id, "client_id": client_id, "order_id": order_id},
    )

    return msg


@router.post("/admin/inbound_messages/{message_id}/assign_order", response_model=InboundMessageOut)
def admin_assign_inbound_message_to_order(
    message_id: int,
    payload: InboundAssignOrderRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> InboundMessageOut:
    # Use the existing attachment/document resource policy for both staff roles.
    # Resolve tenant ownership before any audit or business mutation.
    msg = db.execute(select(InboundMessage).where(InboundMessage.id == message_id)
                     .with_for_update().execution_options(populate_existing=True)).scalar_one_or_none()
    if (msg is None or type(msg.client_id) is not int
            or not can_access_client(current_user, msg.client_id, staff_only=True, db=db)):
        raise HTTPException(status_code=404, detail="Inbound message not found")

    order = db.execute(select(Order).where(Order.id == payload.order_id)
                       .with_for_update().execution_options(populate_existing=True)).scalar_one_or_none()
    if (order is None or type(order.client_id) is not int
            or order.client_id != msg.client_id
            or not can_access_client(current_user, order.client_id, staff_only=True, db=db)):
        raise HTTPException(status_code=404, detail="Order not found")

    previous_order_id = msg.order_id
    if previous_order_id is not None and previous_order_id != payload.order_id:
        raise HTTPException(status_code=409, detail="inbound_order_conflict")

    idempotent = previous_order_id == payload.order_id
    meta = {
        "message_id": message_id,
        "assigned_order_id": payload.order_id,
        "previous_order_id": previous_order_id,
        "client_id": msg.client_id,
        "actor_client_id": current_user.client_id,
    }
    if idempotent:
        meta["idempotent"] = True
    else:
        msg.order_id = payload.order_id
    try:
        # Existing log_event(commit=False) adds/flushes the audit in this
        # transaction. The caller commits assignment and audit once.
        log_event(
            db=db,
            event_type="admin.inbound_message.assign_order",
            client_id=msg.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict=meta,
            commit=False,
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    if not idempotent:
        db.refresh(msg)
    return msg


@router.post("/admin/inbound_messages/{message_id}/reprocess")
def admin_reprocess_inbound_message(
    message_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> dict:
    msg = db.execute(select(InboundMessage).where(InboundMessage.id == message_id)).scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="Inbound message not found")

    log_event(
        db=db,
        event_type="admin.inbound_message.reprocess",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"message_id": message_id, "status": "not_implemented"},
    )

    return {"ok": False, "status": "not_implemented"}


@router.post("/admin/inbound_messages/{message_id}/attach_attachments_to_order")
def admin_attach_inbound_attachments_to_order(
    message_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> dict:
    msg = db.execute(select(InboundMessage).where(InboundMessage.id == message_id)).scalar_one_or_none()
    if not msg or not can_access_client(current_user, msg.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Inbound message not found")

    if not msg.order_id:
        raise HTTPException(status_code=409, detail="not_linked")

    order = db.execute(select(Order).where(Order.id == msg.order_id)).scalar_one_or_none()
    if not order or order.client_id != msg.client_id or not can_access_client(current_user, order.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Order not found")

    rows = (
        db.execute(
            select(InboundMessageAttachment).where(
                InboundMessageAttachment.inbound_message_id == message_id,
                InboundMessageAttachment.attached_order_id.is_(None),
            )
        )
        .scalars()
        .all()
    )

    # Take all job locks before parent locks, matching worker publication.
    # Refresh attachment state after a competing committed link so retries do
    # not create another OrderDocument from the earlier unlocked snapshot.
    identities = [attachment.id for attachment in rows]
    if identities:
        list(db.scalars(select(DocumentIngest).where(
            DocumentIngest.inbound_attachment_id.in_(identities)).order_by(DocumentIngest.id).with_for_update()))
        rows = list(db.scalars(select(InboundMessageAttachment).where(
            InboundMessageAttachment.id.in_(identities)).order_by(InboundMessageAttachment.id)
            .with_for_update().execution_options(populate_existing=True)))
    msg = db.scalar(select(InboundMessage).where(InboundMessage.id == message_id)
                    .with_for_update().execution_options(populate_existing=True))
    if msg is None or not can_access_client(current_user, msg.client_id, staff_only=True, db=db) or msg.order_id != order.id:
        raise HTTPException(404, "Inbound message not found")
    order = db.scalar(select(Order).where(Order.id == msg.order_id)
                      .with_for_update().execution_options(populate_existing=True))
    if order is None or order.client_id != msg.client_id or not can_access_client(current_user, order.client_id, staff_only=True, db=db):
        raise HTTPException(404, "Order not found")
    rows = [attachment for attachment in rows if attachment.attached_order_id is None]
    if not rows:
        return {
            "ok": True,
            "inbound_id": message_id,
            "order_id": order.id,
            "attachments_total": 0,
            "attached_count": 0,
            "skipped_already_attached_count": 0,
        }

    # Validate every source before the first business write; TEMP/legacy
    # originals cannot enter orders by this older manual route either.
    for attachment in rows:
        if attachment.linked_document_id is not None:
            raise HTTPException(404, "Attachment not found")
        _verified_inbound_original(db, msg, attachment, current_user)
    if rows:
        _verified_inbound_receipt(db, msg)

    attachments_total = len(rows)
    attached_count = 0
    skipped_already_attached = 0

    for att in rows:
        if att.attached_order_id:
            skipped_already_attached += 1
            continue

        doc = OrderDocument(
            order_id=order.id,
            client_id=order.client_id,
            doc_type="other",
            filename_original=att.filename,
            mime=att.content_type or "application/octet-stream",
            size=att.size,
            sha256=att.sha256,
            storage_path=att.storage_path,
            uploaded_by_user_id=current_user.id,
        )
        db.add(doc)
        db.flush()

        att.linked_document_id = doc.id
        att.attached_order_id = order.id
        att.attached_at = datetime.now(timezone.utc)
        attached_count += 1

    ev = OrderStatusEvent(
        order_id=order.id,
        client_id=order.client_id,
        actor_user_id=current_user.id,
        event_type="order.attachments_added_from_inbound",
        from_status=None,
        to_status=None,
        comment=None,
    )
    db.add(ev)
    # Existing immediate audit COMMIT includes all links and status event.
    log_event(
        db=db,
        event_type="admin.inbound_message.attach_attachments_to_order",
        client_id=msg.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "actor_client_id": current_user.client_id,
            "inbound_id": message_id,
            "order_id": order.id,
            "attachments_total": attachments_total,
            "attached_count": attached_count,
            "skipped_already_attached_count": skipped_already_attached,
        },
    )

    return {
        "ok": True,
        "inbound_id": message_id,
        "order_id": order.id,
        "attachments_total": attachments_total,
        "attached_count": attached_count,
        "skipped_already_attached_count": skipped_already_attached,
    }


@router.post("/admin/inbound_messages/{message_id}/auto_assign_by_email", response_model=InboundMessageOut)
def admin_auto_assign_inbound_message_by_email(
    message_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> InboundMessageOut:
    msg = _load_inbound_for_mutation(db, message_id, current_user)

    from_email = _normalize_email(msg.from_email)
    if not from_email or "@" not in from_email:
        raise HTTPException(status_code=400, detail="Inbound message has invalid from_email")

    matches = (
        db.execute(
            select(ClientEmail).where(
                ClientEmail.email == from_email,
                ClientEmail.is_active.is_(True),
            )
        )
        .scalars()
        .all()
    )

    if not matches:
        raise HTTPException(status_code=404, detail="No active client_email match for from_email")

    unique_client_ids = sorted({m.client_id for m in matches})
    if len(unique_client_ids) != 1:
        raise HTTPException(status_code=409, detail="Ambiguous from_email: multiple client matches")

    new_client_id = unique_client_ids[0]
    _require_inbound_destination(db, current_user, new_client_id, "Client not found")
    _require_stable_inbound_client(msg, new_client_id)
    msg.client_id = new_client_id
    status_changed = False
    from_status = msg.status
    if msg.status == "unassigned":
        if not validate_transition(msg.status, "new", msg):
            raise HTTPException(status_code=409, detail="invalid_status_transition")
        msg.status = "new"
        status_changed = True

    db.commit()
    db.refresh(msg)

    if status_changed:
        _log_inbound_status_change(
            db=db,
            request=request,
            current_user=current_user,
            inbound_id=message_id,
            from_status=from_status,
            to_status="new",
        )

    log_event(
        db=db,
        event_type="admin.inbound_message.auto_assign_by_email",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"message_id": message_id, "assigned_client_id": msg.client_id, "from_email": from_email},
    )

    return msg


def _validated_contact_suggestion(message, suggestion):
    # Read-only projection: neither a sender-mapping change nor an assignment.
    # Even global authority cannot turn a foreign contact into this resource's
    # suggested contact. Keep existing fields only after target-client binding.
    if not isinstance(suggestion, dict) or not isinstance(suggestion.get("candidates"), list):
        raise HTTPException(404, "Suggested contact unavailable")
    contacts = []
    for candidate in suggestion["candidates"]:
        if not isinstance(candidate, dict) or not isinstance(candidate.get("contact"), dict):
            raise HTTPException(404, "Suggested contact unavailable")
        contacts.append(candidate["contact"])
    chosen = suggestion.get("suggested_contact")
    if chosen is not None:
        if not isinstance(chosen, dict):
            raise HTTPException(404, "Suggested contact unavailable")
        contacts.append(chosen)
    if any(type(c.get("client_id")) is not int or c["client_id"] != message.client_id
           or c.get("is_active") is not True for c in contacts):
        raise HTTPException(404, "Suggested contact owner mismatch")
    return suggestion
