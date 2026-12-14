from app.core.global_mb_policy import is_designated_global_mb_admin
from app.core.client_resource_access import can_access_client
from datetime import datetime
import os
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import select, desc, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_current_user, get_db, require_roles
from app.db.order_submissions_repo import (
    DEFAULT_LRN_COMPANY_CODE,
    DEFAULT_LRN_USER_CODE,
    allocate_next_lrn,
    create_submission,
    get_by_order_and_id,
    list_by_order_id,
    update_lrn,
    update_mrn,
    update_remote_poll_result,
    reject_manual_intent_collision,
)
from app.domain.submissions.state_machine import is_manual_test, ManualTestOnly
from app.em_vartai_direct_provider import EmVartaiDirectProvider
from app.models.audit_log import AuditLog
from app.models.declaration import Declaration
from app.models.declaration_submission_attempt import DeclarationSubmissionAttempt
from app.models.order import Order
from app.models.order_draft_field import OrderDraftField
from app.models.order_document import OrderDocument
from app.models.order_document_coverage import OrderDocumentCoverage
from app.models.order_goods_item import OrderGoodsItem
from app.models.order_submission import OrderSubmission
from app.models.order_status_event import OrderStatusEvent
from app.models.role import Role
from app.models.user import User
from app.schemas.order import OrderCreate, OrderOut
from app.schemas.order_draft_field import OrderDraftResponse, OrderDraftUpdateRequest
from app.schemas.order_status import ALLOWED_STATUSES, OrderStatusUpdate
from app.schemas.declaration_data import (
    DeclarationDataOut,
    DeclarationDataUpsertIn,
    ValidationIssue,
    ValidationResult,
)
from app.schemas.declaration import (
    DeclarationCreateRequest,
    DeclarationDetailOut,
    DeclarationOut,
    EmVartaiPayloadPreviewOut,
    SubmitArmStateOut,
    SubmitArmStateUpdateRequest,
    DeclarationSubmissionAttemptOut,
    DeclarationSubmitReadinessOut,
    DeclarationSubmitOut,
)
from app.schemas.order_goods_item import OrderGoodsItemCreate, OrderGoodsItemOut
from app.services.audit import log_event
from app.services.billing import ensure_billing_event_for_status
from app.services.arch01summary_reader import find_validate_for_mrn, get_arch01summary_root_default
from app.services.declaration_storage import load_declaration, save_declaration
from app.services.declaration_validation import validate_declaration
from app.services.notify import notify_created
from app.services.notifications import send_order_email  # EMAIL MVP
from app.services.order_draft_fields import upsert_order_draft_fields
from app.services.notification_templates import render_template
from app.services.avilda_gateway import upload_xml_to_avilda
from app.services.tradlog2_reader import find_ie599_for_mrn, get_tradlog2_root_default
from app.services.xml_import import import_customs_xml
from app.services.xml_generate import generate_xml_from_data_json
from app.services.imdas_ie513_validate import validate_ie513_ex
from app.services.declaration_dataset_preview import build_dataset_from_order, generated_at_iso
from app.services.declaration_xml_preview import build_declaration_xml_preview
from app.services.submission_policy import compute_submit_readiness
from app.services.submission_service import submit_declaration
from app.services.system_settings import get_submit_arm_state, set_submit_arm_state
from app.submission.registry import get_provider
from app.submission.providers.em_vartai_preview_provider import EmVartaiSoapPreviewProvider
from app.domain.submissions.providers.avilda_provider import AvildaProvider
from app.domain.order_status_machine import validate_order_status_change
from app.domain.ai.ai_engine import generate_order_suggestions

router = APIRouter()


# EMAIL MVP
class OrderNotifyEmailIn(BaseModel):
    to: EmailStr
    template: str  # "order_received" | "customs_request" | "ex1_received"


class OrderNotifyEmailPreviewIn(BaseModel):
    to: EmailStr
    template: str  # "order_received" | "customs_request" | "ex1_received"


class OrderNotifyEmailPreviewOut(BaseModel):
    subject: str
    body_text: str | None
    body_html: str | None


class OrderEmailStatusOut(BaseModel):
    order_id: int
    status: str  # "sent" | "failed" | "none"
    ts_utc: str | None = None
    to: str | None = None
    template: str | None = None
    subject: str | None = None
    error: str | None = None


class OrderAiSuggestionsOut(BaseModel):
    risk_flags: list[dict[str, Any]]
    missing_fields: list[str]
    recommendations: list[str]
    confidence: float

EMAIL_TEMPLATES = ("order_received", "customs_request", "ex1_received")


class GenerateXmlOut(BaseModel):
    message_type: str
    xml_text: str


class AvildaUploadOut(BaseModel):
    ok: bool
    status_code: int
    message_type: str


class Tradlog2ItemOut(BaseModel):
    storage_path: str
    message_type: str
    last_write_time: str
    size: int


class Tradlog2FetchOut(BaseModel):
    mrn: str
    items: list[Tradlog2ItemOut]


class DeclarationDatasetPreviewOut(BaseModel):
    order_id: int
    dataset: dict[str, Any]
    missing_fields: list[str]
    source: str
    generated_at: str


class DeclarationXmlPreviewOut(BaseModel):
    order_id: int
    message_type: str
    xml_text: str
    dataset_missing_fields: list[str]
    validation: dict[str, Any]
    source: str
    generated_at: str


class DeclarationRebuildRequest(BaseModel):
    message_type: str | None = None


class AttachMrnIn(BaseModel):
    mrn: str
    date_hint: str | None = None


class AttachLrnIn(BaseModel):
    lrn: str
    date_hint: str | None = None


class SubmissionAttemptOut(BaseModel):
    attempt_id: str
    transport: str
    status: str
    uploaded_at: str
    sha256: str
    lrn: str | None = None
    mrn: str | None = None
    date_hint: str | None = None
    last_poll_at: str | None = None
    errors_count: int = 0
    last_poll_result: dict[str, Any] | None = None


class PollRemoteOut(BaseModel):
    state: str
    attempt: SubmissionAttemptOut
    validation_report: dict[str, Any] | None = None
    tradlog2_status: dict[str, Any] | None = None


_SYSTEM_CLIENT_ID = 1


def _generate_order_no(db: Session) -> str:
    year = datetime.utcnow().year
    last_id = db.execute(select(Order.id).order_by(Order.id.desc())).scalars().first()
    seq = (last_id or 0) + 1
    return f"ASS-{year}-{seq:06d}"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _copy_into_storage(src: Path, dst: Path) -> None:
    _ensure_dir(dst.parent)
    shutil.copyfile(src, dst)


def _to_yymmdd(date_hint: str | None) -> str | None:
    raw = (date_hint or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%d")
        return parsed.strftime("%y%m%d")
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid_date_hint_format")


def _attempt_out(item: OrderSubmission) -> SubmissionAttemptOut:
    last_poll_result = item.last_result_json if isinstance(item.last_result_json, dict) else None
    errors_count = 0
    if isinstance(last_poll_result, dict):
        try:
            errors_count = int(last_poll_result.get("errors_count") or 0)
        except (TypeError, ValueError):
            errors_count = 0
    return SubmissionAttemptOut(
        attempt_id=str(item.id),
        transport=str(item.transport or "avilda"),
        status=str(item.status or ""),
        uploaded_at=(item.uploaded_at.isoformat() if item.uploaded_at else ""),
        sha256=str(item.sha256 or ""),
        lrn=(str(item.lrn) if item.lrn is not None else None),
        mrn=(str(item.mrn) if item.mrn is not None else None),
        date_hint=None,
        last_poll_at=(item.last_poll_at.isoformat() if item.last_poll_at else None),
        errors_count=errors_count,
        last_poll_result=last_poll_result,
    )


def _parse_attempt_id(attempt_id: str) -> int:
    raw = (attempt_id or "").strip()
    if not raw:
        raise HTTPException(status_code=422, detail="attempt_id_required")
    try:
        parsed = int(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid_attempt_id")
    if parsed <= 0:
        raise HTTPException(status_code=422, detail="invalid_attempt_id")
    return parsed


def _declaration_out(item: Declaration) -> DeclarationOut:
    validation = item.validation_json if isinstance(item.validation_json, dict) else {}
    dataset_missing_fields = (
        item.dataset_missing_fields_json
        if isinstance(item.dataset_missing_fields_json, list)
        else []
    )
    return DeclarationOut(
        id=int(item.id),
        parent_declaration_id=int(item.parent_declaration_id) if item.parent_declaration_id is not None else None,
        revision_no=int(item.revision_no or 1),
        order_id=int(item.order_id),
        status=str(item.status or "draft_xml"),
        submission_status=(str(item.submission_status) if item.submission_status is not None else None),
        message_type=str(item.message_type or "IE513"),
        created_at=item.created_at,
        validation_ok=bool(validation.get("ok")),
        missing_fields_count=len(dataset_missing_fields),
    )


def _declaration_submission_attempt_out(item: DeclarationSubmissionAttempt) -> DeclarationSubmissionAttemptOut:
    payload = item.result_json if isinstance(item.result_json, dict) else {}
    return DeclarationSubmissionAttemptOut(
        id=int(item.id),
        declaration_id=int(item.declaration_id),
        created_at=item.created_at,
        mode=str(item.mode or "dry_run"),
        provider=str(item.provider or "null"),
        armed_env=bool(item.armed_env),
        armed_db=bool(item.armed_db),
        ready=bool(item.ready),
        result_status=str(item.result_status or "blocked"),
        result_json=payload,
    )


def _resolve_message_type(raw: str | None, fallback: str = "IE513") -> str:
    message_type = (raw or fallback).strip().upper()
    if message_type != "IE513":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="unsupported_message_type")
    return message_type


def _build_declaration_snapshot(order: Order, draft_data: dict[str, Any]) -> tuple[dict[str, Any], list[str], str, dict[str, Any]]:
    dataset, missing_fields = build_dataset_from_order(order, draft_data)
    preview = build_declaration_xml_preview(order, draft_data)
    xml_text = str(preview.get("xml_text") or "")
    validation = preview.get("validation") if isinstance(preview.get("validation"), dict) else {"ok": True, "errors": []}
    return (
        dataset if isinstance(dataset, dict) else {},
        missing_fields if isinstance(missing_fields, list) else [],
        xml_text,
        validation if isinstance(validation, dict) else {"ok": True, "errors": []},
    )


def _submission_provider_key() -> str:
    key = (settings.SUBMISSION_PROVIDER or "null").strip().lower()
    if key in {"avilda", "em_vartai_direct", "null"}:
        return key
    return "null"


def _log_submission_status_changed(
    *,
    db: Session,
    request: Request,
    client_id: int,
    user_id: int | None,
    order_id: int,
    submission_id: int,
    from_status: str | None,
    to_status: str | None,
    reason: str,
) -> None:
    if (from_status or "") == (to_status or ""):
        return
    log_event(
        db=db,
        event_type="submission_status_changed",
        client_id=client_id,
        user_id=user_id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "submission_id": submission_id,
            "from": from_status,
            "to": to_status,
            "reason": reason,
        },
    )


