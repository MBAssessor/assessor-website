from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.system_setting import SystemSetting

SUBMIT_ARM_STATE_KEY = "submit_arm_state"


def get_submit_arm_state(db: Session) -> dict[str, object]:
    row = db.execute(
        select(SystemSetting).where(SystemSetting.key == SUBMIT_ARM_STATE_KEY)
    ).scalar_one_or_none()
    if not row:
        return {"armed": False, "updated_at": None, "updated_by_user_id": None}
    value = row.value_json if isinstance(row.value_json, dict) else {}
    return {
        "armed": bool(value.get("armed", False)),
        "updated_at": row.updated_at,
        "updated_by_user_id": row.updated_by_user_id,
    }


def set_submit_arm_state(db: Session, *, armed: bool, updated_by_user_id: int | None) -> dict[str, object]:
    row = db.execute(
        select(SystemSetting).where(SystemSetting.key == SUBMIT_ARM_STATE_KEY)
    ).scalar_one_or_none()
    now = datetime.utcnow()
    if not row:
        row = SystemSetting(
            key=SUBMIT_ARM_STATE_KEY,
            value_json={"armed": bool(armed)},
            updated_at=now,
            updated_by_user_id=updated_by_user_id,
        )
        db.add(row)
    else:
        row.value_json = {"armed": bool(armed)}
        row.updated_at = now
        row.updated_by_user_id = updated_by_user_id
    db.flush()
    return {
        "armed": bool(armed),
        "updated_at": row.updated_at,
        "updated_by_user_id": row.updated_by_user_id,
    }
