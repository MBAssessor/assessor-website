from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.client_resource_access import can_access_client
from app.core.deps import get_db, require_roles
from app.domain.submissions.lifecycle import decide_export_bundle, decide_generate_xml
from app.domain.submissions.providers.registry import get_provider
from app.models.order import Order
from app.models.user import User
from app.schemas.submission import SubmissionCreateIn, SubmissionOut, SubmissionSummaryOut
from app.services.audit import log_event
from app.services.submission_store import (
    find_submission_by_idempotency,
)
from app.services.submission_providers import ProviderError

router = APIRouter()


def _ensure_order(db: Session, order_id: int, current_user: User) -> Order:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order or not can_access_client(current_user, order.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return order


def _get_submission_or_404(db: Session, provider, submission_id: int, current_user: User):
    submission = provider.get_submission(submission_id)
    if not submission:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found")
    try:
        _ensure_order(db, submission.order_id, current_user)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Submission not found",
            ) from exc
        raise
    return submission


def _default_drop_path() -> str:
    backend_root = Path(__file__).resolve().parents[4]
    return str(backend_root / "storage" / "submissions" / "drop")


def _to_summary(submission) -> SubmissionSummaryOut:
    return SubmissionSummaryOut(
        id=submission.id,
        order_id=submission.order_id,
        provider=submission.provider,
        status=submission.status,
    )


def _to_out(submission) -> SubmissionOut:
    return SubmissionOut(
        id=submission.id,
        order_id=submission.order_id,
        provider=submission.provider,
        provider_config=submission.provider_config,
        provider_key="file",
        idempotency_key=submission.idempotency_key,
        status=submission.status,
        error_code=submission.error_code,
        error_message=submission.error_message,
        retry_count=submission.retry_count,
        retry_allowed=submission.retry_allowed,
        created_at=submission.created_at,
        updated_at=submission.updated_at,
        artifacts=submission.artifacts,
    )


def _log_action_rejected(
    *,
    db: Session,
    request: Request,
    current_user: User,
    submission_id: int,
    order_id: int,
    action: str,
    reason: str,
) -> None:
    log_event(
        db=db,
        event_type="submission_action_rejected",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "submission_id": submission_id,
            "order_id": order_id,
            "provider_key": "file",
            "action": action,
            "reason": reason,
        },
    )


def _provider_error_to_http(
    *,
    action: str,
    error_code: str,
) -> tuple[int, str]:
    code = (error_code or "").strip().lower()
    if action == "generate_xml":
        if code == "missing_declaration_data":
            return status.HTTP_422_UNPROCESSABLE_ENTITY, "XML generation not allowed: declaration data missing"
        if code == "xml_generate_failed":
            return status.HTTP_422_UNPROCESSABLE_ENTITY, "XML generation not allowed: invalid declaration data"
    if action == "export_bundle":
        if code == "missing_xml":
            return status.HTTP_422_UNPROCESSABLE_ENTITY, "Cannot export bundle: XML not generated"
        if code in {"provider_config_invalid", "missing_drop_path", "unsupported_provider"}:
            return status.HTTP_422_UNPROCESSABLE_ENTITY, "Cannot export bundle: provider configuration invalid"
        if code == "export_failed":
            return status.HTTP_409_CONFLICT, "Cannot export bundle: provider rejected export"
    return status.HTTP_422_UNPROCESSABLE_ENTITY, error_code or "submission_action_failed"


@router.post("/orders/{order_id}/submissions", response_model=SubmissionOut, status_code=status.HTTP_201_CREATED)
def create_submission_endpoint(
    order_id: int,
    payload: SubmissionCreateIn,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionOut:
    _ensure_order(db, order_id, current_user)
    provider = get_provider("file")

    provider_name = (payload.provider or "file").strip() or "file"
    provider_config = dict(payload.provider_config or {})
    if "drop_path" not in provider_config or not provider_config.get("drop_path"):
        provider_config["drop_path"] = _default_drop_path()
    if "mode" not in provider_config or not provider_config.get("mode"):
        provider_config["mode"] = "copy"

    if idempotency_key:
        reused = find_submission_by_idempotency(order_id, idempotency_key)
        if reused:
            response.status_code = status.HTTP_200_OK
            log_event(
                db=db,
                event_type="submission_idempotency_reused",
                client_id=current_user.client_id,
                user_id=current_user.id,
                request=request,
                meta_dict={
                    "submission_id": reused.id,
                    "order_id": order_id,
                    "provider_key": "file",
                    "idempotency_key": idempotency_key,
                },
            )
            return _to_out(reused)

    submission = provider.create_submission(
        order_id=order_id,
        payload={
            "provider": provider_name,
            "provider_config": provider_config,
            "payload": payload.payload,
        },
        idempotency_key=idempotency_key,
        user_id=current_user.id,
    )

    log_event(
        db=db,
        event_type="submission_created",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "submission_id": submission.id,
            "order_id": order_id,
            "provider_key": "file",
            "provider": submission.provider,
            "idempotency_key": idempotency_key,
        },
    )

    return _to_out(submission)