@router.get("/orders/{order_id}/submission_attempts", response_model=list[SubmissionAttemptOut])
def list_submission_attempts(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[SubmissionAttemptOut]:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="order_not_found")
    attempts = list_by_order_id(db, order_id)
    log_event(
        db=db,
        event_type="submission_attempts.list",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "count": len(attempts)},
    )
    return [_attempt_out(item) for item in attempts]


@router.get("/orders", response_model=list[OrderOut])
def list_orders(
    request: Request,
    status: str | None = None,
    client_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[OrderOut]:
    stmt = select(Order)
    role_name = current_user.role.name if getattr(current_user, "role", None) else None

    global_scope = is_designated_global_mb_admin(current_user)

    # Owner policy: only admin is global; manager/client retain own client.
    if global_scope:
        if client_id is not None:
            stmt = stmt.where(Order.client_id == client_id)
    else:
        stmt = stmt.where(Order.client_id == current_user.client_id)

    if not global_scope and client_id is not None:
        stmt = stmt.where(Order.client_id == client_id)
    if not can_access_client(current_user, current_user.client_id, db=db):
        raise HTTPException(403, "Forbidden")

    if status is not None:
        stmt = stmt.where(Order.status == status)

    orders = db.execute(stmt.order_by(Order.id.desc())).scalars().all()

    if any(not can_access_client(current_user, order.client_id, db=db) for order in orders):
        raise HTTPException(404, "Order owner mismatch")
    log_event(
        db=db,
        event_type="order.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "count": len(orders),
            "filter_status": status,
            "filter_client_id": client_id if global_scope else current_user.client_id,
        },
    )

    return [
        OrderOut(
            id=o.id,
            client_id=o.client_id,
            order_no=o.order_no,
            title=o.title,
            status=o.status,
            created_at=o.created_at,
            created_by=o.created_by_user_id,
        )
        for o in orders
    ]


@router.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrderOut:
    order = Order(
        client_id=current_user.client_id,
        order_no=_generate_order_no(db),
        title=payload.title,
        status="new",
        created_by_user_id=current_user.id,
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    log_event(
        db=db,
        event_type="order.create",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order.id, "order_no": order.order_no},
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


@router.patch("/orders/{order_id}", response_model=OrderOut)
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderOut:
    if payload.status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=422, detail=f"Invalid status: {payload.status}")

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    from_status = order.status
    to_status = payload.status

    validate_order_status_change(db, order, to_status)
    if from_status == to_status:
        return OrderOut(
            id=order.id,
            client_id=order.client_id,
            order_no=order.order_no,
            title=order.title,
            status=order.status,
            created_at=order.created_at,
            created_by=order.created_by_user_id,
        )

    order.status = to_status

    ev = OrderStatusEvent(
        order_id=order.id,
        client_id=order.client_id,
        actor_user_id=current_user.id,
        event_type="status_change",
        from_status=from_status,
        to_status=to_status,
        comment=None,
    )
    db.add(ev)
    db.commit()
    db.refresh(order)

    # MVP billing events (idempotent)
    created_bev = ensure_billing_event_for_status(
        db,
        client_id=order.client_id,
        order_id=order.id,
        to_status=to_status,
        actor_user_id=current_user.id,
    )
    if created_bev:
        log_event(
            db=db,
            event_type="billing_event_created",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "order_id": order.id,
                "service_code": created_bev.service_code,
                "billing_event_id": created_bev.id,
                "to_status": to_status,
            },
        )
        log_event(
            db=db,
            event_type="billing_event.create_auto",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "order_id": order.id,
                "service_code": created_bev.service_code,
                "billing_event_id": created_bev.id,
                "to_status": to_status,
            },
        )

    # MVP notifications (log only)
    if to_status in ("waiting_client", "submitted"):
        # EMAIL MVP: when order needs client action, send customs_request to primary client user
        if to_status == "waiting_client":
            # 1) Prefer an active user with role=client for this client_id
            client_user = db.execute(
                select(User)
                .join(Role, User.role_id == Role.id)
                .where(
                    User.client_id == order.client_id,
                    User.is_active.is_(True),
                    Role.name == "client",
                )
                .order_by(User.id.asc())
                .limit(1)
            ).scalar_one_or_none()

            # 2) Fallback to order creator if no client user found
            mail_to = None
            if client_user and client_user.email:
                mail_to = client_user.email
            else:
                creator = db.execute(
                    select(User).where(
                        User.id == order.created_by_user_id,
                        User.client_id == order.client_id,
                    )
                ).scalar_one_or_none()
                if creator and creator.email:
                    mail_to = creator.email

            if mail_to:
                res = send_order_email(
                    db=db,
                    request=request,
                    client_id=order.client_id,
                    actor_user_id=current_user.id,
                    template="customs_request",
                    mail_to=mail_to,
                    order_id=order.id,
                    order_no=order.order_no,
                )

                if res.get("ok"):
                    comment = f"email: customs_request -> {mail_to}"
                else:
                    err_txt = res.get("error") or "unknown_error"
                    comment = f"email FAILED: customs_request -> {mail_to} ({err_txt})"

                db.add(
                    OrderStatusEvent(
                        order_id=order.id,
                        client_id=order.client_id,
                        actor_user_id=current_user.id,
                        event_type="comment",
                        from_status=None,
                        to_status=None,
                        comment=comment,
                    )
                )
                db.commit()

        notify_created(
            event_key=f"order.{to_status}",
            client_id=order.client_id,
            order_id=order.id,
            order_no=order.order_no,
            request=request,
            meta={"from": from_status, "to": to_status},
        )

        log_event(
            db=db,
            event_type="notify.created",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"order_id": order.id, "event_key": f"order.{to_status}"},
        )

        # Timeline: add informational comment about notify
        db.add(
            OrderStatusEvent(
                order_id=order.id,
                client_id=order.client_id,
                actor_user_id=current_user.id,
                event_type="comment",
                from_status=None,
                to_status=None,
                comment=f"notify: {to_status}",
            )
        )
        db.commit()

    log_event(
        db=db,
        event_type="order_status_changed",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order.id,
            "old_status": from_status,
            "new_status": to_status,
            "reason": payload.reason,
        },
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


