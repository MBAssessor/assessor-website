import csv
import io
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json

from fastapi import APIRouter, Depends, Header, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_db, require_roles
from app.domain.submissions.orchestrator import orchestrator_state_for
from app.models.audit_log import AuditLog
from app.models.billing_event import BillingEvent
from app.models.client import Client
from app.models.order import Order
from app.models.user import User
from app.schemas.billing_event import AccountingExportRequest
from app.services.audit import log_event
from app.services.submission_store import list_submissions

router = APIRouter()


def _to_decimal(val) -> Decimal | None:
    if val is None:
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _fmt_amount(val: Decimal | None) -> str:
    if val is None:
        val = Decimal("0")
    # 2 skaitmenys po kablelio, taškas kaip skirtukas
    return f"{val.quantize(Decimal('0.01'))}"


def _fmt_vat_rate(val) -> str:
    """
    Paliekam kaip decimal (pvz. 0.21), nes taip pas tave jau yra DB.
    Jei Contour vėliau reikalaus '21', pakeisim čia vienoje vietoje.
    """
    d = _to_decimal(val)
    if d is None:
        d = Decimal("0")
    # normalizuojam iki 2-3 skaitmenų po kablelio, bet be priverstinio 2
    # (0.21, 0.00 ir pan.)
    return str(d.normalize())


def _try_parse_meta(meta_json: str | None) -> dict:
    if not meta_json:
        return {}
    try:
        parsed = json.loads(meta_json)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _find_existing_export_meta(
    db: Session,
    *,
    client_id: int,
    idempotency_key: str | None,
    payload_hash: str,
) -> dict | None:
    stmt = (
        select(AuditLog.meta_json)
        .where(
            AuditLog.event_type == "accounting_export_created",
            AuditLog.client_id == client_id,
        )
        .order_by(AuditLog.id.desc())
    )
    rows = db.execute(stmt).all()
    for (meta_json,) in rows:
        meta = _try_parse_meta(meta_json)
        if idempotency_key:
            if meta.get("idempotency_key") == idempotency_key:
                return meta
        else:
            if meta.get("payload_hash") == payload_hash:
                return meta
    return None


def _orchestrator_meta(submission) -> dict:
    payload = submission.payload if isinstance(submission.payload, dict) else {}
    raw = payload.get("orchestrator")
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def _submission_snapshot_by_order(order_ids: list[int]) -> dict[str, dict | None]:
    snapshot: dict[str, dict | None] = {}
    for order_id in sorted({int(v) for v in order_ids}):
        submissions = list_submissions(order_id)
        if not submissions:
            continue
        submission = submissions[0]
        meta = _orchestrator_meta(submission)
        raw_reasons = meta.get("policy_gate_reasons")
        reasons = [str(item) for item in raw_reasons if isinstance(item, str)] if isinstance(raw_reasons, list) else []
        snapshot[str(order_id)] = {
            "approval_status": str(meta.get("approval_status") or "pending"),
            "policy_gate_status": str(meta.get("policy_gate_status") or "skipped"),
            "policy_gate_reasons": reasons,
            "orchestrator_state": orchestrator_state_for(submission),
            "kill_switch_active": ("kill_switch_active" in reasons) or bool(settings.SUBMISSION_EXPORT_KILL_SWITCH),
        }
    return snapshot