@router.get("/orders/{order_id}/submissions", response_model=list[SubmissionSummaryOut])
def list_order_submissions(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[SubmissionSummaryOut]:
    _ensure_order(db, order_id, current_user)
    provider = get_provider("file")
    submissions = provider.list_submissions(order_id)

    log_event(
        db=db,
        event_type="admin.submission.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "count": len(submissions)},
    )

    return [_to_summary(s) for s in submissions]


@router.get("/submissions/{submission_id}", response_model=SubmissionOut)
def get_submission_detail(
    submission_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionOut:
    provider = get_provider("file")
    submission = _get_submission_or_404(db, provider, submission_id, current_user)

    log_event(
        db=db,
        event_type="admin.submission.detail",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"submission_id": submission_id, "order_id": submission.order_id},
    )

    return _to_out(submission)


@router.post("/submissions/{submission_id}/generate_xml", response_model=SubmissionOut)
def generate_submission_xml(
    submission_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionOut:
    provider = get_provider("file")
    submission = _get_submission_or_404(db, provider, submission_id, current_user)
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    decision = decide_generate_xml(submission)
    if not decision.allowed:
        reason = decision.reason or "generate_xml precondition not met"
        _log_action_rejected(
            db=db,
            request=request,
            current_user=current_user,
            submission_id=submission_id,
            order_id=submission.order_id,
            action="generate_xml",
            reason=reason,
        )
        raise HTTPException(
            status_code=int(decision.status_code or status.HTTP_422_UNPROCESSABLE_ENTITY),
            detail=reason,
        )

    try:
        submission = provider.generate_xml(submission_id)
    except ProviderError as exc:
        http_status, detail = _provider_error_to_http(action="generate_xml", error_code=str(exc))
        log_event(
            db=db,
            event_type="submission_xml_generate_failed",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"submission_id": submission_id, "order_id": submission.order_id, "error_code": str(exc)},
        )
        _log_action_rejected(
            db=db,
            request=request,
            current_user=current_user,
            submission_id=submission_id,
            order_id=submission.order_id,
            action="generate_xml",
            reason=detail,
        )
        raise HTTPException(status_code=http_status, detail=detail)

    log_event(
        db=db,
        event_type="submission_xml_generated",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "submission_id": submission_id,
            "order_id": submission.order_id,
            "provider_key": "file",
            "artifact": "xml/IE513.xml",
            "status": submission.status,
        },
    )

    return _to_out(submission)


@router.post("/submissions/{submission_id}/export_bundle", response_model=SubmissionOut)
def export_submission_bundle(
    submission_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionOut:
    provider = get_provider("file")
    submission = _get_submission_or_404(db, provider, submission_id, current_user)
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    decision = decide_export_bundle(submission)
    if not decision.allowed:
        reason = decision.reason or "export_bundle precondition not met"
        _log_action_rejected(
            db=db,
            request=request,
            current_user=current_user,
            submission_id=submission_id,
            order_id=submission.order_id,
            action="export_bundle",
            reason=reason,
        )
        raise HTTPException(
            status_code=int(decision.status_code or status.HTTP_422_UNPROCESSABLE_ENTITY),
            detail=reason,
        )

    try:
        submission = provider.export_bundle(submission_id)
    except ProviderError as exc:
        http_status, detail = _provider_error_to_http(action="export_bundle", error_code=str(exc))
        log_event(
            db=db,
            event_type="submission_bundle_export_failed",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"submission_id": submission_id, "order_id": submission.order_id, "error_code": str(exc)},
        )
        _log_action_rejected(
            db=db,
            request=request,
            current_user=current_user,
            submission_id=submission_id,
            order_id=submission.order_id,
            action="export_bundle",
            reason=detail,
        )
        raise HTTPException(status_code=http_status, detail=detail)

    log_event(
        db=db,
        event_type="submission_bundle_exported",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "submission_id": submission_id,
            "order_id": submission.order_id,
            "provider_key": "file",
            "status": submission.status,
            "artifact": "bundle/IE513.xml",
        },
    )

    return _to_out(submission)


@router.get("/submissions/{submission_id}/artifacts/{artifact:path}")
def download_submission_artifact(
    submission_id: int,
    artifact: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    provider = get_provider("file")
    submission = _get_submission_or_404(db, provider, submission_id, current_user)

    if artifact not in submission.artifacts:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    try:
        path = provider.get_artifact_path(submission_id, artifact)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")
    except ProviderError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    log_event(
        db=db,
        event_type="submission_artifact_downloaded",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "submission_id": submission_id,
            "order_id": submission.order_id,
            "provider_key": "file",
            "artifact": artifact,
        },
    )

    return FileResponse(path=str(path), filename=Path(artifact).name, media_type="application/octet-stream")


@router.get("/submissions/{submission_id}/artifacts/bundle_zip")
def download_submission_bundle_zip(
    submission_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    provider = get_provider("file")
    submission = _get_submission_or_404(db, provider, submission_id, current_user)

    try:
        buf, filename = provider.get_bundle_zip_stream(submission_id)
    except ProviderError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    log_event(
        db=db,
        event_type="submission_artifact_downloaded",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "submission_id": submission_id,
            "order_id": submission.order_id,
            "provider_key": "file",
            "artifact": "bundle_zip",
        },
    )

    headers = {"Content-Disposition": f"attachment; filename={filename}"}
    return StreamingResponse(buf, media_type="application/zip", headers=headers)