@router.get("/orders/{order_id}", response_model=OrderOut)
def get_order(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrderOut:
    order = db.execute(
        select(Order).where(
            Order.id == order_id,

        )
    ).scalar_one_or_none()

    if not order or not can_access_client(current_user, order.client_id, db=db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    log_event(
        db=db,
        event_type="order.get",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, "order_id": order.id, "order_no": order.order_no},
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


@router.get("/admin/orders/{order_id}/draft", response_model=OrderDraftResponse)
def get_admin_order_draft(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderDraftResponse:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    row = db.execute(select(OrderDraftField).where(OrderDraftField.order_id == order_id)).scalar_one_or_none()
    data = row.data_json if row and isinstance(row.data_json, dict) else {}

    log_event(
        db=db,
        event_type="admin.order.draft.get",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id},
    )
    return OrderDraftResponse(
        order_id=order_id,
        data=data,
        updated_at=(row.updated_at if row else None),
        updated_by_user_id=(row.updated_by_user_id if row else None),
    )


@router.put("/admin/orders/{order_id}/draft", response_model=OrderDraftResponse)
def put_admin_order_draft(
    order_id: int,
    payload: OrderDraftUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderDraftResponse:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    row, changed_keys = upsert_order_draft_fields(
        db,
        order_id=order_id,
        data=(payload.data or {}),
        updated_by_user_id=current_user.id,
    )
    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.order.draft.update",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "changed_keys": changed_keys,
            "data_size": len(payload.data or {}),
        },
    )
    return OrderDraftResponse(
        order_id=order_id,
        data=row.data_json if isinstance(row.data_json, dict) else {},
        updated_at=row.updated_at,
        updated_by_user_id=row.updated_by_user_id,
    )


@router.post("/admin/orders/{order_id}/build_declaration_dataset_preview", response_model=DeclarationDatasetPreviewOut)
def build_admin_order_declaration_dataset_preview(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationDatasetPreviewOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    draft_row = db.execute(select(OrderDraftField).where(OrderDraftField.order_id == order_id)).scalar_one_or_none()
    draft_data = draft_row.data_json if draft_row and isinstance(draft_row.data_json, dict) else {}

    dataset, missing_fields = build_dataset_from_order(order, draft_data)
    generated_at = generated_at_iso()

    log_event(
        db=db,
        event_type="admin.order.declaration_dataset.preview_build",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "missing_fields": missing_fields,
            "missing_fields_count": len(missing_fields),
            "dataset_keys": sorted(dataset.keys()),
        },
    )
    return DeclarationDatasetPreviewOut(
        order_id=order_id,
        dataset=dataset,
        missing_fields=missing_fields,
        source="draft_fields",
        generated_at=generated_at,
    )


@router.post("/admin/orders/{order_id}/build_declaration_xml_preview", response_model=DeclarationXmlPreviewOut)
def build_admin_order_declaration_xml_preview(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationXmlPreviewOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    draft_row = db.execute(select(OrderDraftField).where(OrderDraftField.order_id == order_id)).scalar_one_or_none()
    draft_data = draft_row.data_json if draft_row and isinstance(draft_row.data_json, dict) else {}

    preview = build_declaration_xml_preview(order, draft_data)
    validation = preview.get("validation") if isinstance(preview.get("validation"), dict) else {}
    items = validation.get("items")
    validation_errors_count = (
        len([it for it in items if isinstance(it, dict) and str(it.get("severity")) == "error"])
        if isinstance(items, list)
        else 0
    )

    log_event(
        db=db,
        event_type="admin.order.declaration_xml.preview_build",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "message_type": preview.get("message_type") or "IE513",
            "validation_ok": bool(validation.get("ok")),
            "dataset_missing_fields_count": len(preview.get("dataset_missing_fields") or []),
            "validation_errors_count": validation_errors_count,
            "xml_size_bytes": len((preview.get("xml_text") or "").encode("utf-8")),
        },
    )

    return DeclarationXmlPreviewOut(
        order_id=int(preview.get("order_id") or order_id),
        message_type=str(preview.get("message_type") or "IE513"),
        xml_text=str(preview.get("xml_text") or ""),
        dataset_missing_fields=list(preview.get("dataset_missing_fields") or []),
        validation=validation if isinstance(validation, dict) else {"ok": True, "errors": []},
        source=str(preview.get("source") or "draft_fields"),
        generated_at=str(preview.get("generated_at") or generated_at_iso()),
    )


@router.post("/admin/orders/{order_id}/declarations", response_model=DeclarationOut)
def create_admin_order_declaration(
    order_id: int,
    payload: DeclarationCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    message_type = _resolve_message_type(payload.message_type, "IE513")

    draft_row = db.execute(select(OrderDraftField).where(OrderDraftField.order_id == order_id)).scalar_one_or_none()
    draft_data = draft_row.data_json if draft_row and isinstance(draft_row.data_json, dict) else {}
    dataset, missing_fields, xml_text, validation = _build_declaration_snapshot(order, draft_data)

    row = Declaration(
        parent_declaration_id=None,
        revision_no=1,
        order_id=int(order.id),
        client_id=int(order.client_id),
        message_type=message_type,
        status="draft_xml",
        submission_status="draft_xml",
        dataset_json=dataset if isinstance(dataset, dict) else {},
        dataset_missing_fields_json=missing_fields if isinstance(missing_fields, list) else [],
        xml_text=xml_text,
        validation_json=validation if isinstance(validation, dict) else {},
        created_by_user_id=int(current_user.id),
        updated_by_user_id=int(current_user.id),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.declaration.create_from_preview",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": int(order.id),
            "declaration_id": int(row.id),
            "message_type": row.message_type,
            "xml_size_bytes": len(xml_text.encode("utf-8")),
            "validation_ok": bool(validation.get("ok")) if isinstance(validation, dict) else True,
            "missing_fields_count": len(row.dataset_missing_fields_json or []),
        },
    )
    return _declaration_out(row)


@router.post("/admin/declarations/{declaration_id}/rebuild", response_model=DeclarationOut)
def rebuild_admin_declaration_revision(
    declaration_id: int,
    request: Request,
    payload: DeclarationRebuildRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationOut:
    source = db.execute(select(Declaration).where(Declaration.id == declaration_id)).scalar_one_or_none()
    if not source:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration not found")
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    root_id = int(source.parent_declaration_id or source.id)
    requested_type = payload.message_type if payload is not None else None
    message_type = _resolve_message_type(requested_type, str(source.message_type or "IE513"))

    order = db.execute(select(Order).where(Order.id == source.order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    draft_row = db.execute(select(OrderDraftField).where(OrderDraftField.order_id == order.id)).scalar_one_or_none()
    draft_data = draft_row.data_json if draft_row and isinstance(draft_row.data_json, dict) else {}
    dataset, missing_fields, xml_text, validation = _build_declaration_snapshot(order, draft_data)

    db.execute(select(Declaration.id).where(Declaration.id == root_id).with_for_update())
    max_revision = (
        db.execute(
            select(Declaration.revision_no)
            .where(
                or_(
                    Declaration.id == root_id,
                    Declaration.parent_declaration_id == root_id,
                )
            )
            .order_by(Declaration.revision_no.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    next_revision_no = int(max_revision or 1) + 1

    row = Declaration(
        parent_declaration_id=root_id,
        revision_no=next_revision_no,
        order_id=int(source.order_id),
        client_id=int(source.client_id),
        message_type=message_type,
        status="draft_xml",
        submission_status="draft_xml",
        dataset_json=dataset,
        dataset_missing_fields_json=missing_fields,
        xml_text=xml_text,
        validation_json=validation,
        created_by_user_id=int(current_user.id),
        updated_by_user_id=int(current_user.id),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.declaration.rebuild_revision",
        client_id=source.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": int(source.order_id),
            "source_declaration_id": int(source.id),
            "new_declaration_id": int(row.id),
            "root_id": root_id,
            "revision_no": int(row.revision_no),
            "message_type": row.message_type,
            "xml_size_bytes": len(xml_text.encode("utf-8")),
            "validation_ok": bool(validation.get("ok")) if isinstance(validation, dict) else True,
            "missing_fields_count": len(missing_fields),
        },
    )
    return _declaration_out(row)


@router.get("/admin/orders/{order_id}/declarations", response_model=list[DeclarationOut])
def list_admin_order_declarations(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[DeclarationOut]:
    _ = current_user
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    rows = (
        db.execute(
            select(Declaration)
            .where(Declaration.order_id == order_id)
            .order_by(Declaration.id.desc())
        )
        .scalars()
        .all()
    )
    return [_declaration_out(item) for item in rows]


@router.get("/admin/declarations/{declaration_id}", response_model=DeclarationDetailOut)
def get_admin_declaration(
    declaration_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationDetailOut:
    _ = current_user
    item = db.execute(select(Declaration).where(Declaration.id == declaration_id)).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration not found")

    out = _declaration_out(item)
    return DeclarationDetailOut(
        **out.model_dump(),
        client_id=int(item.client_id),
        dataset_json=item.dataset_json if isinstance(item.dataset_json, dict) else {},
        dataset_missing_fields=[
            str(v) for v in (item.dataset_missing_fields_json or []) if v is not None
        ],
        validation_json=item.validation_json if isinstance(item.validation_json, dict) else {},
        xml_text=str(item.xml_text or ""),
        last_submit_at=item.last_submit_at,
        last_submit_mode=(str(item.last_submit_mode) if item.last_submit_mode is not None else None),
        last_submit_provider=(str(item.last_submit_provider) if item.last_submit_provider is not None else None),
        last_submit_result_json=(
            item.last_submit_result_json if isinstance(item.last_submit_result_json, dict) else None
        ),
    )


@router.get("/admin/declarations/{declaration_id}/revisions", response_model=list[DeclarationOut])
def list_admin_declaration_revisions(
    declaration_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[DeclarationOut]:
    _ = current_user
    source = db.execute(select(Declaration).where(Declaration.id == declaration_id)).scalar_one_or_none()
    if not source:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration not found")

    root_id = int(source.parent_declaration_id or source.id)
    rows = (
        db.execute(
            select(Declaration)
            .where(
                or_(
                    Declaration.id == root_id,
                    Declaration.parent_declaration_id == root_id,
                )
            )
            .order_by(Declaration.revision_no.asc(), Declaration.id.asc())
        )
        .scalars()
        .all()
    )
    return [_declaration_out(item) for item in rows]


@router.get("/admin/system/submit_arm_state", response_model=SubmitArmStateOut)
def get_admin_submit_arm_state(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmitArmStateOut:
    _ = current_user
    state = get_submit_arm_state(db)
    return SubmitArmStateOut(
        armed=bool(state.get("armed")),
        env_master_lock=bool(settings.SUBMIT_ARMED),
        updated_at=state.get("updated_at"),
        updated_by_user_id=state.get("updated_by_user_id"),
    )


@router.put("/admin/system/submit_arm_state", response_model=SubmitArmStateOut)
def put_admin_submit_arm_state(
    payload: SubmitArmStateUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmitArmStateOut:
    state_before = get_submit_arm_state(db)
    env_master_lock = bool(settings.SUBMIT_ARMED)
    if bool(payload.armed) and not env_master_lock:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="submit_arm_env_master_lock_disabled",
        )

    state_after = set_submit_arm_state(
        db,
        armed=bool(payload.armed),
        updated_by_user_id=current_user.id,
    )
    db.commit()

    log_event(
        db=db,
        event_type="admin.system.submit_arm_state.update",
        client_id=_SYSTEM_CLIENT_ID,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "previous_armed": bool(state_before.get("armed")),
            "new_armed": bool(state_after.get("armed")),
            "env_master_lock": env_master_lock,
            "actor_user_id": current_user.id,
        },
    )

    return SubmitArmStateOut(
        armed=bool(state_after.get("armed")),
        env_master_lock=env_master_lock,
        updated_at=state_after.get("updated_at"),
        updated_by_user_id=state_after.get("updated_by_user_id"),
    )


@router.post("/admin/declarations/{declaration_id}/submit", response_model=DeclarationSubmitOut)
def submit_admin_declaration(
    declaration_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationSubmitOut:
    declaration = db.execute(select(Declaration).where(Declaration.id == declaration_id)).scalar_one_or_none()
    if not declaration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration not found")
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    provider = get_provider()
    provider_name = getattr(provider, "name", "null")
    allowed = bool(settings.ALLOW_SUBMIT)
    dry_run = True if not allowed else bool(settings.SUBMISSION_DRY_RUN)
    mode_for_attempt = "dry_run" if dry_run else "real"
    readiness = compute_submit_readiness(db, declaration, settings)
    validation_check = next((c for c in readiness.get("checks", []) if c.get("name") == "validation_ok"), None)
    validation_ok = bool(validation_check.get("ok")) if isinstance(validation_check, dict) else False
    armed_env = bool((readiness.get("policy") or {}).get("submit_armed_env"))
    armed_db = bool((readiness.get("policy") or {}).get("submit_armed_db"))
    if (not readiness.get("armed")) or (not readiness.get("ready")):
        blocked_payload = {
            "blockers": readiness.get("blockers") if isinstance(readiness.get("blockers"), list) else [],
            "readiness": readiness,
        }
        attempt = DeclarationSubmissionAttempt(
            declaration_id=int(declaration.id),
            mode=mode_for_attempt,
            provider=str(provider_name),
            armed_env=armed_env,
            armed_db=armed_db,
            ready=bool(readiness.get("ready")),
            result_status="blocked",
            result_json=blocked_payload,
        )
        declaration.submission_status = "submit_blocked"
        declaration.last_submit_at = datetime.utcnow()
        declaration.last_submit_mode = mode_for_attempt
        declaration.last_submit_provider = str(provider_name)
        declaration.last_submit_result_json = blocked_payload
        db.add(attempt)
        db.commit()
        db.refresh(attempt)

        log_event(
            db=db,
            event_type="admin.declaration.submit_attempt",
            client_id=declaration.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "declaration_id": int(declaration.id),
                "attempt_id": int(attempt.id),
                "mode": mode_for_attempt,
                "allowed": allowed,
                "validation_ok": validation_ok,
                "ready": bool(readiness.get("ready")),
                "blockers_count": len(readiness.get("blockers") or []),
                "provider": provider_name,
                "provider_ok": False,
                "provider_message": "Blocked by readiness policy",
            },
        )
        log_event(
            db=db,
            event_type="admin.declaration.submit_result.recorded",
            client_id=declaration.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "declaration_id": int(declaration.id),
                "attempt_id": int(attempt.id),
                "result_status": "blocked",
                "provider": provider_name,
                "mode": mode_for_attempt,
            },
        )
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=readiness)

    service_out = submit_declaration(declaration, dry_run=dry_run)

    mode = str(service_out.get("mode") or ("dry_run" if dry_run else "real"))
    provider_name = str(service_out.get("provider") or provider_name)
    provider_ok = bool(service_out.get("ok"))
    provider_message = str(service_out.get("message") or "")
    provider_error_code_raw = service_out.get("error_code")
    provider_error_code = str(provider_error_code_raw) if provider_error_code_raw else None
    provider_details = service_out.get("details")
    provider_details_dict = provider_details if isinstance(provider_details, dict) else None
    result_status = "success" if provider_ok else "failed"
    result_payload = {
        "provider_ok": provider_ok,
        "provider_error_code": provider_error_code,
        "provider_message": provider_message,
        "request_id": str((provider_details_dict or {}).get("request_id") or ""),
        "endpoint_url": str((provider_details_dict or {}).get("endpoint_url") or ""),
        "http_status": int((provider_details_dict or {}).get("http_status") or 0),
        "response_excerpt": str((provider_details_dict or {}).get("response_excerpt") or "")[:2000],
        "duration_ms": int((provider_details_dict or {}).get("duration_ms") or 0),
        "provider_details": provider_details_dict or {},
    }
    attempt = DeclarationSubmissionAttempt(
        declaration_id=int(declaration.id),
        mode=mode,
        provider=str(provider_name),
        armed_env=armed_env,
        armed_db=armed_db,
        ready=True,
        result_status=result_status,
        result_json=result_payload,
    )
    declaration.last_submit_at = datetime.utcnow()
    declaration.last_submit_mode = mode
    declaration.last_submit_provider = str(provider_name)
    declaration.last_submit_result_json = result_payload
    if provider_ok:
        declaration.submission_status = "submit_dry_run" if mode == "dry_run" else "submit_queued"
    else:
        declaration.submission_status = "submit_failed"
    db.add(attempt)
    db.commit()
    db.refresh(attempt)

    log_event(
        db=db,
        event_type="admin.declaration.submit_attempt",
        client_id=declaration.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "declaration_id": int(declaration.id),
            "attempt_id": int(attempt.id),
            "mode": mode,
            "allowed": allowed,
            "validation_ok": validation_ok,
            "ready": True,
            "blockers_count": 0,
            "provider": provider_name,
            "provider_ok": provider_ok,
            "provider_message": provider_message,
            "provider_error_code": provider_error_code,
            "soap_size_bytes": int((provider_details_dict or {}).get("soap_size_bytes") or 0),
        },
    )
    if mode == "real" and bool((provider_details_dict or {}).get("transport_executed")):
        log_event(
            db=db,
            event_type="admin.declaration.submit_transport.executed",
            client_id=declaration.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "declaration_id": int(declaration.id),
                "provider": provider_name,
                "endpoint_url": str((provider_details_dict or {}).get("endpoint_url") or ""),
                "http_status": int((provider_details_dict or {}).get("http_status") or 0),
                "duration_ms": int((provider_details_dict or {}).get("duration_ms") or 0),
                "request_id": str((provider_details_dict or {}).get("request_id") or ""),
            },
        )
    log_event(
        db=db,
        event_type="admin.declaration.submit_result.recorded",
        client_id=declaration.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "declaration_id": int(declaration.id),
            "attempt_id": int(attempt.id),
            "result_status": result_status,
            "provider": provider_name,
            "mode": mode,
        },
    )

    return DeclarationSubmitOut(
        declaration_id=int(declaration.id),
        mode=mode,
        allowed=allowed,
        validation_ok=validation_ok,
        provider=provider_name,
        provider_ok=provider_ok,
        provider_message=provider_message,
        provider_error_code=provider_error_code,
        provider_details=provider_details_dict,
    )


@router.get("/admin/declarations/{declaration_id}/submit_readiness", response_model=DeclarationSubmitReadinessOut)
def get_admin_declaration_submit_readiness(
    declaration_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationSubmitReadinessOut:
    declaration = db.execute(select(Declaration).where(Declaration.id == declaration_id)).scalar_one_or_none()
    if not declaration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration not found")

    readiness = compute_submit_readiness(db, declaration, settings)
    log_event(
        db=db,
        event_type="admin.declaration.submit_readiness.check",
        client_id=declaration.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "declaration_id": int(declaration.id),
            "ready": bool(readiness.get("ready")),
            "armed": bool(readiness.get("armed")),
            "blockers_count": len(readiness.get("blockers") or []),
        },
    )
    return DeclarationSubmitReadinessOut(**readiness)


@router.get(
    "/admin/declarations/{declaration_id}/submission_attempts",
    response_model=list[DeclarationSubmissionAttemptOut],
)
def list_admin_declaration_submission_attempts(
    declaration_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[DeclarationSubmissionAttemptOut]:
    _ = current_user
    declaration = db.execute(select(Declaration).where(Declaration.id == declaration_id)).scalar_one_or_none()
    if not declaration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration not found")
    rows = (
        db.execute(
            select(DeclarationSubmissionAttempt)
            .where(DeclarationSubmissionAttempt.declaration_id == declaration_id)
            .order_by(DeclarationSubmissionAttempt.id.desc())
            .limit(100)
        )
        .scalars()
        .all()
    )
    return [_declaration_submission_attempt_out(item) for item in rows]


@router.post(
    "/admin/declarations/{declaration_id}/em_vartai_payload_preview",
    response_model=EmVartaiPayloadPreviewOut,
)
def build_admin_declaration_em_vartai_payload_preview(
    declaration_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> EmVartaiPayloadPreviewOut:
    _ = current_user
    if not settings.EM_VARTAI_STUB_ENABLED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="em_vartai_stub_disabled")

    declaration = db.execute(select(Declaration).where(Declaration.id == declaration_id)).scalar_one_or_none()
    if not declaration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration not found")
    if str(declaration.status or "") != "draft_xml":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="declaration_status_not_previewable")
    if not str(declaration.xml_text or "").strip():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="declaration_xml_missing")

    provider = EmVartaiSoapPreviewProvider()
    out = provider.build_payload_preview(declaration)

    log_event(
        db=db,
        event_type="admin.declaration.em_vartai.payload_preview_build",
        client_id=declaration.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "declaration_id": int(declaration.id),
            "message_type": str(declaration.message_type or ""),
            "operation": str(out.get("operation") or ""),
            "soap_action": str(out.get("soap_action") or ""),
            "xml_size_bytes": int(out.get("xml_size_bytes") or 0),
            "soap_size_bytes": int(out.get("soap_size_bytes") or 0),
            "provider": provider.name,
        },
    )
    return EmVartaiPayloadPreviewOut(**out)


@router.get("/orders/{order_id}/ai", response_model=dict[str, OrderAiSuggestionsOut])
def get_order_ai_suggestions(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, OrderAiSuggestionsOut]:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    role_name = current_user.role.name if getattr(current_user, "role", None) else None
    if role_name not in ("admin", "manager") and order.client_id != current_user.client_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    suggestions = generate_order_suggestions(db, order_id)
    suggestion_count = (
        len(suggestions.get("risk_flags") or [])
        + len(suggestions.get("missing_fields") or [])
        + len(suggestions.get("recommendations") or [])
    )

    log_event(
        db=db,
        event_type="ai_suggestion_generated",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "suggestion_count": suggestion_count},
    )

    return {"suggestions": OrderAiSuggestionsOut(**suggestions)}


@router.get("/orders/{order_id}/email_status", response_model=OrderEmailStatusOut)
def get_order_email_status(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrderEmailStatusOut:
    # Load order (for client_id + RBAC)
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    role_name = current_user.role.name if getattr(current_user, "role", None) else None

    # RBAC: admin/manager can read any; client only own client_id
    if role_name not in ("admin", "manager"):
        if order.client_id != current_user.client_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    # Fetch recent email audit logs for this client, newest first.
    # We first narrow by event_type + client_id and a cheap LIKE on meta_json,
    # then parse JSON and verify order_id precisely.
    rows = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.client_id == order.client_id)
            .where(AuditLog.event_type.in_(("email.sent", "email.failed")))
            .where(AuditLog.meta_json.is_not(None))
            .where(AuditLog.meta_json.like(f'%\"order_id\": {order_id}%'))
            .order_by(desc(AuditLog.id))
            .limit(20)
        )
        .scalars()
        .all()
    )

    best: AuditLog | None = None
    best_meta: dict | None = None

    for r in rows:
        try:
            meta = json.loads(r.meta_json) if r.meta_json else None
        except Exception:
            continue

        # Our email_service writes: {"meta": {"order_id": ...}} (and also "template", "to", "subject"...)
        found_order_id = None
        if isinstance(meta, dict):
            inner = meta.get("meta")
            if isinstance(inner, dict):
                found_order_id = inner.get("order_id")
            if found_order_id is None:
                found_order_id = meta.get("order_id")

        if found_order_id == order_id:
            best = r
            best_meta = meta
            break

    if not best:
        return OrderEmailStatusOut(order_id=order_id, status="none")

    # Extract fields for UI
    to_email = best_meta.get("to") if isinstance(best_meta, dict) else None
    template = best_meta.get("template") if isinstance(best_meta, dict) else None
    subject = best_meta.get("subject") if isinstance(best_meta, dict) else None
    error = best_meta.get("error") if isinstance(best_meta, dict) else None

    return OrderEmailStatusOut(
        order_id=order_id,
        status="sent" if best.event_type == "email.sent" else "failed",
        ts_utc=best.ts_utc.isoformat() if getattr(best, "ts_utc", None) else None,
        to=to_email,
        template=template,
        subject=subject,
        error=error,
    )


