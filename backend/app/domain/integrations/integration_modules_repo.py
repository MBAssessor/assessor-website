from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class IntegrationModuleState:
    module_name: str
    enabled: bool
    network_enabled: bool
    sync_enabled: bool
    updated_at: datetime | None
    updated_by: str | None
    comment: str | None


def _is_postgres(db: Session) -> bool:
    bind = db.get_bind()
    if bind is None:
        return False
    return str(bind.dialect.name).lower() == "postgresql"


def _row_to_state(row: object) -> IntegrationModuleState:
    return IntegrationModuleState(
        module_name=str(row[0]),
        enabled=bool(row[1]),
        network_enabled=bool(row[2]),
        sync_enabled=bool(row[3]),
        updated_at=row[4],
        updated_by=(str(row[5]) if row[5] is not None else None),
        comment=(str(row[6]) if row[6] is not None else None),
    )


def _table_exists(db: Session) -> bool:
    if _is_postgres(db):
        return bool(
            db.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_schema = current_schema()
                          AND table_name = 'integration_modules'
                    )
                    """
                )
            ).scalar()
        )
    row = db.execute(
        text(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table' AND name = 'integration_modules'
            """
        )
    ).first()
    return row is not None


def _normalize_state_for_upsert(
    *,
    enabled: bool | None,
    sync_enabled: bool | None,
    network_enabled: bool | None,
    prev: IntegrationModuleState | None,
) -> tuple[bool, bool, bool]:
    current_enabled = bool(prev.enabled) if prev is not None else False
    current_sync = bool(prev.sync_enabled) if prev is not None else False
    current_network = bool(prev.network_enabled) if prev is not None else False

    next_enabled = current_enabled if enabled is None else bool(enabled)
    next_sync = current_sync if sync_enabled is None else bool(sync_enabled)
    next_network = current_network if network_enabled is None else bool(network_enabled)

    if not next_enabled:
        next_sync = False
        next_network = False

    return next_enabled, next_sync, next_network


def get_module(db: Session, *, module_name: str) -> IntegrationModuleState | None:
    if not _table_exists(db):
        return None
    row = db.execute(
        text(
            """
            SELECT module_name, enabled, network_enabled, sync_enabled, updated_at, updated_by, comment
            FROM integration_modules
            WHERE module_name = :module_name
            """
        ),
        {"module_name": str(module_name)},
    ).first()
    if row is None:
        return None
    return _row_to_state(row)


def list_modules(db: Session) -> list[IntegrationModuleState]:
    if not _table_exists(db):
        return []
    rows = db.execute(
        text(
            """
            SELECT module_name, enabled, network_enabled, sync_enabled, updated_at, updated_by, comment
            FROM integration_modules
            ORDER BY module_name ASC
            """
        )
    ).all()
    return [_row_to_state(row) for row in rows]


def set_module_state(
    db: Session,
    *,
    module_name: str,
    enabled: bool | None = None,
    network_enabled: bool | None = None,
    sync_enabled: bool | None = None,
    updated_by: str | None = None,
    comment: str | None = None,
) -> IntegrationModuleState:
    if not _table_exists(db):
        raise ValueError("integration_modules_table_missing")

    module = str(module_name).strip().lower()
    if not module:
        raise ValueError("module_name_required")

    current = get_module(db, module_name=module)
    next_enabled, next_sync, next_network = _normalize_state_for_upsert(
        enabled=enabled,
        sync_enabled=sync_enabled,
        network_enabled=network_enabled,
        prev=current,
    )
    now_utc = datetime.now(timezone.utc)
    actor = (str(updated_by).strip() if updated_by is not None else None) or None
    note = (str(comment).strip() if comment is not None else None) or None

    db.execute(
        text(
            """
            INSERT INTO integration_modules (
                module_name,
                enabled,
                network_enabled,
                sync_enabled,
                updated_at,
                updated_by,
                comment
            ) VALUES (
                :module_name,
                :enabled,
                :network_enabled,
                :sync_enabled,
                :updated_at,
                :updated_by,
                :comment
            )
            ON CONFLICT (module_name) DO UPDATE
            SET enabled = EXCLUDED.enabled,
                network_enabled = EXCLUDED.network_enabled,
                sync_enabled = EXCLUDED.sync_enabled,
                updated_at = EXCLUDED.updated_at,
                updated_by = EXCLUDED.updated_by,
                comment = EXCLUDED.comment
            """
        ),
        {
            "module_name": module,
            "enabled": bool(next_enabled),
            "network_enabled": bool(next_network),
            "sync_enabled": bool(next_sync),
            "updated_at": now_utc,
            "updated_by": actor,
            "comment": note,
        },
    )
    db.flush()
    saved = get_module(db, module_name=module)
    if saved is None:
        raise ValueError("module_not_persisted")
    return saved

