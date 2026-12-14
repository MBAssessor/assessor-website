from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models.order_draft_field import OrderDraftField


def get_order_draft_fields(db: Session, order_id: int) -> OrderDraftField | None:
    return db.query(OrderDraftField).filter(OrderDraftField.order_id == order_id).first()


def compute_changed_keys(previous: dict[str, Any] | None, current: dict[str, Any] | None) -> list[str]:
    before = previous or {}
    after = current or {}
    keys = set(before.keys()) | set(after.keys())
    changed: list[str] = []
    for key in sorted(keys):
        if before.get(key) != after.get(key):
            changed.append(str(key))
    return changed


def upsert_order_draft_fields(
    db: Session,
    *,
    order_id: int,
    data: dict[str, Any],
    updated_by_user_id: int | None,
) -> tuple[OrderDraftField, list[str]]:
    row = get_order_draft_fields(db, order_id)
    if row is None:
        row = OrderDraftField(
            order_id=order_id,
            data_json=data,
            updated_by_user_id=updated_by_user_id,
        )
        db.add(row)
        db.flush()
        return row, sorted(data.keys())

    changed_keys = compute_changed_keys(row.data_json if isinstance(row.data_json, dict) else {}, data)
    row.data_json = data
    row.updated_by_user_id = updated_by_user_id
    db.flush()
    return row, changed_keys