@router.get("/orders/{order_id}/declaration_data", response_model=DeclarationDataOut)
def get_declaration_data(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DeclarationDataOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    role_name = current_user.role.name if getattr(current_user, "role", None) else None

    # RBAC: admin/manager can read any; client only own client_id
    if role_name not in ("admin", "manager"):
        if order.client_id != current_user.client_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    stored = load_declaration(order_id)
    if not stored:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration data not found")

    # Determine validation level by order status, validate on read (non-persistent)
    v = validate_declaration(message_type=stored.message_type, data_json=stored.data_json, order_status=order.status)

    log_event(
        db=db,
        event_type="declaration_data.get",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "message_type": stored.message_type, "validation_status": v.status},
    )

    return DeclarationDataOut(
        order_id=order_id,
        message_type=stored.message_type,
        data_json=stored.data_json,
        validation=v,
        updated_at=stored.updated_at,
        updated_by=stored.updated_by,
    )


@router.put("/orders/{order_id}/declaration_data", response_model=DeclarationDataOut)
def put_declaration_data(
    order_id: int,
    payload: DeclarationDataUpsertIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationDataOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    stored = save_declaration(order_id, payload.message_type, payload.data_json, current_user.id)

    # validate after save (non-blocking; status in response)
    v = validate_declaration(message_type=stored.message_type, data_json=stored.data_json, order_status=order.status)

    log_event(
        db=db,
        event_type="declaration_data.put",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "message_type": stored.message_type,
            "validation_status": v.status,
            "validation_level": v.level,
            "issues_count": len(v.issues),
        },
    )

    return DeclarationDataOut(
        order_id=order_id,
        message_type=stored.message_type,
        data_json=stored.data_json,
        validation=v,
        updated_at=stored.updated_at,
        updated_by=stored.updated_by,
    )


