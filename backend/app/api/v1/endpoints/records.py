from __future__ import annotations

import hashlib
import json
import csv
from pathlib import Path
from io import StringIO
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.customs.dataset.schema_v1 import parse_dataset_v1
from app.customs.dataset.validator import validate_dataset_v1
from app.customs.xml.preview import generate_xml_preview
from app.integrations.records_submission_bridge import build_submission_from_record
from app.core.config import settings
from app.core.deps import get_current_user, get_db
from app.models.user import User
from app.schemas.record import (
    RecordDatasetCreateIn,
    RecordDatasetDiffItemOut,
    RecordDatasetDiffOut,
    RecordDatasetHistoryItemOut,
    RecordDatasetOut,
    RecordDatasetValidationOut,
    RecordDatasetXmlPreviewOut,
    RecordGuaranteeReleaseOut,
    RecordGuaranteeReservationOut,
    RecordGuaranteeReserveIn,
    RecordCreateIn,
    RecordDetailOut,
    RecordDocumentLinkIn,
    RecordDocumentLinkOut,
    DatasetValidationIssueOut,
    GuaranteeOut,
    GuaranteeReservationHistoryItemOut,
    RecordListItemOut,
    RecordMessageOut,
    RecordProfileCreateIn,
    RecordProfileOut,
    RecordProfileUpdateIn,
    RecordSubmissionArmIn,
    RecordAgentHttpJobEnqueueIn,
    RecordAgentJobEnqueueOut,
    RecordSubmissionOut,
    RecordSubmissionSubmitOut,
    StockBalanceOut,
    StockEventCreateIn,
    StockLedgerItemOut,
    StockTemporaryStorageOverdueOut,
)
from app.services.audit import log_event
from app.schemas.record import RecordIe515ExportIn, RecordIe515ExportOut, RecordXmlArtifactCreateIn
from app.db.order_submissions_repo import allocate_next_lrn

router = APIRouter()


def _audit_record_transition(**kwargs):
    # The audit writer commits business state and audit together.
    # A failed writer must release locks and roll back the entire transition.
    try:
        log_event(**kwargs)
    except Exception:
        kwargs['db'].rollback()
        raise