@router.post("/accounting/export")
def export_accounting_csv(
    payload: AccountingExportRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin")),
) -> Response:
    # Inclusive dates at datetime microsecond precision, without next-day overflow.
    dt_from = datetime.fromisoformat(payload.period_from + "T00:00:00")
    dt_to = datetime.fromisoformat(payload.period_to + "T23:59:59.999999")

    stmt = (
        select(
            Client.name.label("client_name"),
            Client.company_code.label("client_code"),
            Client.vat_code.label("vat_code"),
            Order.id.label("order_id"),
            Order.order_no,
            BillingEvent.service_code,
            BillingEvent.qty,
            BillingEvent.unit_price,
            BillingEvent.amount,
            BillingEvent.vat_rate,
            BillingEvent.created_at.label("created_at"),
        )
        .join(Order, Order.id == BillingEvent.order_id)
        .join(Client, Client.id == BillingEvent.client_id)
        .where(
            BillingEvent.client_id == current_user.client_id,
            BillingEvent.created_at >= dt_from,
            BillingEvent.created_at <= dt_to,
        )
        .order_by(Order.id.asc(), BillingEvent.service_code.asc(), BillingEvent.id.asc())
    )

    rows = db.execute(stmt).all()

    # CSV: Windows/Contour friendly
    # - delimiter ';'
    # - CRLF
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")

    # MVP header (Contour)
    writer.writerow(
        [
            "client_name",
            "client_code",
            "vat_code",
            "order_no",
            "service_code",
            "amount",
            "vat_rate",
            "date",
            "currency",
            "fx_rate",
        ]
    )

    out_count = 0
    for r in rows:
        (
            client_name,
            client_code,
            vat_code,
            order_id,
            order_no,
            service_code,
            qty,
            unit_price,
            amount,
            vat_rate,
            created_at,
        ) = r

        d_amount = _to_decimal(amount)
        if d_amount is None:
            d_qty = _to_decimal(qty)
            d_unit = _to_decimal(unit_price)
            if d_qty is not None and d_unit is not None:
                d_amount = d_qty * d_unit

        writer.writerow(
            [
                client_name or "",
                client_code or "",
                vat_code or "",
                order_no or "",
                service_code or "",
                _fmt_amount(d_amount),
                _fmt_vat_rate(vat_rate),
                (created_at.date().isoformat() if created_at else ""),
                "EUR",
                "1.0",
            ]
        )
        out_count += 1

    # UTF-8 be BOM (tinka parseriams; header prasideda tiesiai nuo client_name)
    csv_bytes = buf.getvalue().encode("utf-8")

    csv_hash = hashlib.sha256(csv_bytes).hexdigest()
    payload_hash = hashlib.sha256(
        f"{current_user.client_id}|{payload.period_from}|{payload.period_to}|{csv_hash}".encode("utf-8")
    ).hexdigest()
    export_id = payload_hash[:16]

    order_ids = sorted({int(r.order_id) for r in rows if getattr(r, "order_id", None) is not None})
    existing_meta = _find_existing_export_meta(
        db,
        client_id=current_user.client_id,
        idempotency_key=idempotency_key,
        payload_hash=payload_hash,
    )

    is_reuse = existing_meta is not None
    submission_snapshot = _submission_snapshot_by_order(order_ids)
    if is_reuse:
        log_event(
            db=db,
            event_type="accounting_export_reused",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "export_id": existing_meta.get("export_id", export_id),
                "idempotency_key": idempotency_key,
                "payload_hash": payload_hash,
                "period_from": payload.period_from,
                "period_to": payload.period_to,
                "count": out_count,
                "order_ids": order_ids,
                "format": "contour_mvp",
                "submission_snapshot_by_order": submission_snapshot,
            },
        )
    else:
        log_event(
            db=db,
            event_type="accounting_export_created",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "export_id": export_id,
                "idempotency_key": idempotency_key,
                "payload_hash": payload_hash,
                "period_from": payload.period_from,
                "period_to": payload.period_to,
                "count": out_count,
                "order_ids": order_ids,
                "format": "contour_mvp",
                "submission_snapshot_by_order": submission_snapshot,
                "columns": [
                    "client_name",
                    "client_code",
                    "vat_code",
                    "order_no",
                    "service_code",
                    "amount",
                    "vat_rate",
                    "date",
                    "currency",
                    "fx_rate",
                ],
            },
        )

    filename = f"accounting_{payload.period_from}_to_{payload.period_to}.csv"
    return Response(
        content=csv_bytes,
        status_code=status.HTTP_200_OK if is_reuse else status.HTTP_201_CREATED,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Export-Id": existing_meta.get("export_id", export_id) if is_reuse else export_id,
        },
    )