@router.post("/orders/{order_id}/declaration_data/validate", response_model=ValidationResult)
def validate_declaration_data(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ValidationResult:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    stored = load_declaration(order_id)
    if not stored:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration data not found")

    data_json = dict(stored.data_json or {})

    goods_items = (
        db.execute(
            select(OrderGoodsItem)
            .where(OrderGoodsItem.order_id == order_id)
            .order_by(OrderGoodsItem.line_no.asc())
        )
        .scalars()
        .all()
    )
    if goods_items:
        mapped_items = []
        for gi in goods_items:
            hs = (gi.hs_code or "").strip() or None
            hs_sub = hs[:4] if hs and len(hs) >= 4 else None
            mapped_items.append(
                {
                    "goods_item_number": str(gi.line_no),
                    "description": gi.description,
                    "commodity_code": {
                        "cn_code": hs,
                        "hs_subheading": hs_sub,
                    },
                    "masses": {
                        "gross": gi.gross_weight_kg,
                        "net": gi.net_weight_kg,
                    },
                    "country_of_origin": gi.origin_country_code,
                    "procedure": {"requested": "", "previous": ""},
                    "packaging": [],
                }
            )
        data_json["items"] = mapped_items

    if stored.message_type == "IE513":
        gen = generate_xml_from_data_json(message_type=stored.message_type, data_json=data_json)
        xml_v = validate_ie513_ex(gen.xml_text)
        issues = []
        for e in xml_v.get("errors", []):
            issues.append(
                ValidationIssue(
                    code=e.get("code", "IE513.XML_VALIDATION"),
                    json_path=e.get("path", "/"),
                    severity="warn" if e.get("severity") == "warn" else "error",
                    message_lt=e.get("message", "XML validation error"),
                )
            )
        status_val = "invalid" if any(i.severity == "error" for i in issues) else "valid"
        v = ValidationResult(level="draft", status=status_val, issues=issues)
    else:
        v = validate_declaration(message_type=stored.message_type, data_json=data_json, order_status=order.status)

    log_event(
        db=db,
        event_type="declaration_data.validate",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "message_type": stored.message_type,
            "validation_status": v.status,
            "validation_level": v.level,
            "errors": len(v.errors),
            "warnings": len(v.warnings),
        },
    )

    return v


