from __future__ import annotations

import csv
from datetime import datetime
import io
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_roles
from app.models.audit_log import AuditLog
from app.models.user import User
from app.services.audit import log_event

router = APIRouter()

_CSV_COLUMNS = ["id", "ts_utc", "event_type", "client_id", "user_id", "ip", "user_agent", "meta_json"]
_CSV_FORMULA_MARKERS = ("=", "+", "-", "@")
_CSV_LEADING_CONTROL_CHARACTERS = "".join(chr(codepoint) for codepoint in range(32)) + "\x7f"
_SENSITIVE_META_KEYS = {
    "email_body",
    "raw_email",
    "raw_email_body",
    "raw_mime",
    "html_body",
    "text_body",
    "attachments",
    "attachment_content",
    "attachment_bytes",
}


def _neutralize_csv_formula(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value

    without_leading_controls = value.lstrip(_CSV_LEADING_CONTROL_CHARACTERS)
    if without_leading_controls != value or without_leading_controls.startswith(_CSV_FORMULA_MARKERS):
        return "'" + value
    return value


def _is_sensitive_meta_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _SENSITIVE_META_KEYS:
        return True
    if lowered.endswith("_body") or lowered.endswith("_content"):
        return True
    return lowered.startswith("attachment_")


def _sanitize_meta(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if _is_sensitive_meta_key(str(key)):
                continue
            out[str(key)] = _sanitize_meta(item)
        return out
    if isinstance(value, list):
        return [_sanitize_meta(item) for item in value]
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000] + "...(truncated)"
    return value


def _parse_meta_json(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except Exception:
        return {"_invalid_json": True}
    if not isinstance(parsed, dict):
        return {"_non_object_json": True}
    return _sanitize_meta(parsed)


def _row_to_record(row: AuditLog) -> dict[str, Any]:
    return {
        "id": row.id,
        "ts_utc": row.ts_utc.isoformat() if isinstance(row.ts_utc, datetime) else str(row.ts_utc),
        "event_type": row.event_type,
        "client_id": row.client_id,
        "user_id": row.user_id,
        "ip": row.ip,
        "user_agent": row.user_agent,
        "meta_json": _parse_meta_json(row.meta_json),
    }


def _ndjson_iterator(rows: list[AuditLog]):
    for row in rows:
        yield (json.dumps(_row_to_record(row), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _csv_iterator(rows: list[AuditLog]):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=_CSV_COLUMNS, delimiter=";", lineterminator="\r\n")
    writer.writeheader()
    yield buf.getvalue().encode("utf-8")
    buf.seek(0)
    buf.truncate(0)

    for row in rows:
        record = _row_to_record(row)
        csv_record = dict(record)
        csv_record["meta_json"] = (
            json.dumps(record["meta_json"], ensure_ascii=False, separators=(",", ":"))
            if record["meta_json"] is not None
            else ""
        )
        csv_record = {
            column: _neutralize_csv_formula(csv_record[column])
            for column in _CSV_COLUMNS
        }
        writer.writerow(csv_record)
        yield buf.getvalue().encode("utf-8")
        buf.seek(0)
        buf.truncate(0)


@router.get("/admin/audit/export")
def export_audit_logs(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    format: Literal["csv", "ndjson"] = Query(default="ndjson"),
    limit: int | None = Query(default=None, ge=1),
):
    conditions = []
    if from_ts is not None:
        conditions.append(AuditLog.ts_utc >= from_ts)
    if to_ts is not None:
        conditions.append(AuditLog.ts_utc <= to_ts)
    if current_user.client_id:
        conditions.append(AuditLog.client_id == current_user.client_id)

    stmt = select(AuditLog).order_by(AuditLog.ts_utc.asc(), AuditLog.id.asc())
    if conditions:
        stmt = stmt.where(*conditions)
    if limit is not None:
        stmt = stmt.limit(int(limit))

    total_stmt = select(func.count(AuditLog.id))
    if conditions:
        total_stmt = total_stmt.where(*conditions)
    total_count = int(db.execute(total_stmt).scalar() or 0)
    exported_count = min(total_count, int(limit)) if limit is not None else total_count

    log_event(
        db=db,
        event_type="AUDIT_EXPORT_REQUESTED",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "from": from_ts.isoformat() if from_ts else None,
            "to": to_ts.isoformat() if to_ts else None,
            "format": format,
            "limit": limit,
        },
    )

    rows = db.execute(stmt).scalars().all()

    log_event(
        db=db,
        event_type="AUDIT_EXPORT_COMPLETED",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "from": from_ts.isoformat() if from_ts else None,
            "to": to_ts.isoformat() if to_ts else None,
            "format": format,
            "limit": limit,
            "rows": exported_count,
        },
    )

    if format == "csv":
        filename = "audit_export.csv"
        return StreamingResponse(
            _csv_iterator(rows),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    filename = "audit_export.ndjson"
    return StreamingResponse(
        _ndjson_iterator(rows),
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
