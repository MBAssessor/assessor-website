from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import desc, select, or_, text, bindparam
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.client_resource_access import can_access_client
from app.core.deps import get_db, require_roles
from app.core.global_mb_policy import is_designated_global_mb_admin
from app.db.order_submissions_repo import create_submission, get_submission
from app.domain.submissions.error_policy import map_error
from app.domain.submissions.state_machine import is_manual_test
from app.domain.bap import manual_summary
from app.domain.submissions.order_submission_messages_repo import (
    get_message_payload_bytes,
    get_submission_message,
    list_submission_messages,
)
from app.models.order import Order
from app.models.order_submission import OrderSubmission
from app.models.user import User
from app.services.audit import log_event
from app.services.order_submission_orchestration import (
    OrchestrationError,
    approve_submission,
    submit_dry_run,
)


router = APIRouter()


class CreateSubmissionAttemptIn(BaseModel):
    transport: str


class ApproveSubmissionIn(BaseModel):
    approval_type: str
    note: str | None = None


class SubmissionOut(BaseModel):
    id: int
    order_id: int | None
    record_submission_id: int | None = None
    transport: str
    status: str
    idempotency_key: str | None = None
    provider_correlation_id: str | None = None
    last_error_code: str | None = None
    last_error_detail: str | None = None
    updated_at: str | None = None


class SubmissionMessageSummaryOut(BaseModel):
    id: int
    order_submission_id: int
    direction: str
    system: str
    message_type: str | None = None
    lrn: str | None = None
    mrn: str | None = None
    remote_message_id: str | None = None
    payload_content_type: str
    payload_sha256: str | None = None
    payload_size_bytes: int | None = None
    payload_path: str | None = None
    summary_json: str | None = None
    created_at: str | None = None


class SubmissionMessageDetailOut(SubmissionMessageSummaryOut):
    payload_text: str | None = None


class SubmissionMonitorItemOut(BaseModel):
    id: int
    order_id: int | None
    record_submission_id: int | None = None
    record_id: int | None = None
    dataset_id: int | None = None
    submission_status: str
    retry_count: int
    max_retries: int
    next_retry_at: str | None = None
    last_error_code: str | None = None
    last_error_retryable: bool = False
    last_error_user_message: str | None = None
    updated_at: str | None = None
    last_attempt_at: str | None = None
    last_attempt_no: int | None = None
    last_provider_ok: bool | None = None
    summary_source: str = 'stored_transport_columns'


def _to_out(row: OrderSubmission) -> SubmissionOut:
    return SubmissionOut(
        id=row.id,
        order_id=row.order_id,
        record_submission_id=row.record_submission_id,
        transport=row.transport,
        status=row.status,
        idempotency_key=row.idempotency_key,
        provider_correlation_id=row.provider_correlation_id,
        last_error_code=row.last_error_code,
        last_error_detail=row.last_error_detail,
        updated_at=(row.updated_at.isoformat() if row.updated_at else None),
    )


def _to_monitor_item(row: OrderSubmission, source: dict | None = None, summary: dict | None = None) -> SubmissionMonitorItemOut:
    summary = summary or {}
    error_code = (str(row.last_error_code).strip() if row.last_error_code else None) or None
    retryable = False
    user_message = None
    if error_code:
        policy = map_error(provider=row.transport, error_code=error_code)
        retryable = bool(policy.retryable)
        user_message = policy.user_message
    if is_manual_test(row):
        retryable = False
        manual = (row.last_result_json or {}).get('record_ie515_test_v1') or {}
        if manual.get('delivery') == 'UNKNOWN':
            user_message = 'NO_RESEND: pristatymas neaiškus. XML pakartotinai siųsti negalima.'
        elif error_code:
            user_message = 'Automatinis kartojimas išjungtas. Bandymą turi peržiūrėti darbuotojas.'
    return SubmissionMonitorItemOut(
        id=row.id,
        order_id=row.order_id,
        record_submission_id=row.record_submission_id,
        record_id=(source or {}).get('record_id'),
        dataset_id=(source or {}).get('dataset_id'),
        submission_status=str(summary.get('status', row.status) or ""),
        retry_count=int(row.retry_count or 0),
        max_retries=int(row.max_retries or 0),
        next_retry_at=(row.next_retry_at.isoformat() if row.next_retry_at else None),
        last_error_code=error_code,
        last_error_retryable=retryable,
        last_error_user_message=user_message,
        updated_at=(row.updated_at.isoformat() if row.updated_at else None),
        last_attempt_at=(summary.get('last_attempt_at', row.last_attempt_at).isoformat()
                         if summary.get('last_attempt_at', row.last_attempt_at) else None),
        last_attempt_no=summary.get('last_attempt_no', row.last_attempt_no),
        last_provider_ok=summary.get('last_provider_ok', row.last_provider_ok),
        summary_source=summary.get('summary_source', 'stored_transport_columns'),
    )