@router.get("/orders/{order_id}/goods_items", response_model=list[OrderGoodsItemOut])
def list_goods_items(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin")),
) -> list[OrderGoodsItemOut]:
    order = db.execute(select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    items = (
        db.execute(
            select(OrderGoodsItem)
            .where(OrderGoodsItem.order_id == order_id)
            .order_by(OrderGoodsItem.line_no.asc())
        )
        .scalars()
        .all()
    )
    return [OrderGoodsItemOut.model_validate(i) for i in items]


@router.post("/orders/{order_id}/goods_items", response_model=OrderGoodsItemOut)
def create_goods_item(
    order_id: int,
    payload: OrderGoodsItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin")),
) -> OrderGoodsItemOut:
    order = db.execute(select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    item = OrderGoodsItem(
        order_id=order_id,
        line_no=payload.line_no,
        description=payload.description,
        hs_code=payload.hs_code,
        net_weight_kg=payload.net_weight_kg,
        gross_weight_kg=payload.gross_weight_kg,
        origin_country_code=payload.origin_country_code,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return OrderGoodsItemOut.model_validate(item)

@router.post("/orders/{order_id}/declaration_data/import_xml", response_model=DeclarationDataOut)
async def import_declaration_xml(
    order_id: int,
    request: Request,
    file: UploadFile = File(...),
    message_type: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DeclarationDataOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    raw = await file.read()
    try:
        imported = import_customs_xml(raw, override_message_type=message_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid XML")

    stored = save_declaration(order_id, imported.message_type, imported.data_json, current_user.id)

    v = validate_declaration(message_type=stored.message_type, data_json=stored.data_json, order_status=order.status)

    log_event(
        db=db,
        event_type="declaration_data.import_xml",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "filename": file.filename,
            "message_type": stored.message_type,
            "validation_status": v.status,
            "validation_level": v.level,
            "issues_count": len(v.issues),
        },
    )

    return DeclarationDataOut(
        order_id=order_id,
        message_type=stored.message_type,
        data_json=stored.data_json,
        validation=v,
        updated_at=stored.updated_at,
        updated_by=stored.updated_by,
    )


@router.post("/orders/{order_id}/declaration_data/generate_xml", response_model=GenerateXmlOut)
def generate_declaration_xml(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> GenerateXmlOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    stored = load_declaration(order_id)
    if not stored:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration data not found")

    data_json = dict(stored.data_json or {})

    # If goods items exist in DB, use them for IE513 generation
    goods_items = (
        db.execute(
            select(OrderGoodsItem)
            .where(OrderGoodsItem.order_id == order_id)
            .order_by(OrderGoodsItem.line_no.asc())
        )
        .scalars()
        .all()
    )
    if goods_items:
        mapped_items = []
        for gi in goods_items:
            hs = (gi.hs_code or "").strip() or None
            hs_sub = hs[:4] if hs and len(hs) >= 4 else None
            mapped_items.append(
                {
                    "goods_item_number": str(gi.line_no),
                    "description": gi.description,
                    "commodity_code": {
                        "cn_code": hs,
                        "hs_subheading": hs_sub,
                    },
                    "masses": {
                        "gross": gi.gross_weight_kg,
                        "net": gi.net_weight_kg,
                    },
                    "country_of_origin": gi.origin_country_code,
                    "procedure": {"requested": "", "previous": ""},
                    "packaging": [],
                }
            )
        data_json["items"] = mapped_items

    try:
        gen = generate_xml_from_data_json(message_type=stored.message_type, data_json=data_json)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    log_event(
        db=db,
        event_type="declaration_data.generate_xml",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "message_type": stored.message_type},
    )

    return GenerateXmlOut(message_type=gen.message_type, xml_text=gen.xml_text)


@router.post("/orders/{order_id}/declaration_data/avilda_upload", response_model=AvildaUploadOut)
async def avilda_upload_declaration_xml(
    order_id: int,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> AvildaUploadOut:
    """
    FAZ? 1:
    - Sugeneruoja iMDAS XML i? esamo declaration_data (kaip /generate_xml)
    - ?kelia XML ? Avild? per LAN storage API:
        POST http://server-as:8085/api/muitinelan/storage/upload
      (patvirtinta tavo testu: HTTP 200 be auth)
    """
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    stored = load_declaration(order_id)
    if not stored:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration data not found")

    try:
        gen = generate_xml_from_data_json(message_type=stored.message_type, data_json=stored.data_json)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    xml_bytes = gen.xml_text.encode("utf-8")
    provider_key = _submission_provider_key()
    try:
        reject_manual_intent_collision(db, order_id=order_id, xml_sha256=_sha256_bytes(xml_bytes),
            idempotency_key=((idempotency_key or '').strip() or None))
    except ManualTestOnly as exc:
        raise HTTPException(409, 'BAP_ONE_XML_MANUAL_ONLY') from exc

    def _provider_audit(event_type: str, meta: dict[str, Any]) -> None:
        log_event(
            db=db,
            event_type=event_type,
            client_id=order.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"order_id": order_id, "provider_key": provider_key, **meta},
        )

    if provider_key == "em_vartai_direct":
        provider = EmVartaiDirectProvider()
        try:
            provider.submit(xml_bytes, correlation_hint=str(order_id), audit=_provider_audit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    lrn_info = allocate_next_lrn(
        db,
        company_code=DEFAULT_LRN_COMPANY_CODE,
        user_code=DEFAULT_LRN_USER_CODE,
    )
    log_event(
        db=db,
        event_type="LRN_AUTO_GENERATED",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "yy": lrn_info.get("yy"),
            "user_code": lrn_info.get("user_code"),
            "seq": lrn_info.get("seq"),
            "lrn": lrn_info.get("lrn"),
        },
    )

    try:
        upload_result = await upload_xml_to_avilda(xml_bytes=xml_bytes, filename="declaration.xml")
    except Exception as e:
        log_event(
            db=db,
            event_type="declaration_data.avilda_upload",
            client_id=order.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "order_id": order_id,
                "message_type": gen.message_type,
                "ok": False,
                "status_code": 0,
                "error": str(e),
            },
        )
        raise HTTPException(status_code=502, detail=f"Avilda upload failed: {e}")

    ok = bool(upload_result.ok)

    log_event(
        db=db,
        event_type="declaration_data.avilda_upload",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "message_type": gen.message_type,
            "ok": ok,
            "status_code": int(upload_result.status_code),
        },
    )

    if not ok:
        # NOTE: nera?om viso body ? log? (gali b?ti sensitive). Gr??inam tik trump? snippet.
        raise HTTPException(
            status_code=502,
            detail=f"Avilda upload failed: HTTP {upload_result.status_code}. {upload_result.body_snippet}",
        )

    for _ in range(3):
        try:
            attempt = create_submission(
                db,
                order_id=order_id,
                transport=provider_key,
                status="submitted_pending_mrn",
                sha256=_sha256_bytes(xml_bytes),
                lrn=str(lrn_info.get("lrn") or ""),
                idempotency_key=((idempotency_key or "").strip() or None),
                uploaded_at=datetime.utcnow(),
            )
            db.commit()
            break
        except IntegrityError:
            db.rollback()
            lrn_info = allocate_next_lrn(
                db,
                company_code=DEFAULT_LRN_COMPANY_CODE,
                user_code=DEFAULT_LRN_USER_CODE,
            )
    else:
        raise HTTPException(status_code=409, detail="lrn_generation_conflict")

    log_event(
        db=db,
        event_type="AVILDA_UPLOAD_REQUESTED",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "attempt_id": str(attempt.id),
            "status": attempt.status,
            "sha256": attempt.sha256,
        },
    )

    return AvildaUploadOut(ok=True, status_code=int(upload_result.status_code), message_type=gen.message_type)


@router.post("/orders/{order_id}/submissions/{attempt_id}/attach_mrn", response_model=SubmissionAttemptOut)
def attach_submission_mrn(
    order_id: int,
    attempt_id: str,
    payload: AttachMrnIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionAttemptOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="order_not_found")
    parsed_attempt_id = _parse_attempt_id(attempt_id)
    attempt = get_by_order_and_id(db, order_id, parsed_attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="attempt_not_found")

    mrn = (payload.mrn or "").strip()
    if is_manual_test(attempt):
        raise HTTPException(409, 'BAP_ONE_XML_MANUAL_ONLY')
    if not mrn:
        raise HTTPException(status_code=422, detail="mrn_required")
    if len(mrn) > 64:
        raise HTTPException(status_code=422, detail="mrn_too_long")

    _to_yymmdd(payload.date_hint)
    prev_status = str(attempt.status or "")
    attempt = update_mrn(db, attempt, mrn=mrn)
    db.commit()
    _log_submission_status_changed(
        db=db,
        request=request,
        client_id=order.client_id,
        user_id=current_user.id,
        order_id=order_id,
        submission_id=attempt.id,
        from_status=prev_status,
        to_status=str(attempt.status or ""),
        reason="attach_mrn",
    )
    log_event(
        db=db,
        event_type="MRN_ATTACHED",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "attempt_id": str(attempt.id),
            "mrn": mrn,
            "date_hint": payload.date_hint,
            "status": attempt.status,
        },
    )
    return _attempt_out(attempt)


@router.post("/orders/{order_id}/submissions/{attempt_id}/attach_lrn", response_model=SubmissionAttemptOut)
def attach_submission_lrn(
    order_id: int,
    attempt_id: str,
    payload: AttachLrnIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionAttemptOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="order_not_found")
    parsed_attempt_id = _parse_attempt_id(attempt_id)
    attempt = get_by_order_and_id(db, order_id, parsed_attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="attempt_not_found")

    lrn = (payload.lrn or "").strip()
    if is_manual_test(attempt):
        raise HTTPException(409, 'BAP_ONE_XML_MANUAL_ONLY')
    if not lrn:
        raise HTTPException(status_code=422, detail="lrn_required")
    if len(lrn) > 64:
        raise HTTPException(status_code=422, detail="lrn_too_long")

    _to_yymmdd(payload.date_hint)
    prev_status = str(attempt.status or "")
    attempt = update_lrn(db, attempt, lrn=lrn)
    db.commit()
    _log_submission_status_changed(
        db=db,
        request=request,
        client_id=order.client_id,
        user_id=current_user.id,
        order_id=order_id,
        submission_id=attempt.id,
        from_status=prev_status,
        to_status=str(attempt.status or ""),
        reason="attach_lrn",
    )
    log_event(
        db=db,
        event_type="LRN_ATTACHED",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "attempt_id": str(attempt.id),
            "lrn": lrn,
            "date_hint": payload.date_hint,
            "status": attempt.status,
        },
    )
    return _attempt_out(attempt)


