from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.declaration import Declaration
from app.services.system_settings import get_submit_arm_state


def compute_submit_readiness(db: Session, declaration: Declaration, settings: Any) -> dict[str, Any]:
    arm_state = get_submit_arm_state(db)
    submit_armed_env = bool(getattr(settings, "SUBMIT_ARMED", False))
    submit_armed_db = bool(arm_state.get("armed", False))
    policy = {
        "submit_armed": bool(submit_armed_env and submit_armed_db),
        "submit_armed_env": submit_armed_env,
        "submit_armed_db": submit_armed_db,
        "require_validation_ok": bool(getattr(settings, "SUBMIT_REQUIRE_VALIDATION_OK", True)),
        "require_missing_fields_empty": bool(getattr(settings, "SUBMIT_REQUIRE_MISSING_FIELDS_EMPTY", True)),
        "require_latest_revision": bool(getattr(settings, "SUBMIT_REQUIRE_LATEST_REVISION", True)),
    }
    checks: list[dict[str, Any]] = []

    def _add_check(name: str, ok: bool, *, required: bool, detail: str | None = None) -> None:
        checks.append(
            {
                "name": name,
                "ok": bool(ok),
                "severity": "error" if required else "warning",
                "detail": detail,
            }
        )

    status_ok = str(declaration.status or "") == "draft_xml"
    _add_check("exporter_archive_binding", False, required=True,
               detail="Legacy IE513 requires a reviewed canonical EX archive form.")
    _add_check(
        "status_is_draft_xml",
        status_ok,
        required=True,
        detail=None if status_ok else f"status={declaration.status}",
    )

    validation = declaration.validation_json if isinstance(declaration.validation_json, dict) else {}
    validation_ok = bool(validation.get("ok"))
    _add_check(
        "validation_ok",
        validation_ok,
        required=policy["require_validation_ok"],
        detail=None if validation_ok else "validation_json.ok is false",
    )

    missing_fields = declaration.dataset_missing_fields_json if isinstance(declaration.dataset_missing_fields_json, list) else []
    missing_empty_ok = len(missing_fields) == 0
    _add_check(
        "missing_fields_empty",
        missing_empty_ok,
        required=policy["require_missing_fields_empty"],
        detail=None if missing_empty_ok else f"missing_fields_count={len(missing_fields)}",
    )

    root_id = int(declaration.parent_declaration_id or declaration.id)
    latest_revision = (
        db.execute(
            select(func.max(Declaration.revision_no)).where(
                or_(
                    Declaration.id == root_id,
                    Declaration.parent_declaration_id == root_id,
                )
            )
        )
        .scalars()
        .first()
    )
    latest_revision_no = int(latest_revision or declaration.revision_no or 1)
    is_latest_revision = int(declaration.revision_no or 1) == latest_revision_no
    _add_check(
        "is_latest_revision",
        is_latest_revision,
        required=policy["require_latest_revision"],
        detail=(
            None
            if is_latest_revision
            else f"current_revision_no={int(declaration.revision_no or 1)}, latest_revision_no={latest_revision_no}"
        ),
    )

    xml_text = str(declaration.xml_text or "")
    has_xml_text = len(xml_text.strip()) > 0
    _add_check(
        "has_xml_text",
        has_xml_text,
        required=True,
        detail=None if has_xml_text else "xml_text is empty",
    )

    required_checks = [c for c in checks if c.get("severity") == "error"]
    ready = all(bool(c.get("ok")) for c in required_checks)
    blockers = [str(c.get("name")) for c in required_checks if not bool(c.get("ok"))]
    if not submit_armed_env:
        blockers.append("submit_not_armed_env")
    if not submit_armed_db:
        blockers.append("submit_not_armed_db")

    return {
        "declaration_id": int(declaration.id),
        "armed": bool(submit_armed_env and submit_armed_db),
        "ready": bool(ready),
        "checks": checks,
        "blockers": blockers,
        "policy": policy,
    }