def _submission_owner_client_id(db: Session, row: OrderSubmission) -> int | None:
    if (row.order_id is None) == (row.record_submission_id is None):
        return None
    if row.order_id is not None:
        return db.execute(select(Order.client_id).where(Order.id == row.order_id)).scalar_one_or_none()
    return db.execute(
        text("SELECT r.client_id FROM record_submissions rs JOIN records r ON r.id=rs.record_id WHERE rs.id=:id"),
        {"id": row.record_submission_id},
    ).scalar_one_or_none()


def _get_submission_or_404(db: Session, submission_id: int, current_user: User, *, allow_archive: bool = False) -> OrderSubmission:
    row = get_submission(db, submission_id)
    if row is None:
        raise HTTPException(status_code=404, detail="submission_not_found")
    owner_client_id = _submission_owner_client_id(db, row)
    if not can_access_client(current_user, owner_client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="submission_not_found")
    if row.record_submission_id is not None:
        if not allow_archive:
            raise HTTPException(409, "archive_transport_read_only_here")
    return row

def _audit(db: Session, request: Request, current_user: User, event_type: str, meta_dict: dict) -> None:
    log_event(
        db=db,
        event_type=event_type,
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict=meta_dict,
    )


@router.get("/v1/admin/order_submissions", response_model=list[SubmissionMonitorItemOut])
def list_order_submissions_monitor(
    request: Request,
    status: str | None = Query(default=None),
    has_error: bool | None = Query(default=None),
    retryable: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[SubmissionMonitorItemOut]:
    if not can_access_client(current_user, current_user.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=403, detail="Forbidden")

    order_ids = select(Order.id)
    record_ids = text("SELECT rs.id FROM record_submissions rs JOIN records r ON r.id=rs.record_id")
    if not is_designated_global_mb_admin(current_user):
        order_ids = order_ids.where(Order.client_id == current_user.client_id)
        record_ids = text(
            "SELECT rs.id FROM record_submissions rs JOIN records r ON r.id=rs.record_id "
            "WHERE r.client_id=:owner_client"
        ).bindparams(owner_client=current_user.client_id)
    stmt = select(OrderSubmission).where(or_(
        OrderSubmission.order_id.in_(order_ids),
        OrderSubmission.record_submission_id.in_(record_ids)))
    if status and str(status).strip():
        stmt = stmt.where(manual_summary.expressions()['status'] == str(status).strip())
    if has_error is True:
        stmt = stmt.where(OrderSubmission.last_error_code.is_not(None))
    elif has_error is False:
        stmt = stmt.where(OrderSubmission.last_error_code.is_(None))

    stmt = stmt.order_by(desc(OrderSubmission.updated_at), desc(OrderSubmission.id)).limit(limit).offset(offset)
    rows = list(db.execute(stmt).scalars().all())
    if any(not can_access_client(
        current_user,
        _submission_owner_client_id(db, row),
        staff_only=True,
        db=db,
    ) for row in rows):
        raise HTTPException(status_code=404, detail="submission_owner_mismatch")

    record_sources = {}
    owned_ids = [row.record_submission_id for row in rows if row.record_submission_id is not None]
    if owned_ids:
        source_rows = db.execute(text('SELECT id,record_id,dataset_id FROM record_submissions WHERE id IN :ids').bindparams(bindparam('ids',expanding=True)), {'ids':owned_ids}).mappings().all()
        record_sources = {source['id']:dict(source) for source in source_rows}
    summaries = manual_summary.load_summaries(db, rows)
    items = [_to_monitor_item(row,record_sources.get(row.record_submission_id),summaries.get(row.id)) for row in rows]
    if retryable is not None:
        items = [item for item in items if bool(item.last_error_retryable) is bool(retryable)]

    _audit(
        db,
        request,
        current_user,
        "submission_monitor.list",
        {
            "status": status,
            "has_error": has_error,
            "retryable": retryable,
            "limit": int(limit),
            "offset": int(offset),
            "count": len(items),
        },
    )
    return items


@router.post("/admin/orders/{order_id}/submissions", response_model=SubmissionOut)
def create_order_submission_attempt(
    order_id: int,
    payload: CreateSubmissionAttemptIn,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionOut:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if order is None or not can_access_client(current_user, order.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="order_not_found")

    transport = (payload.transport or "").strip().lower()
    if transport not in {"avilda", "direct_emvartai"}:
        raise HTTPException(status_code=422, detail="invalid_transport")

    key = (idempotency_key or "").strip() or None
    row = create_submission(
        db,
        order_id=order_id,
        transport=transport,
        status="draft",
        sha256="0" * 64,
        idempotency_key=key,
        uploaded_at=datetime.now(timezone.utc),
    )
    db.commit()

    _audit(
        db,
        request,
        current_user,
        "submission_created",
        {
            "submission_id": row.id,
            "order_id": row.order_id,
            "transport": row.transport,
            "status": row.status,
            "idempotency_key": key,
        },
    )
    return _to_out(row)


@router.get(
    "/v1/order_submissions/{submission_id}/messages",
    response_model=list[SubmissionMessageSummaryOut],
)
def list_order_submission_messages(
    submission_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[SubmissionMessageSummaryOut]:
    submission = _get_submission_or_404(db, submission_id, current_user, allow_archive=True)
    messages = list_submission_messages(db, order_submission_id=submission.id)
    _audit(
        db,
        request,
        current_user,
        "submission_messages.list",
        {
            "submission_id": submission.id,
            "order_id": submission.order_id,
            "record_submission_id": submission.record_submission_id,
            "count": len(messages),
        },
    )
    return [SubmissionMessageSummaryOut(**item.__dict__) for item in messages]


@router.get(
    "/v1/order_submissions/messages/{message_id}",
    response_model=SubmissionMessageDetailOut,
)
def get_order_submission_message(
    message_id: int,
    request: Request,
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    message = get_submission_message(db, message_id=message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="submission_message_not_found")
    try:
        submission = _get_submission_or_404(db, message.order_submission_id, current_user, allow_archive=True)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise HTTPException(status_code=404, detail="submission_message_not_found") from exc
        raise
    payload = get_message_payload_bytes(db, message_id=message_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="submission_message_payload_not_found")

    _audit(
        db,
        request,
        current_user,
        "submission_message.detail",
        {
            "message_id": message.id,
            "submission_id": submission.id,
            "order_id": submission.order_id,
            "record_submission_id": submission.record_submission_id,
            "download": bool(download),
        },
    )

    if download:
        if not message.payload_path:
            raise HTTPException(status_code=404, detail="submission_message_payload_not_found")
        payload_path = message.payload_path
        root = Path(__file__).resolve().parents[3]
        full = Path(payload_path)
        if not full.is_absolute():
            full = (root / full).resolve()
        if not full.exists():
            raise HTTPException(status_code=404, detail="submission_message_payload_not_found")
        filename = full.name
        return FileResponse(path=str(full), filename=filename, media_type=message.payload_content_type)

    payload_text = payload.decode("utf-8", errors="replace")
    return SubmissionMessageDetailOut(**message.__dict__, payload_text=payload_text)


@router.post("/admin/order_submissions/{submission_id}/approve", response_model=SubmissionOut)
def approve_order_submission(
    submission_id: int,
    payload: ApproveSubmissionIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionOut:
    approval_type = (payload.approval_type or "").strip().lower()
    if approval_type not in {"soft", "hard"}:
        raise HTTPException(status_code=422, detail="invalid_approval_type")

    row = _get_submission_or_404(db, submission_id, current_user)
    if is_manual_test(row):
        raise HTTPException(409, 'BAP_ONE_XML_MANUAL_ONLY')

    def _status_audit(event_type: str, meta: dict) -> None:
        _audit(db, request, current_user, event_type, meta)

    try:
        row = approve_submission(
            db,
            submission_id=submission_id,
            actor_user_id=current_user.id,
            reason="approval",
            audit_hook=_status_audit,
        )
    except OrchestrationError as exc:
        if exc.code == "submission_not_found":
            raise HTTPException(status_code=404, detail=exc.code) from exc
        raise HTTPException(status_code=422, detail=exc.code) from exc
    db.commit()

    _audit(
        db,
        request,
        current_user,
        "submission_approval_recorded",
        {
            "submission_id": row.id,
            "order_id": row.order_id,
            "approval_type": approval_type,
            "note": payload.note,
            "policy_snapshot": {
                "auto_submit_allowed": False,
                "kill_switch": bool(settings.SUBMISSION_EXPORT_KILL_SWITCH),
                "emvartai_enabled": bool(settings.EMVARTAI_SOAP_ENABLED),
            },
        },
    )
    return _to_out(row)


@router.post("/admin/order_submissions/{submission_id}/submit", response_model=SubmissionOut)
def submit_order_submission_dry_run(
    submission_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionOut:
    row = _get_submission_or_404(db, submission_id, current_user)
    if is_manual_test(row):
        raise HTTPException(409, 'BAP_ONE_XML_MANUAL_ONLY')
    if str(row.status or "") != "ready_to_submit":
        raise HTTPException(status_code=422, detail="submission_not_ready_to_submit")

    def _status_audit(event_type: str, meta: dict) -> None:
        _audit(db, request, current_user, event_type, meta)
    _audit(
        db,
        request,
        current_user,
        "submission_submit_started",
        {
            "submission_id": row.id,
            "order_id": row.order_id,
            "transport": row.transport,
        },
    )

    try:
        row = submit_dry_run(
            db,
            submission_id=submission_id,
            actor_user_id=current_user.id,
            audit_hook=_status_audit,
        )
    except OrchestrationError as exc:
        if exc.code == "submission_not_found":
            raise HTTPException(status_code=404, detail=exc.code) from exc
        raise HTTPException(status_code=422, detail=exc.code) from exc
    db.commit()

    transport = (row.transport or "").strip().lower()
    if transport == "direct_emvartai" and bool(settings.EMVARTAI_SOAP_ENABLED):
        event_type = "submission_submit_failed"
    else:
        event_type = "submission_submit_blocked"
    _audit(
        db,
        request,
        current_user,
        event_type,
        {
            "submission_id": row.id,
            "order_id": row.order_id,
            "transport": row.transport,
            "status": row.status,
            "last_error_code": row.last_error_code,
        },
    )
    return _to_out(row)