@router.post("/orders/{order_id}/submissions/{attempt_id}/poll_remote", response_model=PollRemoteOut)
def poll_submission_remote(
    order_id: int,
    attempt_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> PollRemoteOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="order_not_found")
    parsed_attempt_id = _parse_attempt_id(attempt_id)
    attempt = get_by_order_and_id(db, order_id, parsed_attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="attempt_not_found")
    if is_manual_test(attempt):
        raise HTTPException(409, 'BAP_ONE_XML_MANUAL_ONLY')
    mrn = (attempt.mrn or "").strip()
    lrn = (attempt.lrn or "").strip()
    if not mrn and not lrn:
        raise HTTPException(status_code=422, detail="identifier_required")

    date_hint = None
    yymmdd = _to_yymmdd(str(date_hint) if date_hint is not None else None)
    provider_key = _submission_provider_key()
    provider = AvildaProvider() if provider_key == "avilda" else EmVartaiDirectProvider()

    def _audit(event_type: str, meta: dict[str, Any]) -> None:
        log_event(
            db=db,
            event_type=event_type,
            client_id=order.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"order_id": order_id, "attempt_id": str(attempt.id), **meta},
        )

    _audit(
        "REMOTE_POLL_REQUESTED",
        {"mrn": mrn or None, "lrn": lrn or None, "date_hint": date_hint, "provider_key": provider_key},
    )

    if provider_key == "em_vartai_direct":
        try:
            provider.validate("", schema_profile="remote_poll", audit=_audit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    pre_resolved_tradlog2 = None
    if mrn:
        _audit("REMOTE_POLL_BY_MRN", {"mrn": mrn})
    else:
        _audit("REMOTE_POLL_BY_LRN", {"lrn": lrn})
        resolved = provider.derive_mrn_from_lrn(lrn, date_hint=yymmdd, audit=_audit)
        if resolved is None:
            prev_status = str(attempt.status or "")
            _audit("REMOTE_POLL_NOT_FOUND", {"lrn": lrn, "reason": "mrn_not_derived"})
            updated_attempt = update_remote_poll_result(
                db,
                attempt,
                validation_found=False,
                validation_ok=None,
                errors_count=0,
                tradlog2_found=False,
            )
            db.commit()
            _log_submission_status_changed(
                db=db,
                request=request,
                client_id=order.client_id,
                user_id=current_user.id,
                order_id=order_id,
                submission_id=updated_attempt.id,
                from_status=prev_status,
                to_status=str(updated_attempt.status or ""),
                reason="poll_remote_not_found",
            )
            return PollRemoteOut(
                state=str(updated_attempt.status or "lrn_attached"),
                attempt=_attempt_out(updated_attempt),
                validation_report=None,
                tradlog2_status=None,
            )
        mrn, pre_resolved_tradlog2 = resolved
        prev_status = str(attempt.status or "")
        updated_mrn = update_mrn(db, attempt, mrn=mrn)
        db.commit()
        attempt = updated_mrn
        _log_submission_status_changed(
            db=db,
            request=request,
            client_id=order.client_id,
            user_id=current_user.id,
            order_id=order_id,
            submission_id=attempt.id,
            from_status=prev_status,
            to_status=str(attempt.status or ""),
            reason="mrn_derived_from_lrn",
        )
        _audit("MRN_DERIVED_FROM_LRN", {"lrn": lrn, "mrn": mrn})
        _audit("REMOTE_POLL_BY_MRN", {"mrn": mrn, "source": "derived_from_lrn"})

    validation_report = provider.poll_validate(mrn, date_hint=yymmdd, audit=_audit)
    tradlog2_status = pre_resolved_tradlog2 or provider.poll_tradlog2(mrn, date_hint=yymmdd, audit=_audit)

    if validation_report is None and tradlog2_status is None:
        _audit("REMOTE_POLL_NOT_FOUND", {"mrn": mrn, "date_hint": date_hint})

    prev_status = str(attempt.status or "")
    updated_attempt = update_remote_poll_result(
        db,
        attempt,
        validation_found=(validation_report is not None),
        validation_ok=(validation_report.ok if validation_report is not None else None),
        errors_count=(len(validation_report.errors) if validation_report is not None else 0),
        tradlog2_found=(tradlog2_status is not None and tradlog2_status.found),
    )
    db.commit()
    _log_submission_status_changed(
        db=db,
        request=request,
        client_id=order.client_id,
        user_id=current_user.id,
        order_id=order_id,
        submission_id=updated_attempt.id,
        from_status=prev_status,
        to_status=str(updated_attempt.status or ""),
        reason="poll_remote_result",
    )

    return PollRemoteOut(
        state=str(updated_attempt.status or "mrn_attached"),
        attempt=_attempt_out(updated_attempt),
        validation_report=(
            {
                "ok": validation_report.ok,
                "errors": validation_report.errors,
                "status": validation_report.status,
                "report_date": validation_report.report_date,
                "source_file": validation_report.source_file,
            }
            if validation_report is not None
            else None
        ),
        tradlog2_status=(
            {
                "found": tradlog2_status.found,
                "source_file": tradlog2_status.source_file,
                "message_type": tradlog2_status.message_type,
            }
            if tradlog2_status is not None
            else None
        ),
    )


@router.post("/orders/{order_id}/documents/attach_tradlog2_ie599")
def attach_tradlog2_ie599_as_document(
    order_id: int,
    request: Request,
    date: str | None = Query(default=None, description="YYMMDD folder in TRADLOG2"),
    limit: int = Query(default=10, ge=1, le=50),
    dry_run: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> dict:
    """
    Phase 2.1:
    - Read TRADLOG2 (read-only)
    - Find IE599 by MRN in filename
    - Attach as OrderDocument (doc_type=ex1, source=customs)
    """
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    stored = load_declaration(order_id)
    if not stored:
        raise HTTPException(status_code=404, detail="Declaration data not found")

    mrn = (stored.data_json or {}).get("declaration", {}).get("mrn") or ""
    if not mrn:
        raise HTTPException(status_code=400, detail="MRN not found in declaration_data")

    tradlog2_root = get_tradlog2_root_default()
    matches = find_ie599_for_mrn(tradlog2_root=tradlog2_root, mrn=mrn, yymmdd=date, limit=limit)

    if dry_run:
        return {
            "status": "dry_run",
            "mrn": mrn,
            "tradlog2_root": tradlog2_root,
            "found": [
                {"filename": m.filename, "path": str(m.file_path), "sha256": m.sha256}
                for m in matches
            ],
        }

    if not matches:
        return {"status": "ok", "mrn": mrn, "attached": 0, "skipped": 0, "reason": "no_matches"}

    attached = 0
    skipped = 0
    results: list[dict] = []
    pending_audit_events: list[dict] = []
    pending_audit_events: list[dict] = []

    storage_root = Path(__file__).resolve().parents[4] / "storage"

    for m in matches:
        existing = (
            db.execute(
                select(OrderDocument).where(
                    OrderDocument.order_id == order.id,
                    OrderDocument.client_id == order.client_id,
                    OrderDocument.sha256 == m.sha256,
                )
            )
            .scalars()
            .first()
        )
        if existing:
            skipped += 1
            results.append({"filename": m.filename, "status": "skipped", "reason": "already_attached"})
            continue

        dst_path = storage_root / str(order.client_id) / "orders" / str(order.id) / m.sha256 / m.filename
        _copy_into_storage(m.file_path, dst_path)

        doc = OrderDocument(
            order_id=order.id,
            client_id=order.client_id,
            doc_type="ex1",
            filename_original=m.filename,
            mime="application/xml",
            size=dst_path.stat().st_size,
            sha256=m.sha256,
            storage_path=str(dst_path),
            uploaded_by_user_id=current_user.id,
        )
        db.add(doc)
        db.flush()

        ev = OrderStatusEvent(
            order_id=order.id,
            client_id=order.client_id,
            actor_user_id=current_user.id,
            event_type="comment",
            from_status=None,
            to_status=None,
            comment=f"Attached IE599 from TRADLOG2: {m.filename} (doc_id={doc.id})",
        )
        db.add(ev)

        pending_audit_events.append(
            {
                "event_type": "order.document_attach_tradlog2",
                "meta": {
                    "mrn": mrn,
                    "filename": m.filename,
                    "sha256": m.sha256,
                    "doc_id": doc.id,
                    "source_path": str(m.file_path),
                },
            }
        )

        attached += 1
        results.append({"filename": m.filename, "status": "attached", "doc_id": doc.id})

    db.commit()
    for evt in pending_audit_events:
        log_event(
            db=db,
            event_type=evt["event_type"],
            client_id=order.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict=evt["meta"],
        )

    # AUTO EMAIL MVP: if at least one EX1 (IE599) was attached, notify client
    if attached > 0:
        # Prefer an active client user for this client_id
        client_user = db.execute(
            select(User)
            .join(Role, User.role_id == Role.id)
            .where(
                User.client_id == order.client_id,
                User.is_active.is_(True),
                Role.name == "client",
            )
            .order_by(User.id.asc())
            .limit(1)
        ).scalar_one_or_none()

        mail_to = None
        if client_user and client_user.email:
            mail_to = client_user.email
        else:
            creator = db.execute(
                select(User).where(
                    User.id == order.created_by_user_id,
                    User.client_id == order.client_id,
                )
            ).scalar_one_or_none()
            if creator and creator.email:
                mail_to = creator.email

        if mail_to:
            res = send_order_email(
                db=db,
                request=request,
                client_id=order.client_id,
                actor_user_id=current_user.id,
                template="ex1_received",
                mail_to=mail_to,
                order_id=order.id,
                order_no=order.order_no,
            )

            # Timeline comment about email
            if res.get("ok"):
                db.add(
                    OrderStatusEvent(
                        order_id=order.id,
                        client_id=order.client_id,
                        actor_user_id=current_user.id,
                        event_type="comment",
                        from_status=None,
                        to_status=None,
                        comment=f"email: ex1_received -> {mail_to}",
                    )
                )
            else:
                err_txt = res.get("error") or "unknown_error"
                db.add(
                    OrderStatusEvent(
                        order_id=order.id,
                        client_id=order.client_id,
                        actor_user_id=current_user.id,
                        event_type="comment",
                        from_status=None,
                        to_status=None,
                        comment=f"email FAILED: ex1_received -> {mail_to} ({err_txt})",
                    )
                )
            db.commit()

    return {
        "status": "ok",
        "mrn": mrn,
        "attached": attached,
        "skipped": skipped,
        "results": results,
    }


@router.post("/orders/{order_id}/documents/attach_arch01summary_validate")
def attach_arch01summary_validate_as_document(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    date: str = Query(..., description="YYMMDD folder in ARCH_01SUMMARY (required)"),
    limit: int = Query(default=10, ge=1, le=50),
    dry_run: bool = Query(default=True),
):
    """
    Phase 2.2:
    - Read ARCH_01SUMMARY (read-only)
    - Find *.validate.xml by MRN in content
    - Attach as OrderDocument (doc_type=other, source=customs)
    """
    require_roles(user, ["admin", "manager"])

    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="order_not_found")

    stored = load_declaration(order_id)
    if not stored:
        raise HTTPException(status_code=404, detail="Declaration data not found")

    mrn = (stored.data_json or {}).get("declaration", {}).get("mrn") or ""
    if not mrn:
        raise HTTPException(status_code=400, detail="MRN not found in declaration_data")

    arch_root = get_arch01summary_root_default()
    matches = find_validate_for_mrn(
        arch01_root=arch_root,
        mrn=mrn,
        yymmdd=date,
        limit=limit,
        fallback_all=True,
    )

    if dry_run:
        return {
            "status": "dry_run",
            "mrn": mrn,
            "arch01summary_root": arch_root,
            "found": [
                {"filename": m.filename, "path": str(m.file_path), "sha256": m.sha256}
                for m in matches
            ],
        }

    if not matches:
        return {"status": "ok", "mrn": mrn, "attached": 0, "skipped": 0, "reason": "no_matches"}

    attached = 0
    skipped = 0
    results: list[dict] = []

    storage_root = Path(__file__).resolve().parents[4] / "storage"

    for m in matches:
        existing = (
            db.query(OrderDocument)
            .filter(OrderDocument.order_id == order.id)
            .filter(OrderDocument.sha256 == m.sha256)
            .first()
        )
        if existing:
            skipped += 1
            results.append({"filename": m.filename, "status": "skipped", "reason": "already_attached"})
            continue

        dst_path = storage_root / str(order.client_id) / "orders" / str(order.id) / m.sha256 / m.filename
        _copy_into_storage(m.file_path, dst_path)

        doc = OrderDocument(
            order_id=order.id,
            client_id=order.client_id,
            doc_type="other",
            filename_original=m.filename,
            mime="application/xml",
            size=dst_path.stat().st_size,
            sha256=m.sha256,
            storage_path=str(dst_path),
            uploaded_by_user_id=user.id,
        )
        db.add(doc)
        db.flush()

        ev = OrderStatusEvent(
            order_id=order.id,
            client_id=order.client_id,
            actor_user_id=user.id,
            event_type="comment",
            comment=f"Attached validate.xml from ARCH_01SUMMARY: {m.filename} (doc_id={doc.id})",
        )
        db.add(ev)

        pending_audit_events.append(
            {
                "event_type": "order.document_attach_arch01summary_validate",
                "meta": {
                    "order_id": order.id,
                    "mrn": mrn,
                    "arch01summary_date": date,
                    "filename": m.filename,
                    "sha256": m.sha256,
                    "source_path": str(m.file_path),
                },
            }
        )

        attached += 1
        results.append({"filename": m.filename, "status": "attached", "doc_id": doc.id})

    db.commit()
    for evt in pending_audit_events:
        log_event(
            db=db,
            event_type=evt["event_type"],
            client_id=order.client_id,
            user_id=user.id,
            request=request,
            meta_dict=evt["meta"],
        )

    return {"status": "ok", "mrn": mrn, "attached": attached, "skipped": skipped, "results": results}


@router.post("/orders/{order_id}/declaration_data/fetch_tradlog2", response_model=Tradlog2FetchOut)
def fetch_tradlog2_by_mrn(
    order_id: int,
    request: Request,
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> Tradlog2FetchOut:
    """
    Phase 2 MVP:
    - paima MRN i? declaration_data
    - suranda Avildos share'e TRADLOG2 failus, kuri? pavadinime yra MRN
    - gr?ina newest N (metadata)
    """
    if limit < 1 or limit > 50:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 50")

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    stored = load_declaration(order_id)
    if not stored:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Declaration data not found")

    mrn = (stored.data_json or {}).get("declaration", {}).get("mrn") or ""
    if not mrn:
        raise HTTPException(status_code=400, detail="MRN not found in declaration_data")

    # Default share path (Windows dev). Prod (Linux) v?liau bus mount/share path.
    tradlog2_root = os.environ.get(
        "AVILDA_TRADLOG2_ROOT",
        r"\\SERVER-AS\Avilda\Muitine.Server\sqlserver\storage\TRADLOG2",
    )

    root = Path(tradlog2_root)
    if not root.exists():
        raise HTTPException(status_code=500, detail=f"TRADLOG2 root not accessible: {tradlog2_root}")

    # OPTIMIZED scan: TRADLOG2 is partitioned by YYMMDD directories (e.g. 260130).
    # We scan only the most recent N day-folders to avoid hanging.
    days_back = 14  # tweakable
    day_dirs: list[Path] = []
    try:
        for d in root.iterdir():
            if d.is_dir() and re.fullmatch(r"\d{6}", d.name):
                day_dirs.append(d)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"TRADLOG2 root scan failed: {e}")

    # newest first by folder name (YYMMDD lexicographic works)
    day_dirs.sort(key=lambda p: p.name, reverse=True)
    day_dirs = day_dirs[:days_back]

    matches: list[Path] = []
    scanned_files = 0
    max_files_scan = 20000  # safety guard

    try:
        for day_dir in day_dirs:
            # Only one level deep usually enough; still allow recursive just in case
            for p in day_dir.rglob("*.xml"):
                scanned_files += 1
                if scanned_files > max_files_scan:
                    break
                if mrn in p.name:
                    matches.append(p)
                    if len(matches) >= limit:
                        break
            if len(matches) >= limit or scanned_files > max_files_scan:
                break
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Scan failed: {e}")

    # Sort newest first (even within selected dirs)
    matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    matches = matches[:limit]

    # Extract message_type from filename, best-effort:
    # ..._IE599CT_...xml  -> IE599CT
    # ..._CC043CType_...  -> CC043CType
    def _msg_type_from_name(name: str) -> str:
        m = re.search(r"_(IE\d{3}[A-Z]{2}|CC\d{3}CType|NACKCT|ACKCT)_(?=[0-9a-fA-F])", name)
        if m:
            return m.group(1)
        # fallback: try find IE/CC token anywhere
        m2 = re.search(r"(IE\d{3}[A-Z]{2}|CC\d{3}CType|NACKCT|ACKCT)", name)
        return m2.group(1) if m2 else "unknown"

    items: list[Tradlog2ItemOut] = []
    for p in matches:
        st = p.stat()
        items.append(
            Tradlog2ItemOut(
                storage_path=str(p),
                message_type=_msg_type_from_name(p.name),
                last_write_time=datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                size=int(st.st_size),
            )
        )

    log_event(
        db=db,
        event_type="customs.tradlog2.fetch",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "mrn": mrn,
            "found": len(items),
            "root": tradlog2_root,
            "days_back": days_back,
            "scanned_files": scanned_files,
            "scanned_day_dirs": [d.name for d in day_dirs],
        },
    )

    return Tradlog2FetchOut(mrn=mrn, items=items)