@router.get('/records/{record_id}/manual-test-status')
def manual_test_status(record_id: int, response: Response, dataset_id: int = Query(gt=0),
                       db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from app.domain.bap.manual_test_status import inspect_status
    response.headers['Cache-Control'] = 'no-store'
    return inspect_status(db, current_user, record_id, dataset_id)

_ALLOWED_FILTER_KEYS = {
    "record_type",
    "status",
    "submission_status",
    "q",
    "date_from",
    "date_to",
    "mrn",
    "lrn",
    "reference_no",
    "customs_office_code",
    "procedure_code",
    "last_message_type",
}
_ALLOWED_COLUMN_KEYS = {"key", "visible", "width", "order"}
_ALLOWED_SORT_KEYS = {"field", "direction"}
_ALLOWED_GROUP_KEYS = {"field", "enabled"}
_STOCK_EVENT_TYPES = {"in", "out", "adjust"}
_STOCK_LOCATION_TYPES = {"warehouse", "temporary_storage", "transit", "released"}
_SUBMISSION_MODES = {"mock", "real"}


def _role_name(current_user: User) -> str:
    return str(getattr(getattr(current_user, "role", None), "name", "") or "")


def _is_admin_or_manager(current_user: User) -> bool:
    return _role_name(current_user) in {"admin", "manager"}


def _is_client(current_user: User) -> bool:
    return _role_name(current_user) == "client"


def _is_postgres(db: Session) -> bool:
    bind = db.get_bind()
    if bind is None:
        return False
    return str(bind.dialect.name).lower() == "postgresql"


def _require_records_access(current_user: User) -> None:
    if not (_is_admin_or_manager(current_user) or _is_client(current_user)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


def _authorized_client_filter(
    db: Session,
    *,
    current_user: User,
    requested_client_id: int | None,
    not_found_detail: str,
) -> int | None:
    from app.core.client_resource_access import can_access_client
    from app.core.global_mb_policy import is_designated_global_mb_admin

    actor_client_id = getattr(current_user, "client_id", None)
    if not can_access_client(current_user, actor_client_id, db=db):
        raise HTTPException(status_code=403, detail="Forbidden")
    if requested_client_id is None:
        if is_designated_global_mb_admin(current_user):
            return None
        return int(actor_client_id)
    if not can_access_client(current_user, requested_client_id, db=db):
        raise HTTPException(status_code=404, detail=not_found_detail)
    return int(requested_client_id)


def _parse_date_or_422(value: str | None, field_name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"invalid_{field_name}") from exc


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _int_or_default(value: object, default: int) -> int:
    if isinstance(value, int):
        return value
    return default


def _optional_positive_int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.isdigit():
            parsed = int(stripped)
            return parsed if parsed > 0 else None
    return None


def _optional_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
    return None


def _sqlite_last_insert_rowid(db: Session) -> int:
    return int(db.execute(text("SELECT last_insert_rowid()")).scalar_one())


def _ensure_record_scope_or_404(db: Session, *, record_id: int, current_user: User) -> dict:
    row = db.execute(
        text(
            """
            SELECT id, client_id, record_type, status, is_archived, archived_at, mrn, lrn, reference_no,
                   declarant_snapshot_json, consignor_snapshot_json, consignee_snapshot_json, carrier_snapshot_json,
                   customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
            FROM records
            WHERE id = :record_id
            """
        ),
        {"record_id": record_id},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="record_not_found")
    from app.core.client_resource_access import can_access_client
    if not can_access_client(current_user, row["client_id"], db=db):
        raise HTTPException(status_code=404, detail="record_not_found")
    return dict(row)


def _json_from_maybe_text(value: object, default: object) -> object:
    if value is None:
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return default
    return value


def _ensure_dict_with_allowed_keys(data: object, *, allowed: set[str], field_name: str) -> dict:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail=f"invalid_{field_name}")
    invalid = sorted(set(data.keys()) - allowed)
    if invalid:
        raise HTTPException(status_code=422, detail=f"invalid_{field_name}_keys")
    return data


def _ensure_list_of_dicts_with_allowed_keys(data: object, *, allowed: set[str], field_name: str) -> list[dict]:
    if data is None:
        return []
    if not isinstance(data, list):
        raise HTTPException(status_code=422, detail=f"invalid_{field_name}")
    out: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            raise HTTPException(status_code=422, detail=f"invalid_{field_name}")
        invalid = sorted(set(item.keys()) - allowed)
        if invalid:
            raise HTTPException(status_code=422, detail=f"invalid_{field_name}_keys")
        out.append(item)
    return out


def _profile_payload_to_storage(
    *,
    filters_json: object,
    columns_json: object,
    sort_json: object,
    group_json: object,
) -> dict:
    filters = _ensure_dict_with_allowed_keys(filters_json, allowed=_ALLOWED_FILTER_KEYS, field_name="filters_json")
    columns = _ensure_list_of_dicts_with_allowed_keys(columns_json, allowed=_ALLOWED_COLUMN_KEYS, field_name="columns_json")
    sort = _ensure_list_of_dicts_with_allowed_keys(sort_json, allowed=_ALLOWED_SORT_KEYS, field_name="sort_json")
    group = _ensure_list_of_dicts_with_allowed_keys(group_json, allowed=_ALLOWED_GROUP_KEYS, field_name="group_json")
    return {
        "filters": filters,
        "columns": columns,
        "sort": sort,
        "group": group,
    }


def _profile_row_to_out(row: dict) -> RecordProfileOut:
    payload = _json_from_maybe_text(row.get("filters_json"), {})
    if not isinstance(payload, dict):
        payload = {}
    filters = payload.get("filters") if isinstance(payload.get("filters"), dict) else {}
    columns = payload.get("columns") if isinstance(payload.get("columns"), list) else []
    sort = payload.get("sort") if isinstance(payload.get("sort"), list) else []
    group = payload.get("group") if isinstance(payload.get("group"), list) else []
    return RecordProfileOut(
        id=int(row["id"]),
        client_id=int(row["client_id"]),
        owner_user_id=int(row["owner_user_id"]) if row.get("owner_user_id") is not None else None,
        name=str(row["name"]),
        is_shared=bool(row["is_shared"]),
        filters_json=filters,
        columns_json=columns,
        sort_json=sort,
        group_json=group,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _ensure_profile_scope_or_404(db: Session, *, profile_id: int, current_user: User) -> dict:
    row = db.execute(
        text(
            """
            SELECT id, client_id, owner_user_id, name, is_shared, filters_json, created_at, updated_at
            FROM list_profiles
            WHERE id = :profile_id AND client_id = :client_id
            """
        ),
        {"profile_id": int(profile_id), "client_id": int(current_user.client_id)},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="profile_not_found")
    row_d = dict(row)
    if row_d.get('name') in ('__em_journal_columns_v1__','__em_journal_filters_v1__','__ex_goods_import_v1__'):
        raise HTTPException(status_code=404, detail="profile_not_found")
    is_owner = row_d.get("owner_user_id") is not None and int(row_d["owner_user_id"]) == int(current_user.id)
    is_shared = bool(row_d.get("is_shared"))
    if _is_client(current_user):
        if not is_owner:
            raise HTTPException(status_code=404, detail="profile_not_found")
    elif _is_admin_or_manager(current_user):
        if not (is_owner or is_shared):
            raise HTTPException(status_code=404, detail="profile_not_found")
    else:
        raise HTTPException(status_code=403, detail="Forbidden")
    return row_d


def _hash_dataset(dataset_json: dict) -> str:
    raw = json.dumps(dataset_json, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _dataset_row_to_out(row: dict) -> RecordDatasetOut:
    raw_dataset = _json_from_maybe_text(row.get("dataset_json"), {})
    dataset_json = raw_dataset if isinstance(raw_dataset, dict) else {}
    return RecordDatasetOut(
        id=int(row["id"]),
        record_id=int(row["record_id"]),
        version_no=int(row["version_no"]),
        dataset_json=dataset_json,
        dataset_sha256=str(row["dataset_sha256"]),
        status=str(row["status"]),
        created_at=row["created_at"],
        created_by_user_id=int(row["created_by_user_id"]) if row.get("created_by_user_id") is not None else None,
    )


def _dataset_row_to_history_out(row: dict) -> RecordDatasetHistoryItemOut:
    return RecordDatasetHistoryItemOut(
        id=int(row["id"]),
        version_no=int(row["version_no"]),
        status=str(row["status"]),
        created_at=row["created_at"],
        created_by_user_id=int(row["created_by_user_id"]) if row.get("created_by_user_id") is not None else None,
        dataset_sha256=str(row["dataset_sha256"]),
    )


def _flatten_json_paths(value: object, prefix: str = "") -> dict[str, object]:
    out: dict[str, object] = {}
    if isinstance(value, dict):
        for key in sorted(value.keys()):
            child_prefix = f"{prefix}.{key}" if prefix else str(key)
            out.update(_flatten_json_paths(value[key], child_prefix))
        return out
    if isinstance(value, list):
        for idx, item in enumerate(value):
            child_prefix = f"{prefix}[{idx}]" if prefix else f"[{idx}]"
            out.update(_flatten_json_paths(item, child_prefix))
        return out
    out[prefix or "$"] = value
    return out


def _to_decimal_2(value: object) -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def _estimate_reserve_amount(dataset_json: dict) -> Decimal:
    goods_items = dataset_json.get("goods_items")
    if not isinstance(goods_items, list):
        return Decimal("0.00")
    total = Decimal("0.00")
    for item in goods_items:
        if not isinstance(item, dict):
            continue
        candidate = item.get("gross_mass")
        if candidate in (None, ""):
            candidate = item.get("net_mass")
        total += _to_decimal_2(candidate)
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _ensure_dataset_for_record_or_404(db: Session, *, record_id: int, dataset_id: int) -> dict:
    row = db.execute(
        text(
            """
            SELECT id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
            FROM record_datasets
            WHERE id = :dataset_id AND record_id = :record_id
            """
        ),
        {"dataset_id": int(dataset_id), "record_id": int(record_id)},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="dataset_not_found")
    return dict(row)


def _submission_row_to_out(row: dict) -> RecordSubmissionOut:
    return RecordSubmissionOut(
        id=int(row["id"]),
        record_id=int(row["record_id"]),
        dataset_id=int(row["dataset_id"]),
        submit_mode=str(row["submit_mode"]),
        status=str(row["status"]),
        error_code=str(row["error_code"]) if row.get("error_code") is not None else None,
        error_message=str(row["error_message"]) if row.get("error_message") is not None else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        created_by_user_id=int(row["created_by_user_id"]) if row.get("created_by_user_id") is not None else None,
    )


def _ensure_submission_scope_or_404(db: Session, *, record_id: int, submission_id: int) -> dict:
    row = db.execute(
        text(
            """
            SELECT id, record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
            FROM record_submissions
            WHERE id = :submission_id AND record_id = :record_id
            """
        ),
        {"submission_id": int(submission_id), "record_id": int(record_id)},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="submission_not_found")
    return dict(row)


def _ensure_guarantee_reservation_schema(db: Session) -> None:
    try:
        db.execute(text("SELECT id FROM guarantee_reservations LIMIT 1")).first()
    except Exception:
        raise HTTPException(status_code=409, detail="guarantee_schema_missing")


def _reservation_row_to_out(row: dict, *, dataset_id: int | None = None) -> RecordGuaranteeReservationOut:
    return RecordGuaranteeReservationOut(
        reservation_id=int(row["reservation_id"]),
        record_id=int(row["record_id"]),
        dataset_id=dataset_id,
        guarantee_id=int(row["guarantee_id"]),
        guarantee_no=str(row["guarantee_no"]),
        action=str(row["action"]),
        amount=float(row["amount"]),
        amount_reserved_after=float(row["amount_reserved_after"]),
        currency=str(row["currency"]),
        created_at=row["created_at"],
    )


def _reservation_history_row_to_out(row: dict) -> GuaranteeReservationHistoryItemOut:
    return GuaranteeReservationHistoryItemOut(
        id=int(row["id"]),
        client_id=int(row["client_id"]),
        guarantee_id=int(row["guarantee_id"]),
        guarantee_no=str(row["guarantee_no"]),
        currency=str(row["currency"]),
        record_id=int(row["record_id"]) if row.get("record_id") is not None else None,
        action=str(row["action"]),
        amount=float(row["amount"]),
        reference_no=str(row["reference_no"]) if row.get("reference_no") is not None else None,
        created_at=row["created_at"],
    )


def _guarantee_row_to_out(row: dict) -> GuaranteeOut:
    total = _to_decimal_2(row.get("amount_total"))
    reserved = _to_decimal_2(row.get("amount_reserved"))
    available = total - reserved
    return GuaranteeOut(
        id=int(row["id"]),
        client_id=int(row["client_id"]),
        guarantee_no=str(row["guarantee_no"]),
        currency=str(row.get("currency") or "EUR"),
        amount_total=float(total),
        amount_reserved=float(reserved),
        amount_available=float(available),
        status=str(row["status"]),
        valid_from=str(row["valid_from"]) if row.get("valid_from") is not None else None,
        valid_to=str(row["valid_to"]) if row.get("valid_to") is not None else None,
        updated_at=row["updated_at"],
    )


def _stock_ledger_row_to_out(row: dict) -> StockLedgerItemOut:
    return StockLedgerItemOut(
        id=int(row["id"]),
        client_id=int(row["client_id"]),
        record_id=int(row["record_id"]) if row.get("record_id") is not None else None,
        goods_unit_id=int(row["goods_unit_id"]) if row.get("goods_unit_id") is not None else None,
        line_no=int(row["line_no"]) if row.get("line_no") is not None else None,
        commodity_code=str(row["commodity_code"]) if row.get("commodity_code") is not None else None,
        event_type=str(row["event_type"]),
        location_type=str(row["location_type"]),
        location_ref=str(row["location_ref"]) if row.get("location_ref") is not None else None,
        qty_delta=float(row["qty_delta"]),
        balance_after=float(row["balance_after"]) if row.get("balance_after") is not None else None,
        uom=str(row["uom"]) if row.get("uom") is not None else None,
        note=str(row["note"]) if row.get("note") is not None else None,
        reference_no=str(row["reference_no"]) if row.get("reference_no") is not None else None,
        event_at=row["event_at"],
        created_at=row["created_at"],
    )


def _ensure_stock_schema(db: Session) -> None:
    try:
        db.execute(text("SELECT location_type, location_ref, uom, note FROM stock_ledger LIMIT 1")).first()
    except Exception:
        raise HTTPException(status_code=409, detail="stock_schema_missing")


def _normalize_location_ref(value: str | None) -> str:
    normalized = str(value or "").strip()
    return normalized


def _as_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo is not None else value
    if isinstance(value, str):
        text_value = value.strip()
        if not text_value:
            return None
        try:
            return _as_datetime(datetime.fromisoformat(text_value.replace("Z", "+00:00")))
        except Exception:
            return None
    return None


def _ensure_dataset_scope_or_404(
    db: Session,
    *,
    record_id: int,
    dataset_id: int,
    current_user: User,
) -> tuple[dict, dict]:
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    row = db.execute(
        text(
            """
            SELECT id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
            FROM record_datasets
            WHERE id = :dataset_id AND record_id = :record_id
            """
        ),
        {"dataset_id": int(dataset_id), "record_id": int(record_id)},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="dataset_not_found")
    return record, dict(row)


@router.get("/records", response_model=list[RecordListItemOut])
def list_records(
    record_type: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    is_archived: bool | None = Query(default=None),
    dataset_status: str | None = Query(default=None),
    submission_status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[RecordListItemOut]:
    _require_records_access(current_user)
    from app.core.client_resource_access import can_access_client
    from app.core.global_mb_policy import is_designated_global_mb_admin
    if not can_access_client(current_user, current_user.client_id, db=db):
        raise HTTPException(status_code=403, detail="Forbidden")
    from app.domain.bap.manual_summary import record_status_sql
    submission_status_expr = record_status_sql(db)

    record_type = _optional_str(record_type)
    status_filter = _optional_str(status_filter)
    is_archived = _optional_bool(is_archived)
    dataset_status = _optional_str(dataset_status)
    submission_status = _optional_str(submission_status)
    q = _optional_str(q)
    date_from = _optional_str(date_from)
    date_to = _optional_str(date_to)
    limit = _int_or_default(limit, 50)
    offset = _int_or_default(offset, 0)

    parsed_from = _parse_date_or_422(date_from, "date_from")
    parsed_to = _parse_date_or_422(date_to, "date_to")
    if parsed_from and parsed_to and parsed_to < parsed_from:
        raise HTTPException(status_code=422, detail="invalid_date_range")

    where = []
    params: dict[str, object] = {"limit": int(limit), "offset": int(offset)}

    if not is_designated_global_mb_admin(current_user):
        where.append("r.client_id = :client_id")
        params["client_id"] = int(current_user.client_id)
    if record_type:
        where.append("r.record_type = :record_type")
        params["record_type"] = record_type
    if status_filter:
        where.append("r.status = :status_filter")
        params["status_filter"] = status_filter
    if is_archived is not None:
        where.append("r.is_archived = :is_archived")
        params["is_archived"] = is_archived
    if dataset_status:
        where.append("rd.status = :dataset_status")
        params["dataset_status"] = dataset_status
    if submission_status:
        where.append(submission_status_expr + " = :submission_status")
        params["submission_status"] = submission_status
    if q:
        where.append("(LOWER(COALESCE(r.mrn, '')) LIKE :q OR LOWER(COALESCE(r.lrn, '')) LIKE :q OR LOWER(COALESCE(r.reference_no, '')) LIKE :q)")
        params["q"] = f"%{q.lower()}%"
    if parsed_from:
        where.append("r.created_at >= :date_from")
        params["date_from"] = datetime.combine(parsed_from, time.min)
    if parsed_to:
        where.append("r.created_at < :date_to")
        params["date_to"] = datetime.combine(parsed_to + timedelta(days=1), time.min)

    sql = f"""
        SELECT r.id, r.client_id, r.record_type, r.status, r.is_archived, r.archived_at, r.mrn, r.lrn, r.reference_no,
               r.customs_office_code, r.procedure_code, r.last_message_type, r.last_message_at,
               rd.version_no AS dataset_latest_version_no,
               rd.status AS dataset_latest_status,
               rd.created_at AS dataset_latest_at,
               {submission_status_expr} AS submission_latest_status,
               rs.submit_mode AS submission_latest_mode,
               rs.created_at AS submission_latest_at,
               r.created_at, r.updated_at
        FROM records r
        LEFT JOIN (
            SELECT d.record_id, d.version_no, d.status, d.created_at
            FROM record_datasets d
            JOIN (
                SELECT record_id, MAX(version_no) AS max_version_no
                FROM record_datasets
                GROUP BY record_id
            ) lv
            ON lv.record_id = d.record_id AND lv.max_version_no = d.version_no
        ) rd
        ON rd.record_id = r.id
        LEFT JOIN record_submissions rs
        ON rs.id = (
            SELECT s.id
            FROM record_submissions s
            WHERE s.record_id = r.id
            ORDER BY s.created_at DESC, s.id DESC
            LIMIT 1
        )
    """
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY r.created_at DESC LIMIT :limit OFFSET :offset"

    rows = db.execute(text(sql), params).mappings().all()
    return [RecordListItemOut(**dict(row)) for row in rows]


@router.get("/records/profiles", response_model=list[RecordProfileOut])
def list_record_profiles(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[RecordProfileOut]:
    _require_records_access(current_user)
    if _is_client(current_user):
        rows = db.execute(
            text(
                """
                SELECT id, client_id, owner_user_id, name, is_shared, filters_json, created_at, updated_at
                FROM list_profiles
                WHERE client_id = :client_id AND owner_user_id = :owner_user_id AND name NOT IN ('__em_journal_columns_v1__','__em_journal_filters_v1__','__ex_goods_import_v1__')
                ORDER BY updated_at DESC
                """
            ),
            {"client_id": int(current_user.client_id), "owner_user_id": int(current_user.id)},
        ).mappings().all()
    else:
        rows = db.execute(
            text(
                """
                SELECT id, client_id, owner_user_id, name, is_shared, filters_json, created_at, updated_at
                FROM list_profiles
                WHERE client_id = :client_id AND (owner_user_id = :owner_user_id OR is_shared = TRUE) AND name NOT IN ('__em_journal_columns_v1__','__em_journal_filters_v1__','__ex_goods_import_v1__')
                ORDER BY updated_at DESC
                """
            ),
            {"client_id": int(current_user.client_id), "owner_user_id": int(current_user.id)},
        ).mappings().all()
    return [_profile_row_to_out(dict(row)) for row in rows]


@router.post("/records/profiles", response_model=RecordProfileOut, status_code=status.HTTP_201_CREATED)
def create_record_profile(
    payload: RecordProfileCreateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordProfileOut:
    _require_records_access(current_user)
    if payload.name.strip() in ('__em_journal_columns_v1__','__em_journal_filters_v1__','__ex_goods_import_v1__'):
        raise HTTPException(status_code=422, detail="reserved_profile_name")
    if _is_client(current_user) and payload.is_shared:
        raise HTTPException(status_code=403, detail="Forbidden")

    client_id = getattr(current_user, "client_id", None)
    if client_id is None:
        raise HTTPException(status_code=422, detail="client_id_missing")

    storage_payload = _profile_payload_to_storage(
        filters_json=payload.filters_json,
        columns_json=payload.columns_json,
        sort_json=payload.sort_json,
        group_json=payload.group_json,
    )

    now = datetime.utcnow()
    inserted = db.execute(
        text(
            """
            INSERT INTO list_profiles (client_id, owner_user_id, name, is_shared, filters_json, created_at, updated_at)
            VALUES (:client_id, :owner_user_id, :name, :is_shared, :filters_json, :created_at, :updated_at)
            RETURNING id, client_id, owner_user_id, name, is_shared, filters_json, created_at, updated_at
            """
        ),
        {
            "client_id": int(client_id),
            "owner_user_id": int(current_user.id),
            "name": payload.name.strip(),
            "is_shared": bool(payload.is_shared),
            "filters_json": json.dumps(storage_payload),
            "created_at": now,
            "updated_at": now,
        },
    ).mappings().first()
    db.commit()
    if not inserted:
        raise HTTPException(status_code=500, detail="profile_create_failed")

    inserted_d = dict(inserted)
    log_event(
        db=db,
        event_type="profile.created",
        client_id=int(inserted_d["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "profile_id": int(inserted_d["id"]),
            "is_shared": bool(inserted_d["is_shared"]),
            "name": str(inserted_d["name"]),
        },
    )
    return _profile_row_to_out(inserted_d)


@router.put("/records/profiles/{profile_id}", response_model=RecordProfileOut)
def update_record_profile(
    profile_id: int,
    payload: RecordProfileUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordProfileOut:
    _require_records_access(current_user)
    existing = _ensure_profile_scope_or_404(db, profile_id=profile_id, current_user=current_user)
    is_owner = existing.get("owner_user_id") is not None and int(existing["owner_user_id"]) == int(current_user.id)
    if not is_owner:
        raise HTTPException(status_code=403, detail="Forbidden")

    target_is_shared = bool(existing.get("is_shared")) if payload.is_shared is None else bool(payload.is_shared)
    if _is_client(current_user) and target_is_shared:
        raise HTTPException(status_code=403, detail="Forbidden")

    existing_payload = _json_from_maybe_text(existing.get("filters_json"), {})
    if not isinstance(existing_payload, dict):
        existing_payload = {}
    merged_filters = existing_payload.get("filters", {}) if isinstance(existing_payload.get("filters"), dict) else {}
    merged_columns = existing_payload.get("columns", []) if isinstance(existing_payload.get("columns"), list) else []
    merged_sort = existing_payload.get("sort", []) if isinstance(existing_payload.get("sort"), list) else []
    merged_group = existing_payload.get("group", []) if isinstance(existing_payload.get("group"), list) else []

    if payload.filters_json is not None:
        merged_filters = payload.filters_json
    if payload.columns_json is not None:
        merged_columns = payload.columns_json
    if payload.sort_json is not None:
        merged_sort = payload.sort_json
    if payload.group_json is not None:
        merged_group = payload.group_json

    storage_payload = _profile_payload_to_storage(
        filters_json=merged_filters,
        columns_json=merged_columns,
        sort_json=merged_sort,
        group_json=merged_group,
    )
    target_name = str(existing["name"]).strip() if payload.name is None else payload.name.strip()
    if target_name in ('__em_journal_columns_v1__','__em_journal_filters_v1__','__ex_goods_import_v1__'):
        raise HTTPException(status_code=422, detail="reserved_profile_name")
    if not target_name:
        raise HTTPException(status_code=422, detail="invalid_name")

    updated = db.execute(
        text(
            """
            UPDATE list_profiles
            SET name = :name,
                is_shared = :is_shared,
                filters_json = :filters_json,
                updated_at = :updated_at
            WHERE id = :profile_id
            RETURNING id, client_id, owner_user_id, name, is_shared, filters_json, created_at, updated_at
            """
        ),
        {
            "profile_id": int(profile_id),
            "name": target_name,
            "is_shared": target_is_shared,
            "filters_json": json.dumps(storage_payload),
            "updated_at": datetime.utcnow(),
        },
    ).mappings().first()
    db.commit()
    if not updated:
        raise HTTPException(status_code=404, detail="profile_not_found")

    updated_d = dict(updated)
    log_event(
        db=db,
        event_type="profile.updated",
        client_id=int(updated_d["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "profile_id": int(updated_d["id"]),
            "is_shared": bool(updated_d["is_shared"]),
            "name": str(updated_d["name"]),
        },
    )
    return _profile_row_to_out(updated_d)


@router.delete("/records/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_record_profile(
    profile_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    _require_records_access(current_user)
    existing = _ensure_profile_scope_or_404(db, profile_id=profile_id, current_user=current_user)
    is_owner = existing.get("owner_user_id") is not None and int(existing["owner_user_id"]) == int(current_user.id)
    if not is_owner:
        raise HTTPException(status_code=403, detail="Forbidden")

    db.execute(text("DELETE FROM list_profiles WHERE id = :profile_id"), {"profile_id": int(profile_id)})
    db.commit()
    log_event(
        db=db,
        event_type="profile.deleted",
        client_id=int(existing["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={"profile_id": int(profile_id), "name": str(existing["name"])},
    )
    return None


@router.post("/records/{record_id}/dataset", response_model=RecordDatasetOut, status_code=status.HTTP_201_CREATED)
def create_record_dataset(
    record_id: int,
    payload: RecordDatasetCreateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDatasetOut:
    _require_records_access(current_user)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    normalized_dataset, parse_errors = parse_dataset_v1(payload.dataset_json)
    if parse_errors:
        raise HTTPException(status_code=422, detail={"errors": parse_errors})

    if str(normalized_dataset.get("record_type") or "") != str(record.get("record_type") or ""):
        raise HTTPException(status_code=422, detail="record_type_mismatch")

    if _is_postgres(db):
        db.execute(text('SELECT id FROM records WHERE id=:rid FOR UPDATE'), {'rid':record_id}).one()
    next_version = db.execute(
        text("SELECT COALESCE(MAX(version_no), 0) + 1 FROM record_datasets WHERE record_id = :record_id"),
        {"record_id": int(record_id)},
    ).scalar_one()
    now = datetime.utcnow()
    params = {
        "record_id": int(record_id),
        "version_no": int(next_version),
        "dataset_json": json.dumps(normalized_dataset),
        "dataset_sha256": _hash_dataset(normalized_dataset),
        "status": "draft",
        "created_at": now,
        "created_by_user_id": int(current_user.id),
    }
    if _is_postgres(db):
        inserted = db.execute(
            text(
                """
                INSERT INTO record_datasets (
                    record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                )
                VALUES (
                    :record_id, :version_no, :dataset_json, :dataset_sha256, :status, :created_at, :created_by_user_id
                )
                RETURNING id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                """
            ),
            params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                INSERT INTO record_datasets (
                    record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                )
                VALUES (
                    :record_id, :version_no, :dataset_json, :dataset_sha256, :status, :created_at, :created_by_user_id
                )
                """
            ),
            params,
        )
        inserted = db.execute(
            text(
                """
                SELECT id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                FROM record_datasets
                WHERE id = :dataset_id
                """
            ),
            {"dataset_id": _sqlite_last_insert_rowid(db)},
        ).mappings().first()
    if not inserted:
        raise HTTPException(status_code=500, detail="dataset_create_failed")

    inserted_d = dict(inserted)
    from app.services.record_xml_artifacts import persist_for_save
    artifact=persist_for_save(db,record_id,current_user.id,dataset_id=inserted_d['id'])
    log_event(
        db=db,
        event_type="dataset.created",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "xml_artifact": artifact,
            "record_id": int(record_id),
            "dataset_id": int(inserted_d["id"]),
            "version_no": int(inserted_d["version_no"]),
            "status": str(inserted_d["status"]),
        },
    )
    result=_dataset_row_to_out(inserted_d)
    result.xml_artifact=artifact
    return result


@router.get("/records/{record_id}/dataset", response_model=list[RecordDatasetHistoryItemOut])
def list_record_datasets(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[RecordDatasetHistoryItemOut]:
    _require_records_access(current_user)
    _ = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    rows = db.execute(
        text(
            """
            SELECT id, version_no, status, created_at, created_by_user_id, dataset_sha256
            FROM record_datasets
            WHERE record_id = :record_id
            ORDER BY version_no DESC
            """
        ),
        {"record_id": int(record_id)},
    ).mappings().all()
    return [_dataset_row_to_history_out(dict(row)) for row in rows]


@router.get("/records/{record_id}/dataset/latest", response_model=RecordDatasetOut)
def get_latest_record_dataset(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDatasetOut:
    _require_records_access(current_user)
    _ = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    row = db.execute(
        text(
            """
            SELECT id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
            FROM record_datasets
            WHERE record_id = :record_id
            ORDER BY version_no DESC
            LIMIT 1
            """
        ),
        {"record_id": int(record_id)},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="dataset_not_found")
    return _dataset_row_to_out(dict(row))


@router.get("/records/{record_id}/dataset/diff", response_model=RecordDatasetDiffOut)
def get_record_dataset_diff(
    record_id: int,
    request: Request,
    from_id: int = Query(ge=1),
    to_id: int = Query(ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDatasetDiffOut:
    _require_records_access(current_user)
    record, from_row = _ensure_dataset_scope_or_404(
        db,
        record_id=record_id,
        dataset_id=from_id,
        current_user=current_user,
    )
    _, to_row = _ensure_dataset_scope_or_404(
        db,
        record_id=record_id,
        dataset_id=to_id,
        current_user=current_user,
    )

    from_json_raw = _json_from_maybe_text(from_row.get("dataset_json"), {})
    to_json_raw = _json_from_maybe_text(to_row.get("dataset_json"), {})
    from_json = from_json_raw if isinstance(from_json_raw, dict) else {}
    to_json = to_json_raw if isinstance(to_json_raw, dict) else {}

    from_flat = _flatten_json_paths(from_json)
    to_flat = _flatten_json_paths(to_json)
    all_paths = sorted(set(from_flat.keys()) | set(to_flat.keys()))
    changed_paths = [
        RecordDatasetDiffItemOut(path=path, **{"from": from_flat.get(path), "to": to_flat.get(path)})
        for path in all_paths
        if from_flat.get(path) != to_flat.get(path)
    ]

    log_event(
        db=db,
        event_type="dataset.diff_viewed",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "from_id": int(from_id),
            "to_id": int(to_id),
            "changed_paths_count": len(changed_paths),
        },
    )

    return RecordDatasetDiffOut(
        record_id=int(record_id),
        from_id=int(from_id),
        to_id=int(to_id),
        changed_paths=changed_paths,
    )


@router.get("/records/{record_id}/dataset/{dataset_id}", response_model=RecordDatasetOut)
def get_record_dataset_by_id(
    record_id: int,
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDatasetOut:
    _require_records_access(current_user)
    _, dataset_row = _ensure_dataset_scope_or_404(
        db,
        record_id=record_id,
        dataset_id=dataset_id,
        current_user=current_user,
    )
    return _dataset_row_to_out(dataset_row)


@router.post("/records/{record_id}/dataset/{dataset_id}/validate", response_model=RecordDatasetValidationOut)
def validate_record_dataset(
    record_id: int,
    dataset_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDatasetValidationOut:
    _require_records_access(current_user)
    record, dataset_row = _ensure_dataset_scope_or_404(
        db,
        record_id=record_id,
        dataset_id=dataset_id,
        current_user=current_user,
    )
    dataset_json = _json_from_maybe_text(dataset_row.get("dataset_json"), {})
    validation = validate_dataset_v1(dataset_json if isinstance(dataset_json, dict) else {})
    if validation.get("ok"):
        _require_current_form_review(db, current_user.id, record_id, dataset_id, dataset_json)
    target_status = str(dataset_row.get("status") or "draft")
    if bool(validation.get("ok")):
        target_status = "validated"
        if str(dataset_row.get("status") or "") != "validated":
            db.execute(
                text("UPDATE record_datasets SET status = :status WHERE id = :dataset_id"),
                {"status": "validated", "dataset_id": int(dataset_id)},
            )
            db.commit()

    log_event(
        db=db,
        event_type="dataset.validated",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "dataset_id": int(dataset_id),
            "ok": bool(validation.get("ok")),
            "errors_count": len(validation.get("errors") or []),
            "status": target_status,
        },
    )

    errors = [
        DatasetValidationIssueOut(path=str(item.get("path") or "$"), message=str(item.get("message") or "invalid"))
        for item in (validation.get("errors") or [])
        if isinstance(item, dict)
    ]
    return RecordDatasetValidationOut(
        dataset_id=int(dataset_id),
        status=target_status,
        ok=bool(validation.get("ok")),
        errors=errors,
    )


@router.post("/records/{record_id}/dataset/{dataset_id}/xml_preview", response_model=RecordDatasetXmlPreviewOut)
def create_record_dataset_xml_preview(
    record_id: int,
    dataset_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDatasetXmlPreviewOut:
    _require_records_access(current_user)
    record, dataset_row = _ensure_dataset_scope_or_404(
        db,
        record_id=record_id,
        dataset_id=dataset_id,
        current_user=current_user,
    )
    dataset_json = _json_from_maybe_text(dataset_row.get("dataset_json"), {})
    xml_text = generate_xml_preview(
        str(record.get("record_type") or ""),
        dataset_json if isinstance(dataset_json, dict) else {},
    )
    xsd_validation = None
    metadata = dataset_json.get('metadata', {}) if isinstance(dataset_json, dict) else {}
    if str(record.get('record_type') or '') == 'EX' and isinstance(metadata, dict) and metadata.get('customs_form_id') == 'ex-ie515-3.10':
        from app.services.ex_xsd_check import check_ex_preview
        xsd_validation = check_ex_preview(xml_text, record.get('lrn'))
    log_event(
        db=db,
        event_type="dataset.xml_preview_generated",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "dataset_id": int(dataset_id),
            "xml_size_bytes": len(xml_text.encode("utf-8")),
        },
    )
    return RecordDatasetXmlPreviewOut(
        dataset_id=int(dataset_id),
        record_id=int(record_id),
        xml_text=xml_text,
        xsd_validation=xsd_validation,
    )


@router.post("/records/{record_id}/dataset/{dataset_id}/freeze", response_model=RecordDatasetOut)
def freeze_record_dataset(
    record_id: int,
    dataset_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDatasetOut:
    _require_records_access(current_user)
    record, dataset_row = _ensure_dataset_scope_or_404(
        db,
        record_id=record_id,
        dataset_id=dataset_id,
        current_user=current_user,
    )
    current_status = str(dataset_row.get("status") or "draft")
    from app.services.exporter_gate import require_record_exporter
    require_record_exporter(db, record, dataset_row.get("dataset_json"))
    if current_status in {"validated", "frozen"}:
        _require_current_form_review(db, current_user.id, record_id, dataset_id,
                                    _json_from_maybe_text(dataset_row.get("dataset_json"), {}))
    if current_status == "frozen":
        _audit_record_transition(
            db=db,
            event_type="dataset.frozen",
            client_id=int(record["client_id"]),
            user_id=int(current_user.id),
            request=request,
            meta_dict={
                "record_id": int(record_id),
                "dataset_id": int(dataset_id),
                "status": "frozen",
                "idempotent": True,
            },
        )
        return _dataset_row_to_out(dataset_row)

    if current_status != "validated":
        raise HTTPException(status_code=409, detail="dataset_not_validated")

    if _is_postgres(db):
        updated = db.execute(
            text(
                """
                UPDATE record_datasets
                SET status = 'frozen'
                WHERE id = :dataset_id
                RETURNING id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                """
            ),
            {"dataset_id": int(dataset_id)},
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                UPDATE record_datasets
                SET status = 'frozen'
                WHERE id = :dataset_id
                """
            ),
            {"dataset_id": int(dataset_id)},
        )
        updated = db.execute(
            text(
                """
                SELECT id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                FROM record_datasets
                WHERE id = :dataset_id
                """
            ),
            {"dataset_id": int(dataset_id)},
        ).mappings().first()
    if not updated:
        raise HTTPException(status_code=404, detail="dataset_not_found")

    updated_d = dict(updated)
    response = _dataset_row_to_out(updated_d)
    _audit_record_transition(
        db=db,
        event_type="dataset.frozen",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "dataset_id": int(dataset_id),
            "status": "frozen",
            "idempotent": False,
        },
    )
    return response


@router.post(
    "/records/{record_id}/dataset/{dataset_id}/arm_submission",
    response_model=RecordSubmissionOut,
    status_code=status.HTTP_201_CREATED,
)
def arm_record_submission(
    record_id: int,
    dataset_id: int,
    payload: RecordSubmissionArmIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordSubmissionOut:
    _require_records_access(current_user)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    dataset = _ensure_dataset_for_record_or_404(db, record_id=record_id, dataset_id=dataset_id)
    if str(dataset.get("status") or "") != "frozen":
        raise HTTPException(status_code=409, detail="dataset_not_frozen")
    from app.services.exporter_gate import require_record_exporter
    require_record_exporter(db, record, dataset.get("dataset_json"))

    submit_mode = str(payload.submit_mode or "mock").strip().lower()
    if submit_mode not in _SUBMISSION_MODES:
        raise HTTPException(status_code=422, detail="invalid_submit_mode")

    existing = db.execute(
        text(
            """
            SELECT id, record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
            FROM record_submissions
            WHERE record_id = :record_id AND dataset_id = :dataset_id
            """
        ),
        {"record_id": int(record_id), "dataset_id": int(dataset_id)},
    ).mappings().first()
    if existing:
        return _submission_row_to_out(dict(existing))

    now = datetime.utcnow()
    params = {
        "record_id": int(record_id),
        "dataset_id": int(dataset_id),
        "submit_mode": submit_mode,
        "created_at": now,
        "updated_at": now,
        "created_by_user_id": int(current_user.id),
    }
    if _is_postgres(db):
        inserted = db.execute(
            text(
                """
                INSERT INTO record_submissions (
                    record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
                )
                VALUES (
                    :record_id, :dataset_id, :submit_mode, 'armed', NULL, NULL, :created_at, :updated_at, :created_by_user_id
                )
                RETURNING id, record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
                """
            ),
            params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                INSERT INTO record_submissions (
                    record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
                )
                VALUES (
                    :record_id, :dataset_id, :submit_mode, 'armed', NULL, NULL, :created_at, :updated_at, :created_by_user_id
                )
                """
            ),
            params,
        )
        inserted = db.execute(
            text(
                """
                SELECT id, record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
                FROM record_submissions
                WHERE id = :submission_id
                """
            ),
            {"submission_id": _sqlite_last_insert_rowid(db)},
        ).mappings().first()
    if not inserted:
        raise HTTPException(status_code=500, detail="submission_arm_failed")

    inserted_d = dict(inserted)
    response = _submission_row_to_out(inserted_d)
    _audit_record_transition(
        db=db,
        event_type="submission.armed",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "dataset_id": int(dataset_id),
            "submission_id": int(inserted_d["id"]),
            "submit_mode": submit_mode,
            "status": str(inserted_d["status"]),
        },
    )
    return response


@router.post("/records/{record_id}/submission/{submission_id}/submit", response_model=RecordSubmissionSubmitOut)
def submit_record_submission(
    record_id: int,
    submission_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordSubmissionSubmitOut:
    _require_records_access(current_user)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    submission = _ensure_submission_scope_or_404(db, record_id=record_id, submission_id=submission_id)

    current_status = str(submission.get("status") or "")
    submit_mode = str(submission.get("submit_mode") or "mock")
    if submit_mode == "real":
        if int(record['client_id']) != int(current_user.client_id):
            raise HTTPException(status_code=404, detail='submission_not_found')
        owner = db.execute(text("SELECT id,status,last_result_json,last_error_code FROM order_submissions WHERE record_submission_id=:sid ORDER BY id DESC LIMIT 1"), {'sid':submission_id}).mappings().first()
        if owner is None:
            raise HTTPException(status_code=409,detail="RECORD_TRANSPORT_FRESH_BAP_INTENT_REQUIRED")
        state = _json_from_maybe_text(owner['last_result_json'],{}).get('record_ie515_test_v1',{})
        binding = state.get('binding',{});source=binding.get('source_binding',{})
        if binding.get('record_submission_id') != submission_id or source.get('record_id') != record_id or source.get('dataset_id') != submission['dataset_id']:
            raise HTTPException(status_code=409,detail='RECORD_TRANSPORT_OWNER_CHANGED')
        # A replay only reports the durable common transport outcome. It never
        # falls through to mock or repeats an uncertain real SubmitMessage.
        return RecordSubmissionSubmitOut(submission_id=int(submission_id),record_id=int(record_id),status=str(owner['status']),submit_mode='real',error_code=owner['last_error_code'],error_message=None)

    if current_status == "accepted":
        return RecordSubmissionSubmitOut(
            submission_id=int(submission_id),
            record_id=int(record_id),
            status="accepted",
            submit_mode=submit_mode,
            error_code=str(submission.get("error_code")) if submission.get("error_code") is not None else None,
            error_message=str(submission.get("error_message")) if submission.get("error_message") is not None else None,
        )
    if current_status != "armed":
        raise HTTPException(status_code=409, detail="submission_not_armed")
    from app.services.exporter_gate import require_saved_record_exporter
    require_saved_record_exporter(db, record_id, int(submission["dataset_id"]), int(record["client_id"]))

    now = datetime.utcnow()
    params = {"submission_id": int(submission_id), "updated_at": now}
    if _is_postgres(db):
        updated = db.execute(
            text(
                """
                UPDATE record_submissions
                SET status = 'accepted',
                    error_code = NULL,
                    error_message = NULL,
                    updated_at = :updated_at
                WHERE id = :submission_id
                RETURNING id, record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
                """
            ),
            params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                UPDATE record_submissions
                SET status = 'accepted',
                    error_code = NULL,
                    error_message = NULL,
                    updated_at = :updated_at
                WHERE id = :submission_id
                """
            ),
            params,
        )
        updated = db.execute(
            text(
                """
                SELECT id, record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
                FROM record_submissions
                WHERE id = :submission_id
                """
            ),
            {"submission_id": int(submission_id)},
        ).mappings().first()
    if not updated:
        raise HTTPException(status_code=404, detail="submission_not_found")

    updated_d = dict(updated)
    response = RecordSubmissionSubmitOut(
        submission_id=int(submission_id),
        record_id=int(record_id),
        status=str(updated_d["status"]),
        submit_mode=str(updated_d["submit_mode"]),
        error_code=str(updated_d["error_code"]) if updated_d.get("error_code") is not None else None,
        error_message=str(updated_d["error_message"]) if updated_d.get("error_message") is not None else None,
    )
    _audit_record_transition(
        db=db,
        event_type="submission.mock_accepted",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "submission_id": int(submission_id),
            "submit_mode": "mock",
            "status": "accepted",
        },
    )
    return response


@router.post(
    "/records/{record_id}/submission/{submission_id}/enqueue_agent_http_job",
    response_model=RecordAgentJobEnqueueOut,
    status_code=status.HTTP_201_CREATED,
)
def enqueue_agent_http_job(
    record_id: int,
    submission_id: int,
    payload: RecordAgentHttpJobEnqueueIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordAgentJobEnqueueOut:
    _require_records_access(current_user)
    if not _is_admin_or_manager(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    submission = _ensure_submission_scope_or_404(db, record_id=record_id, submission_id=submission_id)
    dataset = _ensure_dataset_for_record_or_404(
        db, record_id=record_id, dataset_id=int(submission["dataset_id"])
    )
    if str(dataset.get("status") or "") not in {"validated", "frozen"}:
        raise HTTPException(status_code=409, detail="dataset_not_ready_for_agent_job")

    method = str(payload.method or "POST").strip().upper()
    if method not in {"POST", "GET", "PUT", "PATCH"}:
        raise HTTPException(status_code=422, detail="invalid_method")
    target_url = str(payload.target_url or "").strip()
    if not target_url:
        raise HTTPException(status_code=422, detail="target_url_required")

    payload_json_obj = {
        "target_url": target_url,
        "method": method,
        "headers": dict(payload.headers or {}),
        "body": payload.body,
        "timeout_seconds": int(payload.timeout_seconds),
        "verify_server_tls": bool(payload.verify_server_tls),
        "allow_redirects": bool(payload.allow_redirects),
    }
    from app.services.exporter_gate import require_agent_exporter
    require_agent_exporter(db, record, dataset.get("dataset_json"), payload_json_obj)
    payload_json_text = json.dumps(payload_json_obj, ensure_ascii=False, separators=(",", ":"))
    now = datetime.utcnow()
    payload_value_expr = "CAST(:payload_json AS JSONB)" if db.bind and db.bind.dialect.name == "postgresql" else ":payload_json"
    params = {
        "record_id": int(record_id),
        "submission_id": int(submission_id),
        "dataset_id": int(submission["dataset_id"]),
        "client_id": int(record["client_id"]),
        "payload_json": payload_json_text,
        "payload_hash": hashlib.sha256(payload_json_text.encode("utf-8")).hexdigest(),
        "created_at": now,
        "updated_at": now,
    }
    if _is_postgres(db):
        inserted = db.execute(
            text(
                f"""
                INSERT INTO agent_jobs (
                    record_id, submission_id, dataset_id, client_id, status, payload_json, payload_hash, created_at, updated_at
                )
                VALUES (
                    :record_id, :submission_id, :dataset_id, :client_id, 'queued', {payload_value_expr}, :payload_hash, :created_at, :updated_at
                )
                RETURNING id, status
                """
            ),
            params,
        ).mappings().first()
    else:
        db.execute(
            text(
                f"""
                INSERT INTO agent_jobs (
                    record_id, submission_id, dataset_id, client_id, status, payload_json, payload_hash, created_at, updated_at
                )
                VALUES (
                    :record_id, :submission_id, :dataset_id, :client_id, 'queued', {payload_value_expr}, :payload_hash, :created_at, :updated_at
                )
                """
            ),
            params,
        )
        inserted = db.execute(
            text("SELECT id, status FROM agent_jobs WHERE id = :job_id"),
            {"job_id": _sqlite_last_insert_rowid(db)},
        ).mappings().first()
    if not inserted:
        raise HTTPException(status_code=500, detail="agent_job_enqueue_failed")

    inserted_d = dict(inserted)
    response = RecordAgentJobEnqueueOut(
        job_id=int(inserted_d["id"]),
        status=str(inserted_d["status"]),
        record_id=int(record_id),
        submission_id=int(submission_id),
    )
    _audit_record_transition(
        db=db,
        event_type="submission.agent_job_enqueued",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "submission_id": int(submission_id),
            "agent_job_id": int(inserted_d["id"]),
            "target_url": target_url,
            "method": method,
        },
    )
    return response


@router.get("/records/{record_id}/submissions", response_model=list[RecordSubmissionOut])
def list_record_submissions(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[RecordSubmissionOut]:
    _require_records_access(current_user)
    _ = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    from app.domain.bap.manual_summary import record_status_sql
    submission_status_expr = record_status_sql(db)
    rows = db.execute(
        text(
            f"""
            SELECT rs.id, rs.record_id, rs.dataset_id, rs.submit_mode, {submission_status_expr} AS status,
                   rs.error_code, rs.error_message, rs.created_at, rs.updated_at, rs.created_by_user_id
            FROM record_submissions rs
            WHERE rs.record_id = :record_id
            ORDER BY rs.created_at DESC, rs.id DESC
            """
        ),
        {"record_id": int(record_id)},
    ).mappings().all()
    return [_submission_row_to_out(dict(row)) for row in rows]


@router.post(
    "/records/{record_id}/dataset/{dataset_id}/reserve_guarantee",
    response_model=RecordGuaranteeReservationOut,
)
def reserve_record_dataset_guarantee(
    record_id: int,
    dataset_id: int,
    payload: RecordGuaranteeReserveIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordGuaranteeReservationOut:
    _require_records_access(current_user)
    _ensure_guarantee_reservation_schema(db)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    dataset_row = _ensure_dataset_for_record_or_404(db, record_id=record_id, dataset_id=dataset_id)
    dataset_status = str(dataset_row.get("status") or "draft")
    if dataset_status not in {"validated", "frozen"}:
        raise HTTPException(status_code=409, detail="dataset_not_validated")

    raw_dataset = _json_from_maybe_text(dataset_row.get("dataset_json"), {})
    dataset_json = raw_dataset if isinstance(raw_dataset, dict) else {}
    reserve_amount = _to_decimal_2(payload.amount) if payload.amount is not None else _estimate_reserve_amount(dataset_json)
    if reserve_amount <= Decimal("0.00"):
        raise HTTPException(status_code=409, detail="reserve_amount_invalid")

    today = date.today().isoformat()
    guarantee = db.execute(
        text(
            """
            SELECT id, guarantee_no, currency, amount_reserved,
                   (amount_total - amount_reserved) AS amount_available
            FROM guarantees
            WHERE client_id = :client_id
              AND status = 'active'
              AND (valid_from IS NULL OR valid_from <= :today)
              AND (valid_to IS NULL OR valid_to >= :today)
              AND (amount_total - amount_reserved) >= :reserve_amount
            ORDER BY amount_available DESC, id ASC
            LIMIT 1
            """
        ),
        {"client_id": int(record["client_id"]), "today": today, "reserve_amount": float(reserve_amount)},
    ).mappings().first()
    if not guarantee:
        raise HTTPException(status_code=409, detail="active_guarantee_not_found")
    guarantee_d = dict(guarantee)

    update_params = {
        "reserve_amount": str(reserve_amount),
        "updated_at": datetime.utcnow(),
        "guarantee_id": int(guarantee_d["id"]),
    }
    if _is_postgres(db):
        updated = db.execute(
            text(
                """
                UPDATE guarantees
                SET amount_reserved = amount_reserved + :reserve_amount,
                    updated_at = :updated_at
                WHERE id = :guarantee_id
                RETURNING amount_reserved
                """
            ),
            update_params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                UPDATE guarantees
                SET amount_reserved = amount_reserved + :reserve_amount,
                    updated_at = :updated_at
                WHERE id = :guarantee_id
                """
            ),
            update_params,
        )
        updated = db.execute(
            text("SELECT amount_reserved FROM guarantees WHERE id = :guarantee_id"),
            {"guarantee_id": int(guarantee_d["id"])},
        ).mappings().first()
    if not updated:
        raise HTTPException(status_code=409, detail="guarantee_reserve_failed")

    created_at = datetime.utcnow()
    insert_params = {
        "client_id": int(record["client_id"]),
        "guarantee_id": int(guarantee_d["id"]),
        "record_id": int(record_id),
        "amount": str(reserve_amount),
        "reference_no": str(record.get("reference_no") or ""),
        "created_at": created_at,
    }
    if _is_postgres(db):
        inserted = db.execute(
            text(
                """
                INSERT INTO guarantee_reservations (
                    client_id, guarantee_id, record_id, action, amount, reference_no, created_at
                )
                VALUES (
                    :client_id, :guarantee_id, :record_id, 'reserve', :amount, :reference_no, :created_at
                )
                RETURNING id
                """
            ),
            insert_params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                INSERT INTO guarantee_reservations (
                    client_id, guarantee_id, record_id, action, amount, reference_no, created_at
                )
                VALUES (
                    :client_id, :guarantee_id, :record_id, 'reserve', :amount, :reference_no, :created_at
                )
                """
            ),
            insert_params,
        )
        inserted = db.execute(
            text("SELECT id FROM guarantee_reservations WHERE id = :reservation_id"),
            {"reservation_id": _sqlite_last_insert_rowid(db)},
        ).mappings().first()
    db.commit()
    if not inserted:
        raise HTTPException(status_code=409, detail="guarantee_reservation_create_failed")

    result = _reservation_row_to_out(
        {
            "reservation_id": int(inserted["id"]),
            "record_id": int(record_id),
            "guarantee_id": int(guarantee_d["id"]),
            "guarantee_no": str(guarantee_d["guarantee_no"]),
            "action": "reserve",
            "amount": reserve_amount,
            "amount_reserved_after": _to_decimal_2(updated["amount_reserved"]),
            "currency": str(guarantee_d.get("currency") or "EUR"),
            "created_at": created_at,
        },
        dataset_id=int(dataset_id),
    )
    log_event(
        db=db,
        event_type="guarantee.reserved",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "dataset_id": int(dataset_id),
            "guarantee_id": int(result.guarantee_id),
            "guarantee_no": result.guarantee_no,
            "amount": result.amount,
            "currency": result.currency,
        },
    )
    return result


@router.post("/records/{record_id}/release_guarantee", response_model=RecordGuaranteeReleaseOut)
def release_record_guarantee(
    record_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordGuaranteeReleaseOut:
    _require_records_access(current_user)
    _ensure_guarantee_reservation_schema(db)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    rows = db.execute(
        text(
            """
            SELECT
                gr.guarantee_id,
                g.guarantee_no,
                g.currency,
                COALESCE(SUM(CASE WHEN gr.action='reserve' THEN gr.amount ELSE -gr.amount END), 0) AS outstanding_amount
            FROM guarantee_reservations gr
            JOIN guarantees g ON g.id = gr.guarantee_id
            WHERE gr.record_id = :record_id
              AND gr.client_id = :client_id
            GROUP BY gr.guarantee_id, g.guarantee_no, g.currency
            HAVING COALESCE(SUM(CASE WHEN gr.action='reserve' THEN gr.amount ELSE -gr.amount END), 0) > 0
            ORDER BY gr.guarantee_id ASC
            """
        ),
        {"record_id": int(record_id), "client_id": int(record["client_id"])},
    ).mappings().all()
    if not rows:
        raise HTTPException(status_code=409, detail="no_reserved_guarantee_for_record")

    now = datetime.utcnow()
    released_items: list[RecordGuaranteeReservationOut] = []
    for row in rows:
        item = dict(row)
        outstanding = _to_decimal_2(item.get("outstanding_amount"))
        if outstanding <= Decimal("0.00"):
            continue
        update_params = {"amount": str(outstanding), "updated_at": now, "guarantee_id": int(item["guarantee_id"])}
        if _is_postgres(db):
            updated = db.execute(
                text(
                    """
                    UPDATE guarantees
                    SET amount_reserved = CASE
                        WHEN amount_reserved >= :amount THEN amount_reserved - :amount
                        ELSE 0
                    END,
                    updated_at = :updated_at
                    WHERE id = :guarantee_id
                    RETURNING amount_reserved
                    """
                ),
                update_params,
            ).mappings().first()
        else:
            db.execute(
                text(
                    """
                    UPDATE guarantees
                    SET amount_reserved = CASE
                        WHEN amount_reserved >= :amount THEN amount_reserved - :amount
                        ELSE 0
                    END,
                    updated_at = :updated_at
                    WHERE id = :guarantee_id
                    """
                ),
                update_params,
            )
            updated = db.execute(
                text("SELECT amount_reserved FROM guarantees WHERE id = :guarantee_id"),
                {"guarantee_id": int(item["guarantee_id"])},
            ).mappings().first()
        if not updated:
            continue
        insert_params = {
            "client_id": int(record["client_id"]),
            "guarantee_id": int(item["guarantee_id"]),
            "record_id": int(record_id),
            "amount": str(outstanding),
            "reference_no": str(record.get("reference_no") or ""),
            "created_at": now,
        }
        if _is_postgres(db):
            inserted = db.execute(
                text(
                    """
                    INSERT INTO guarantee_reservations (
                        client_id, guarantee_id, record_id, action, amount, reference_no, created_at
                    )
                    VALUES (
                        :client_id, :guarantee_id, :record_id, 'release', :amount, :reference_no, :created_at
                    )
                    RETURNING id
                    """
                ),
                insert_params,
            ).mappings().first()
        else:
            db.execute(
                text(
                    """
                    INSERT INTO guarantee_reservations (
                        client_id, guarantee_id, record_id, action, amount, reference_no, created_at
                    )
                    VALUES (
                        :client_id, :guarantee_id, :record_id, 'release', :amount, :reference_no, :created_at
                    )
                    """
                ),
                insert_params,
            )
            inserted = db.execute(
                text("SELECT id FROM guarantee_reservations WHERE id = :reservation_id"),
                {"reservation_id": _sqlite_last_insert_rowid(db)},
            ).mappings().first()
        if not inserted:
            continue
        released_items.append(
            _reservation_row_to_out(
                {
                    "reservation_id": int(inserted["id"]),
                    "record_id": int(record_id),
                    "guarantee_id": int(item["guarantee_id"]),
                    "guarantee_no": str(item["guarantee_no"]),
                    "action": "release",
                    "amount": outstanding,
                    "amount_reserved_after": _to_decimal_2(updated["amount_reserved"]),
                    "currency": str(item.get("currency") or "EUR"),
                    "created_at": now,
                }
            )
        )

    if not released_items:
        raise HTTPException(status_code=409, detail="no_reserved_guarantee_for_record")
    db.commit()

    released_total = sum((Decimal(str(item.amount)) for item in released_items), Decimal("0.00"))
    log_event(
        db=db,
        event_type="guarantee.released",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "released_total": float(released_total),
            "released_count": len(released_items),
            "guarantee_ids": [int(item.guarantee_id) for item in released_items],
        },
    )
    return RecordGuaranteeReleaseOut(
        record_id=int(record_id),
        released_total=float(released_total),
        released_items=released_items,
    )


@router.get(
    "/records/{record_id}/guarantee_reservations",
    response_model=list[GuaranteeReservationHistoryItemOut],
)
def list_record_guarantee_reservations(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[GuaranteeReservationHistoryItemOut]:
    _require_records_access(current_user)
    _ensure_guarantee_reservation_schema(db)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    rows = db.execute(
        text(
            """
            SELECT
                gr.id,
                gr.client_id,
                gr.guarantee_id,
                g.guarantee_no,
                g.currency,
                gr.record_id,
                gr.action,
                gr.amount,
                gr.reference_no,
                gr.created_at
            FROM guarantee_reservations gr
            JOIN guarantees g ON g.id = gr.guarantee_id
            WHERE gr.record_id = :record_id
              AND gr.client_id = :client_id
            ORDER BY gr.created_at DESC, gr.id DESC
            """
        ),
        {"record_id": int(record_id), "client_id": int(record["client_id"])},
    ).mappings().all()
    return [_reservation_history_row_to_out(dict(row)) for row in rows]


@router.get("/guarantees", response_model=list[GuaranteeOut])
def list_guarantees(
    client_id: int | None = Query(default=None, ge=1),
    active_only: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[GuaranteeOut]:
    _require_records_access(current_user)
    client_id_filter = _optional_positive_int(client_id)
    filters: list[str] = []
    params: dict[str, object] = {}

    scoped_client_id = _authorized_client_filter(
        db,
        current_user=current_user,
        requested_client_id=client_id_filter,
        not_found_detail="guarantee_not_found",
    )
    if scoped_client_id is not None:
        filters.append("client_id = :client_id")
        params["client_id"] = scoped_client_id

    if active_only:
        filters.append("status = 'active'")

    where_clause = f"WHERE {' AND '.join(filters)}" if filters else ""
    rows = db.execute(
        text(
            f"""
            SELECT id, client_id, guarantee_no, currency, amount_total, amount_reserved, status, valid_from, valid_to, updated_at
            FROM guarantees
            {where_clause}
            ORDER BY client_id ASC, guarantee_no ASC
            """
        ),
        params,
    ).mappings().all()
    return [_guarantee_row_to_out(dict(row)) for row in rows]


@router.post("/records/{record_id}/stock_events", response_model=StockLedgerItemOut, status_code=status.HTTP_201_CREATED)
def create_stock_event(
    record_id: int,
    payload: StockEventCreateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StockLedgerItemOut:
    _require_records_access(current_user)
    _ensure_stock_schema(db)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)

    event_type = str(payload.event_type or "").strip().lower()
    if event_type not in _STOCK_EVENT_TYPES:
        raise HTTPException(status_code=422, detail="invalid_event_type")
    location_type = str(payload.location_type or "").strip().lower()
    if location_type not in _STOCK_LOCATION_TYPES:
        raise HTTPException(status_code=422, detail="invalid_location_type")

    qty = _to_decimal_2(payload.qty_delta)
    if qty == Decimal("0.00"):
        raise HTTPException(status_code=422, detail="invalid_qty_delta")
    if event_type == "in":
        qty = abs(qty)
    elif event_type == "out":
        qty = -abs(qty)

    goods_unit_row = None
    if payload.goods_unit_id is not None:
        goods_unit_row = db.execute(
            text(
                """
                SELECT id, record_id, client_id, line_no, commodity_code
                FROM goods_units
                WHERE id = :goods_unit_id AND record_id = :record_id
                """
            ),
            {"goods_unit_id": int(payload.goods_unit_id), "record_id": int(record_id)},
        ).mappings().first()
        if not goods_unit_row:
            raise HTTPException(status_code=404, detail="goods_unit_not_found")
    else:
        if payload.line_no is None:
            raise HTTPException(status_code=422, detail="goods_unit_or_line_no_required")
        goods_unit_row = db.execute(
            text(
                """
                SELECT id, record_id, client_id, line_no, commodity_code
                FROM goods_units
                WHERE record_id = :record_id AND line_no = :line_no
                """
            ),
            {"record_id": int(record_id), "line_no": int(payload.line_no)},
        ).mappings().first()
        if not goods_unit_row:
            latest_dataset = db.execute(
                text(
                    """
                    SELECT dataset_json
                    FROM record_datasets
                    WHERE record_id = :record_id
                      AND status IN ('validated', 'frozen')
                    ORDER BY version_no DESC
                    LIMIT 1
                    """
                ),
                {"record_id": int(record_id)},
            ).mappings().first()
            if not latest_dataset:
                raise HTTPException(status_code=409, detail="dataset_not_ready_for_stock")
            dataset_raw = _json_from_maybe_text(latest_dataset.get("dataset_json"), {})
            dataset_json = dataset_raw if isinstance(dataset_raw, dict) else {}
            goods_items = dataset_json.get("goods_items")
            if not isinstance(goods_items, list):
                raise HTTPException(status_code=409, detail="dataset_goods_missing")
            target_item = None
            for item in goods_items:
                if isinstance(item, dict) and int(item.get("line_no") or 0) == int(payload.line_no):
                    target_item = item
                    break
            if not target_item:
                raise HTTPException(status_code=404, detail="dataset_line_not_found")
            goods_params = {
                "record_id": int(record_id),
                "client_id": int(record["client_id"]),
                "line_no": int(payload.line_no),
                "commodity_code": str(target_item.get("commodity_code") or "") or None,
                "description": str(target_item.get("description") or "") or None,
                "qty": str(_to_decimal_2(target_item.get("qty"))),
                "net_mass": str(_to_decimal_2(target_item.get("net_mass"))),
                "gross_mass": str(_to_decimal_2(target_item.get("gross_mass"))),
                "created_at": datetime.utcnow(),
            }
            if _is_postgres(db):
                inserted_goods = db.execute(
                    text(
                        """
                        INSERT INTO goods_units (
                            record_id, client_id, line_no, commodity_code, description, qty, net_mass, gross_mass, created_at
                        )
                        VALUES (
                            :record_id, :client_id, :line_no, :commodity_code, :description, :qty, :net_mass, :gross_mass, :created_at
                        )
                        RETURNING id, record_id, client_id, line_no, commodity_code
                        """
                    ),
                    goods_params,
                ).mappings().first()
            else:
                db.execute(
                    text(
                        """
                        INSERT INTO goods_units (
                            record_id, client_id, line_no, commodity_code, description, qty, net_mass, gross_mass, created_at
                        )
                        VALUES (
                            :record_id, :client_id, :line_no, :commodity_code, :description, :qty, :net_mass, :gross_mass, :created_at
                        )
                        """
                    ),
                    goods_params,
                )
                inserted_goods = db.execute(
                    text("SELECT id, record_id, client_id, line_no, commodity_code FROM goods_units WHERE id = :goods_unit_id"),
                    {"goods_unit_id": _sqlite_last_insert_rowid(db)},
                ).mappings().first()
            if not inserted_goods:
                raise HTTPException(status_code=409, detail="goods_unit_create_failed")
            goods_unit_row = inserted_goods

    goods_unit_d = dict(goods_unit_row)
    if int(goods_unit_d["client_id"]) != int(record["client_id"]):
        raise HTTPException(status_code=404, detail="goods_unit_not_found")

    event_at = datetime.utcnow()
    location_ref = _normalize_location_ref(payload.location_ref)
    balance_before = db.execute(
        text(
            """
            SELECT COALESCE(SUM(qty_delta), 0)
            FROM stock_ledger
            WHERE client_id = :client_id
              AND goods_unit_id = :goods_unit_id
              AND location_type = :location_type
              AND COALESCE(location_ref, '') = :location_ref
              AND event_at <= :event_at
            """
        ),
        {
            "client_id": int(record["client_id"]),
            "goods_unit_id": int(goods_unit_d["id"]),
            "location_type": location_type,
            "location_ref": location_ref,
            "event_at": event_at,
        },
    ).scalar_one()
    balance_before_dec = _to_decimal_2(balance_before)
    balance_after = (balance_before_dec + qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    created_at = datetime.utcnow()
    ledger_params = {
        "client_id": int(record["client_id"]),
        "record_id": int(record_id),
        "goods_unit_id": int(goods_unit_d["id"]),
        "event_type": event_type,
        "qty_delta": str(qty),
        "balance_after": str(balance_after),
        "reference_no": str(record.get("reference_no") or "") or None,
        "event_at": event_at,
        "created_at": created_at,
        "location_type": location_type,
        "location_ref": location_ref or None,
        "uom": str(payload.uom or "").strip() or None,
        "note": str(payload.note or "").strip() or None,
    }
    if _is_postgres(db):
        inserted = db.execute(
            text(
                """
                INSERT INTO stock_ledger (
                    client_id, record_id, goods_unit_id, event_type, qty_delta, balance_after, reference_no, event_at, created_at,
                    location_type, location_ref, uom, note
                )
                VALUES (
                    :client_id, :record_id, :goods_unit_id, :event_type, :qty_delta, :balance_after, :reference_no, :event_at, :created_at,
                    :location_type, :location_ref, :uom, :note
                )
                RETURNING id, client_id, record_id, goods_unit_id, event_type, qty_delta, balance_after, reference_no, event_at, created_at,
                          location_type, location_ref, uom, note
                """
            ),
            ledger_params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                INSERT INTO stock_ledger (
                    client_id, record_id, goods_unit_id, event_type, qty_delta, balance_after, reference_no, event_at, created_at,
                    location_type, location_ref, uom, note
                )
                VALUES (
                    :client_id, :record_id, :goods_unit_id, :event_type, :qty_delta, :balance_after, :reference_no, :event_at, :created_at,
                    :location_type, :location_ref, :uom, :note
                )
                """
            ),
            ledger_params,
        )
        inserted = db.execute(
            text(
                """
                SELECT id, client_id, record_id, goods_unit_id, event_type, qty_delta, balance_after, reference_no, event_at, created_at,
                       location_type, location_ref, uom, note
                FROM stock_ledger
                WHERE id = :stock_ledger_id
                """
            ),
            {"stock_ledger_id": _sqlite_last_insert_rowid(db)},
        ).mappings().first()
    if not inserted:
        raise HTTPException(status_code=409, detail="stock_event_create_failed")

    inserted_d = dict(inserted)
    inserted_d["line_no"] = goods_unit_d.get("line_no")
    inserted_d["commodity_code"] = goods_unit_d.get("commodity_code")
    out = _stock_ledger_row_to_out(inserted_d)
    _audit_record_transition(
        db=db,
        event_type="stock.event_created",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "stock_ledger_id": int(out.id),
            "goods_unit_id": int(out.goods_unit_id or 0),
            "event_type": out.event_type,
            "location_type": out.location_type,
            "qty_delta": out.qty_delta,
            "balance_after": out.balance_after,
        },
    )
    return out


@router.get("/stock/balances", response_model=list[StockBalanceOut])
def list_stock_balances(
    client_id: int | None = Query(default=None, ge=1),
    record_id: int | None = Query(default=None, ge=1),
    location_type: str | None = Query(default=None),
    location_ref: str | None = Query(default=None),
    commodity_code: str | None = Query(default=None),
    date_at: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[StockBalanceOut]:
    _require_records_access(current_user)
    _ensure_stock_schema(db)
    limit = _int_or_default(limit, 100)
    offset = _int_or_default(offset, 0)
    client_filter = _optional_positive_int(client_id)
    record_filter = _optional_positive_int(record_id)
    location_filter = _optional_str(location_type)
    location_ref_filter = _optional_str(location_ref)
    commodity_filter = _optional_str(commodity_code)
    snapshot_date = _parse_date_or_422(_optional_str(date_at), "date_at")

    where: list[str] = []
    params: dict[str, object] = {"limit": int(limit), "offset": int(offset)}
    scoped_client_id = _authorized_client_filter(
        db,
        current_user=current_user,
        requested_client_id=client_filter,
        not_found_detail="stock_not_found",
    )
    if scoped_client_id is not None:
        where.append("sl.client_id = :client_id")
        params["client_id"] = scoped_client_id
    if location_filter:
        where.append("sl.location_type = :location_type")
        params["location_type"] = str(location_filter).lower()
    if location_ref_filter is not None:
        where.append("COALESCE(sl.location_ref, '') = :location_ref")
        params["location_ref"] = str(location_ref_filter)
    if record_filter is not None:
        where.append("sl.record_id = :record_id")
        params["record_id"] = int(record_filter)
    if commodity_filter:
        where.append("gu.commodity_code = :commodity_code")
        params["commodity_code"] = commodity_filter
    if snapshot_date:
        params["event_at_to"] = datetime.combine(snapshot_date, time.max)
        where.append("sl.event_at <= :event_at_to")

    where_clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = db.execute(
        text(
            f"""
            SELECT
                sl.client_id,
                sl.location_type,
                sl.location_ref,
                gu.commodity_code,
                COALESCE(SUM(sl.qty_delta), 0) AS qty_balance
            FROM stock_ledger sl
            JOIN goods_units gu ON gu.id = sl.goods_unit_id
            {where_clause}
            GROUP BY sl.client_id, sl.location_type, sl.location_ref, gu.commodity_code
            ORDER BY sl.client_id, sl.location_type, sl.location_ref, gu.commodity_code
            LIMIT :limit OFFSET :offset
            """
        ),
        params,
    ).mappings().all()
    return [
        StockBalanceOut(
            client_id=int(row["client_id"]),
            location_type=str(row["location_type"]),
            location_ref=str(row["location_ref"]) if row.get("location_ref") is not None else None,
            commodity_code=str(row["commodity_code"]) if row.get("commodity_code") is not None else None,
            qty_balance=float(row["qty_balance"]),
        )
        for row in rows
    ]


@router.get("/stock/balances.csv")
def export_stock_balances_csv(
    client_id: int | None = Query(default=None, ge=1),
    record_id: int | None = Query(default=None, ge=1),
    location_type: str | None = Query(default=None),
    location_ref: str | None = Query(default=None),
    commodity_code: str | None = Query(default=None),
    date_at: str | None = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    rows = list_stock_balances(
        client_id=client_id,
        record_id=record_id,
        location_type=location_type,
        location_ref=location_ref,
        commodity_code=commodity_code,
        date_at=date_at,
        limit=limit,
        offset=offset,
        db=db,
        current_user=current_user,
    )
    out = StringIO()
    writer = csv.writer(out)
    writer.writerow(["client_id", "location_type", "location_ref", "commodity_code", "balance_qty"])
    for row in rows:
        writer.writerow(
            [
                row.client_id,
                row.location_type,
                row.location_ref or "",
                row.commodity_code or "",
                row.qty_balance,
            ]
        )
    csv_text = out.getvalue()
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=stock_balances.csv"},
    )


@router.get("/stock/ledger", response_model=list[StockLedgerItemOut])
def list_stock_ledger(
    client_id: int | None = Query(default=None, ge=1),
    record_id: int | None = Query(default=None, ge=1),
    goods_unit_id: int | None = Query(default=None, ge=1),
    location_type: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[StockLedgerItemOut]:
    _require_records_access(current_user)
    _ensure_stock_schema(db)
    limit = _int_or_default(limit, 100)
    offset = _int_or_default(offset, 0)
    client_filter = _optional_positive_int(client_id)
    record_filter = _optional_positive_int(record_id)
    goods_filter = _optional_positive_int(goods_unit_id)
    location_filter = _optional_str(location_type)
    parsed_from = _parse_date_or_422(_optional_str(date_from), "date_from")
    parsed_to = _parse_date_or_422(_optional_str(date_to), "date_to")
    if parsed_from and parsed_to and parsed_to < parsed_from:
        raise HTTPException(status_code=422, detail="invalid_date_range")

    where: list[str] = []
    params: dict[str, object] = {"limit": int(limit), "offset": int(offset)}
    scoped_client_id = _authorized_client_filter(
        db,
        current_user=current_user,
        requested_client_id=client_filter,
        not_found_detail="stock_not_found",
    )
    if scoped_client_id is not None:
        where.append("sl.client_id = :client_id")
        params["client_id"] = scoped_client_id
    if record_filter is not None:
        where.append("sl.record_id = :record_id")
        params["record_id"] = int(record_filter)
    if goods_filter is not None:
        where.append("sl.goods_unit_id = :goods_unit_id")
        params["goods_unit_id"] = int(goods_filter)
    if location_filter:
        where.append("sl.location_type = :location_type")
        params["location_type"] = str(location_filter).lower()
    if parsed_from:
        where.append("sl.event_at >= :date_from")
        params["date_from"] = datetime.combine(parsed_from, time.min)
    if parsed_to:
        where.append("sl.event_at <= :date_to")
        params["date_to"] = datetime.combine(parsed_to, time.max)

    where_clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = db.execute(
        text(
            f"""
            SELECT
                sl.id,
                sl.client_id,
                sl.record_id,
                sl.goods_unit_id,
                gu.line_no,
                gu.commodity_code,
                sl.event_type,
                sl.location_type,
                sl.location_ref,
                sl.qty_delta,
                sl.balance_after,
                sl.uom,
                sl.note,
                sl.reference_no,
                sl.event_at,
                sl.created_at
            FROM stock_ledger sl
            LEFT JOIN goods_units gu ON gu.id = sl.goods_unit_id
            {where_clause}
            ORDER BY sl.event_at DESC, sl.id DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        params,
    ).mappings().all()
    return [_stock_ledger_row_to_out(dict(row)) for row in rows]


@router.get("/stock/temporary_storage/overdue", response_model=list[StockTemporaryStorageOverdueOut])
def list_temporary_storage_overdue(
    client_id: int | None = Query(default=None, ge=1),
    days: int = Query(default=90, ge=1, le=3650),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[StockTemporaryStorageOverdueOut]:
    _require_records_access(current_user)
    _ensure_stock_schema(db)
    limit = _int_or_default(limit, 100)
    offset = _int_or_default(offset, 0)
    days = _int_or_default(days, 90)
    client_filter = _optional_positive_int(client_id)

    where: list[str] = ["sl.location_type = 'temporary_storage'"]
    params: dict[str, object] = {}
    scoped_client_id = _authorized_client_filter(
        db,
        current_user=current_user,
        requested_client_id=client_filter,
        not_found_detail="overdue_not_found",
    )
    if scoped_client_id is not None:
        where.append("sl.client_id = :client_id")
        params["client_id"] = scoped_client_id

    where_clause = f"WHERE {' AND '.join(where)}"
    rows = db.execute(
        text(
            f"""
            SELECT
                gu.id AS goods_unit_id,
                gu.record_id,
                gu.commodity_code,
                gu.description,
                sl.location_ref,
                MIN(CASE WHEN sl.qty_delta > 0 THEN sl.event_at ELSE NULL END) AS first_seen_at,
                MAX(sl.event_at) AS last_event_at,
                COALESCE(SUM(sl.qty_delta), 0) AS balance_qty
            FROM stock_ledger sl
            JOIN goods_units gu ON gu.id = sl.goods_unit_id
            {where_clause}
            GROUP BY gu.id, gu.record_id, gu.commodity_code, gu.description, sl.location_ref
            HAVING COALESCE(SUM(sl.qty_delta), 0) > 0
               AND MIN(CASE WHEN sl.qty_delta > 0 THEN sl.event_at ELSE NULL END) IS NOT NULL
            ORDER BY first_seen_at ASC
            """
        ),
        params,
    ).mappings().all()

    now = datetime.utcnow()
    overdue: list[StockTemporaryStorageOverdueOut] = []
    for row in rows:
        first_seen = _as_datetime(row.get("first_seen_at"))
        if not first_seen:
            continue
        age_days = (now - first_seen).days
        if age_days <= days:
            continue
        last_event = _as_datetime(row.get("last_event_at"))
        overdue.append(
            StockTemporaryStorageOverdueOut(
                goods_unit_id=int(row["goods_unit_id"]),
                record_id=int(row["record_id"]),
                commodity_code=str(row["commodity_code"]) if row.get("commodity_code") is not None else None,
                description=str(row["description"]) if row.get("description") is not None else None,
                location_ref=str(row["location_ref"]) if row.get("location_ref") is not None else None,
                first_seen_at=first_seen,
                last_event_at=last_event,
                age_days=age_days,
                balance_qty=float(row["balance_qty"]),
            )
        )

    return overdue[offset : offset + limit]


@router.get("/records/{record_id}", response_model=RecordDetailOut)
def get_record_detail(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDetailOut:
    _require_records_access(current_user)
    base = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)

    # PostgreSQL returns JSONB objects; SQLite returns the saved JSON as TEXT.
    # Keep malformed values intact so response validation cannot hide bad data.
    for key in ("declarant_snapshot_json", "consignor_snapshot_json",
                "consignee_snapshot_json", "carrier_snapshot_json"):
        raw_snapshot = base.get(key)
        base[key] = _json_from_maybe_text(raw_snapshot, raw_snapshot)

    doc_rows = db.execute(
        text(
            """
            SELECT rd.document_id, rd.link_type, rd.linked_at,
                   d.filename_original, d.mime, d.size_bytes, d.sha256, d.storage_key, d.source, d.uploaded_at
            FROM record_documents rd
            JOIN documents d ON d.id = rd.document_id
            WHERE rd.record_id = :record_id
            ORDER BY rd.linked_at DESC
            """
        ),
        {"record_id": record_id},
    ).mappings().all()

    msg_rows = db.execute(
        text(
            """
            SELECT id, direction, message_type, received_at, storage_key, summary_json, raw_hash, created_at
            FROM customs_messages
            WHERE record_id = :record_id
            ORDER BY COALESCE(received_at, created_at) DESC
            LIMIT 20
            """
        ),
        {"record_id": record_id},
    ).mappings().all()

    # Normalize jsonb for SQLite-backed tests where summary_json may be TEXT.
    normalized_messages = []
    for row in msg_rows:
        item = dict(row)
        raw_summary = item.get("summary_json")
        if isinstance(raw_summary, str):
            try:
                item["summary_json"] = json.loads(raw_summary)
            except Exception:
                item["summary_json"] = None
        normalized_messages.append(item)

    base["documents"] = [dict(r) for r in doc_rows]
    base["customs_messages"] = normalized_messages
    return RecordDetailOut(**base)


@router.post("/admin/records/{record_id}/archive", response_model=RecordListItemOut)
def archive_record(
    record_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordListItemOut:
    if not _is_admin_or_manager(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")

    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)
    if bool(record.get("is_archived")):
        return RecordListItemOut(**record)

    archived_at = datetime.utcnow()
    params = {"record_id": int(record_id), "archived_at": archived_at, "updated_at": archived_at}
    if _is_postgres(db):
        updated = db.execute(
            text(
                """
                UPDATE records
                SET is_archived = TRUE,
                    archived_at = :archived_at,
                    updated_at = :updated_at
                WHERE id = :record_id
                RETURNING id, client_id, record_type, status, is_archived, archived_at, mrn, lrn, reference_no,
                          customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
                """
            ),
            params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                UPDATE records
                SET is_archived = TRUE,
                    archived_at = :archived_at,
                    updated_at = :updated_at
                WHERE id = :record_id
                """
            ),
            params,
        )
        updated = db.execute(
            text(
                """
                SELECT id, client_id, record_type, status, is_archived, archived_at, mrn, lrn, reference_no,
                       customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
                FROM records
                WHERE id = :record_id
                """
            ),
            {"record_id": int(record_id)},
        ).mappings().first()
    db.commit()
    if not updated:
        raise HTTPException(status_code=404, detail="record_not_found")

    updated_d = dict(updated)
    log_event(
        db=db,
        event_type="record.archived",
        client_id=int(updated_d["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(updated_d["id"]),
            "record_type": str(updated_d["record_type"]),
            "status": str(updated_d["status"]),
            "archived_at": archived_at.isoformat(),
        },
    )
    return RecordListItemOut(**updated_d)


@router.post("/records", response_model=RecordListItemOut, status_code=status.HTTP_201_CREATED)
def create_record(
    payload: RecordCreateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordListItemOut:
    _require_records_access(current_user)

    target_client_id = int(current_user.client_id)
    if payload.client_id is not None:
        target_client_id = int(payload.client_id)

    if not db.execute(text("SELECT id FROM clients WHERE id = :id"), {"id": target_client_id}).first():
        raise HTTPException(status_code=422, detail="client_not_found")
    from app.core.client_resource_access import can_access_client
    if not can_access_client(current_user, target_client_id, db=db):
        raise HTTPException(status_code=403, detail="Forbidden")
    # Existing explicit LRN remains supported for legacy archive callers.
    # New records use the same transaction-bound sequence as order submissions.
    lrn_info = None
    allocated_lrn = (payload.lrn or "").strip() or None
    if allocated_lrn is None:
        lrn_info = allocate_next_lrn(db)
        allocated_lrn = str(lrn_info["lrn"])
        while db.execute(text("SELECT id FROM records WHERE lrn = :lrn LIMIT 1"), {"lrn": allocated_lrn}).first():
            lrn_info = allocate_next_lrn(db)
            allocated_lrn = str(lrn_info["lrn"])

    params = {
        "client_id": target_client_id,
        "record_type": payload.record_type,
        "status": payload.status,
        "mrn": payload.mrn,
        "lrn": allocated_lrn,
        "reference_no": payload.reference_no,
        "declarant_snapshot_json": json.dumps(payload.declarant_snapshot_json) if payload.declarant_snapshot_json is not None else None,
        "consignor_snapshot_json": json.dumps(payload.consignor_snapshot_json) if payload.consignor_snapshot_json is not None else None,
        "consignee_snapshot_json": json.dumps(payload.consignee_snapshot_json) if payload.consignee_snapshot_json is not None else None,
        "carrier_snapshot_json": json.dumps(payload.carrier_snapshot_json) if payload.carrier_snapshot_json is not None else None,
        "customs_office_code": payload.customs_office_code,
        "procedure_code": payload.procedure_code,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
    }
    if _is_postgres(db):
        inserted = db.execute(
            text(
                """
                INSERT INTO records (
                    client_id, record_type, status, mrn, lrn, reference_no,
                    declarant_snapshot_json, consignor_snapshot_json, consignee_snapshot_json, carrier_snapshot_json,
                    customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
                )
                VALUES (
                    :client_id, :record_type, :status, :mrn, :lrn, :reference_no,
                    :declarant_snapshot_json, :consignor_snapshot_json, :consignee_snapshot_json, :carrier_snapshot_json,
                    :customs_office_code, :procedure_code, NULL, NULL, :created_at, :updated_at
                )
                RETURNING id, client_id, record_type, status, is_archived, archived_at, mrn, lrn, reference_no,
                          customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
                """
            ),
            params,
        ).mappings().first()
    else:
        db.execute(
            text(
                """
                INSERT INTO records (
                    client_id, record_type, status, mrn, lrn, reference_no,
                    declarant_snapshot_json, consignor_snapshot_json, consignee_snapshot_json, carrier_snapshot_json,
                    customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
                )
                VALUES (
                    :client_id, :record_type, :status, :mrn, :lrn, :reference_no,
                    :declarant_snapshot_json, :consignor_snapshot_json, :consignee_snapshot_json, :carrier_snapshot_json,
                    :customs_office_code, :procedure_code, NULL, NULL, :created_at, :updated_at
                )
                """
            ),
            params,
        )
        inserted = db.execute(
            text(
                """
                SELECT id, client_id, record_type, status, is_archived, archived_at, mrn, lrn, reference_no,
                       customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
                FROM records
                WHERE id = :record_id
                """
            ),
            {"record_id": _sqlite_last_insert_rowid(db)},
        ).mappings().first()
    # log_event commits the record, sequence and audit in one transaction.
    if not inserted:
        raise HTTPException(status_code=500, detail="record_create_failed")

    log_event(
        db=db,
        event_type="record.created",
        client_id=int(inserted["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(inserted["id"]),
            "record_type": str(inserted["record_type"]),
            "status": str(inserted["status"]),
            "lrn": allocated_lrn,
            "lrn_source": "system_sequence" if lrn_info else "provided",
            "lrn_allocation": lrn_info,
        },
    )
    return RecordListItemOut(**dict(inserted))


@router.post("/records/{record_id}/documents:link", response_model=RecordDocumentLinkOut)
def link_record_document(
    record_id: int,
    payload: RecordDocumentLinkIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordDocumentLinkOut:
    _require_records_access(current_user)
    record = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)

    doc = db.execute(
        text("SELECT id, client_id, source FROM documents WHERE id = :document_id"),
        {"document_id": int(payload.document_id)},
    ).mappings().first()
    if not doc:
        raise HTTPException(status_code=404, detail="document_not_found")
    if _is_client(current_user) and int(doc["client_id"]) != int(current_user.client_id):
        raise HTTPException(status_code=404, detail="document_not_found")
    if int(doc["client_id"]) != int(record["client_id"]):
        raise HTTPException(status_code=422, detail="document_client_mismatch")
    # EX form files are owned by their declaration. Generic archive links must
    # not bypass draft permissions, attachment limits or recoverable detach.
    if doc["source"] == "ex-form" or payload.role == "ex-form-attachment":
        raise HTTPException(status_code=409, detail="Šį failą susiekite arba atkurkite deklaracijos „Failai“ lange.")

    exists = db.execute(
        text(
            """
            SELECT 1
            FROM record_documents
            WHERE record_id = :record_id AND document_id = :document_id
            """
        ),
        {"record_id": record_id, "document_id": int(payload.document_id)},
    ).first()

    linked = False
    if not exists:
        db.execute(
            text(
                """
                INSERT INTO record_documents (record_id, document_id, link_type, linked_at)
                VALUES (:record_id, :document_id, :link_type, :linked_at)
                """
            ),
            {
                "record_id": record_id,
                "document_id": int(payload.document_id),
                "link_type": payload.role,
                "linked_at": datetime.utcnow(),
            },
        )
        db.commit()
        linked = True

    log_event(
        db=db,
        event_type="record.document_linked",
        client_id=int(record["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={
            "record_id": int(record_id),
            "document_id": int(payload.document_id),
            "role": payload.role,
            "linked": linked,
        },
    )
    if linked:
        log_event(
            db=db,
            event_type="record.updated",
            client_id=int(record["client_id"]),
            user_id=int(current_user.id),
            request=request,
            meta_dict={
                "record_id": int(record_id),
                "reason": "document_linked",
            },
        )
    return RecordDocumentLinkOut(
        record_id=int(record_id),
        document_id=int(payload.document_id),
        role=payload.role,
        linked=linked,
    )


@router.get("/records/{record_id}/messages", response_model=list[RecordMessageOut])
def list_record_messages(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[RecordMessageOut]:
    _require_records_access(current_user)
    _ = _ensure_record_scope_or_404(db, record_id=record_id, current_user=current_user)

    rows = db.execute(
        text(
            """
            SELECT id, direction, message_type, received_at, storage_key, summary_json, raw_hash, created_at
            FROM customs_messages
            WHERE record_id = :record_id
            ORDER BY COALESCE(received_at, created_at) DESC
            """
        ),
        {"record_id": int(record_id)},
    ).mappings().all()

    out: list[RecordMessageOut] = []
    for row in rows:
        item = dict(row)
        raw_summary = item.get("summary_json")
        if isinstance(raw_summary, str):
            try:
                item["summary_json"] = json.loads(raw_summary)
            except Exception:
                item["summary_json"] = None
        out.append(RecordMessageOut(**item))
    return out


@router.post("/records/{record_id}/dataset/{dataset_id}/ie515_export", response_model=RecordIe515ExportOut)
def export_record_ie515(
    record_id: int,
    dataset_id: int,
    payload: RecordIe515ExportIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecordIe515ExportOut:
    if not _is_admin_or_manager(current_user):
        raise HTTPException(403, "Reikalingos vadybininko teisės.")
    record, dataset_row = _ensure_dataset_scope_or_404(db, record_id=record_id, dataset_id=dataset_id, current_user=current_user)
    from app.services.record_xml_artifacts import load_bytes
    from app.services.exporter_gate import require_record_exporter
    dataset = _json_from_maybe_text(dataset_row.get("dataset_json"), {})
    require_record_exporter(db, record, dataset)
    try:
        raw, artifact, stored = load_bytes(db, record_id, dataset_id, current_user.client_id, allow_staff_scope=True)
    except Exception as exc:
        log_event(db=db,event_type="dataset.ie515_export_rejected",client_id=int(record["client_id"]),user_id=int(current_user.id),request=request,
                  meta_dict={"record_id":int(record_id),"dataset_id":int(dataset_id),"sender_role":payload.sender_role,
                             "rejection_stage":"stored_artifact","build_failure_kind":"http_rejection" if isinstance(exc,HTTPException) else "unexpected_error",
                             "build_http_status":exc.status_code if isinstance(exc,HTTPException) else 500,
                             "xml_sha256":None,"xml_size_bytes":None,"xsd_checked":False,"xsd_valid":False,
                             "ready_for_submission":False,"business_rules_checked":False})
        raise
    if stored['sender_role'] != payload.sender_role:
        raise HTTPException(409, 'ARCHIVE_XML_IMMUTABLE_SENDER_CHANGED')
    envelope = stored['envelope_json']
    if isinstance(envelope,str):envelope=json.loads(envelope)
    log_event(db=db,event_type='dataset.ie515_export_downloaded',client_id=record['client_id'],user_id=current_user.id,request=request,
              meta_dict={'record_id':record_id,'dataset_id':dataset_id,'xml_sha256':artifact['xml_sha256'],'source':'stored_version_artifact'})
    return RecordIe515ExportOut(record_id=record_id,dataset_id=dataset_id,xml_text=raw.decode('utf-8'),
        xml_sha256=artifact['xml_sha256'],xsd_validation=artifact['xsd_validation'],envelope=envelope,
        metadata_origin={'source':'stored immutable version artifact'},download_filename=artifact['download_filename'])



@router.get('/records/{record_id}/dataset/{dataset_id}/xml-artifact')
def get_record_xml_artifact(record_id:int,dataset_id:int,db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    _ensure_dataset_scope_or_404(db,record_id=record_id,dataset_id=dataset_id,current_user=current_user)
    from app.services.record_xml_artifacts import describe
    return describe(db,dataset_id)

@router.get('/records/{record_id}/dataset/{dataset_id}/xml-artifact/content')
def download_record_xml_artifact(record_id:int,dataset_id:int,request:Request,db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    record,_=_ensure_dataset_scope_or_404(db,record_id=record_id,dataset_id=dataset_id,current_user=current_user)
    from app.services.record_xml_artifacts import load_bytes
    from fastapi import Response
    raw,artifact,_=load_bytes(db,record_id,dataset_id,current_user.client_id,allow_staff_scope=_is_admin_or_manager(current_user))
    log_event(db=db,event_type='dataset.ie515_export_downloaded',client_id=record['client_id'],user_id=current_user.id,request=request,
              meta_dict={'record_id':record_id,'dataset_id':dataset_id,'xml_sha256':artifact['xml_sha256'],'source':'stored_version_artifact'})
    return Response(raw,media_type='application/xml',headers={'Content-Disposition':'attachment; filename="'+artifact['download_filename']+'"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

@router.post('/records/{record_id}/dataset/{dataset_id}/xml-artifact')
def materialize_record_xml_artifact(record_id:int,dataset_id:int,payload:RecordXmlArtifactCreateIn,request:Request,db:Session=Depends(get_db),current_user:User=Depends(get_current_user)):
    if not _is_admin_or_manager(current_user):raise HTTPException(403,'Reikalingos vadybininko teisės.')
    record,dataset=_ensure_dataset_scope_or_404(db,record_id=record_id,dataset_id=dataset_id,current_user=current_user)
    from app.services.record_xml_artifacts import persist_for_save
    artifact=persist_for_save(db,record_id,current_user.id,dataset_id=dataset_id,sender_role=payload.sender_role,expected_dataset_sha256=payload.expected_dataset_sha256)
    log_event(db=db,event_type='dataset.xml_artifact_materialized',client_id=record['client_id'],user_id=current_user.id,request=request,
              meta_dict={'record_id':record_id,'dataset_id':dataset_id,'xml_artifact':artifact})
    return artifact


def _require_current_form_review(db, actor_id, record_id, dataset_id, data):
    from app.domain.preparation.form_review_completion import require_current_completion_in_session
    from app.domain.declarations import attachment_packager as packages
    try:
        require_current_completion_in_session(db, actor_id, record_id, dataset_id, data)
    except (packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentAccessError,
            packages.DeclarationAttachmentValidationError, packages.DeclarationAttachmentNotFoundError) as exc:
        raise HTTPException(status_code=409, detail="form_review_context_stale") from exc