@router.get("/orders/{order_id}/validation_reports")
def get_validation_reports(order_id: int, db=Depends(get_db), user=Depends(require_roles("admin", "manager"))):
    from app.services.validation_report_access import read_validation_reports
    return read_validation_reports(db, order_id, user)


# EMAIL MVP: manual send (admin/manager)
@router.post("/orders/{order_id}/notify-email")
def notify_order_email(
    order_id: int,
    payload: OrderNotifyEmailIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> dict:
    if payload.template not in EMAIL_TEMPLATES:
        raise HTTPException(status_code=400, detail="Invalid template")

    order = db.execute(
        select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    result = send_order_email(
        db=db,
        request=request,
        client_id=order.client_id,
        actor_user_id=current_user.id,
        template=payload.template,
        mail_to=str(payload.to),
        order_id=order.id,
        order_no=order.order_no,
    )

    # Minimal: return ok/error for UI
    return result


# EMAIL MVP: preview render (admin/manager)
@router.post("/orders/{order_id}/notify-email/preview", response_model=OrderNotifyEmailPreviewOut)
def preview_notify_email(
    order_id: int,
    payload: OrderNotifyEmailPreviewIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderNotifyEmailPreviewOut:
    if payload.template not in EMAIL_TEMPLATES:
        raise HTTPException(status_code=400, detail="Invalid template")

    order = db.execute(
        select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    rendered = render_template(
        payload.template,
        app_base_url=settings.APP_BASE_URL,
        order_id=order.id,
        order_no=order.order_no,
    )

    return OrderNotifyEmailPreviewOut(
        subject=rendered.get("subject") or "",
        body_text=rendered.get("text"),
        body_html=rendered.get("html"),
    )
