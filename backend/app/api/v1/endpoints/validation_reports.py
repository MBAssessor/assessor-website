from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional
import xml.etree.ElementTree as ET

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db, require_roles
from app.models.order import Order
from app.models.order_document import OrderDocument

router = APIRouter(tags=["orders"])


@dataclass
class ValidationErrorItem:
    type: Optional[str]
    pointer: Optional[str]
    focus: Optional[str]
    is_custom_user_error: Optional[bool]
    message: Optional[str]


@dataclass
class ValidationReport:
    doc_id: int
    filename: str
    status: Optional[str]
    date: Optional[str]
    errors: list[ValidationErrorItem]
    parse_error: Optional[str] = None


def _parse_bool(value: Optional[str]) -> Optional[bool]:
    if value is None:
        return None
    v = value.strip()
    if v in ("1", "true", "True", "TRUE"):
        return True
    if v in ("0", "false", "False", "FALSE"):
        return False
    return None


def parse_validate_xml(xml_text: str, doc_id: int, filename: str) -> ValidationReport:
    """
    Parses Avilda validate.xml:
    <?xml ...?><ValidationInfo Status="Error" Date="..."><Error ...><message>...</message></Error>...</ValidationInfo>
    """
    try:
        root = ET.fromstring(xml_text)
        if root.tag != "ValidationInfo":
            # Some files might include namespaces or different root; still try best-effort
            # If namespace exists, tag can be "{ns}ValidationInfo"
            if root.tag.endswith("ValidationInfo"):
                pass
            else:
                return ValidationReport(
                    doc_id=doc_id,
                    filename=filename,
                    status=None,
                    date=None,
                    errors=[],
                    parse_error=f"unexpected_root:{root.tag}",
                )

        status = root.attrib.get("Status")
        date = root.attrib.get("Date")

        errors: list[ValidationErrorItem] = []
        # handle namespaces: iterate any child whose tag endswith 'Error'
        for err in list(root):
            if not err.tag.endswith("Error"):
                continue
            msg_el = None
            for ch in list(err):
                if ch.tag.endswith("message"):
                    msg_el = ch
                    break
            message = (msg_el.text or "").strip() if msg_el is not None else None

            errors.append(
                ValidationErrorItem(
                    type=err.attrib.get("type"),
                    pointer=err.attrib.get("pointer"),
                    focus=err.attrib.get("focus"),
                    is_custom_user_error=_parse_bool(err.attrib.get("iscustomusererror")),
                    message=message,
                )
            )

        return ValidationReport(
            doc_id=doc_id,
            filename=filename,
            status=status,
            date=date,
            errors=errors,
        )
    except Exception as e:
        return ValidationReport(
            doc_id=doc_id,
            filename=filename,
            status=None,
            date=None,
            errors=[],
            parse_error=str(e),
        )


@router.get("/api/orders/{order_id}/validation_reports")
def get_validation_reports(
    order_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
) -> dict[str, Any]:
    """
    Phase 2.3a:
    - Read attached *.validate.xml docs for the order
    - Parse into UI-ready JSON
    """
    # same access model as orders/documents: admin/manager, client if own client_id
    # We'll follow existing pattern by using require_roles for admin/manager only for now (safe).
    require_roles(user, ["admin", "manager"])

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="order_not_found")

    docs = (
        db.execute(
            select(OrderDocument)
            .where(OrderDocument.order_id == order_id)
            .where(OrderDocument.filename_original.like("%.validate.xml"))
            .order_by(OrderDocument.uploaded_at.desc())
        )
        .scalars()
        .all()
    )

    reports: list[ValidationReport] = []
    for d in docs:
        # storage_path exists in DB even if not exposed in API output
        storage_path = getattr(d, "storage_path", None)
        if not storage_path:
            reports.append(
                ValidationReport(
                    doc_id=d.id,
                    filename=d.filename_original,
                    status=None,
                    date=None,
                    errors=[],
                    parse_error="missing_storage_path",
                )
            )
            continue

        try:
            xml_text = Path(storage_path).read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            reports.append(
                ValidationReport(
                    doc_id=d.id,
                    filename=d.filename_original,
                    status=None,
                    date=None,
                    errors=[],
                    parse_error=f"read_error:{e}",
                )
            )
            continue

        reports.append(parse_validate_xml(xml_text, doc_id=d.id, filename=d.filename_original))

    return {
        "order_id": order_id,
        "reports": [
            {
                "doc_id": r.doc_id,
                "filename": r.filename,
                "status": r.status,
                "date": r.date,
                "errors": [
                    {
                        "type": e.type,
                        "pointer": e.pointer,
                        "focus": e.focus,
                        "is_custom_user_error": e.is_custom_user_error,
                        "message": e.message,
                    }
                    for e in r.errors
                ],
                "parse_error": r.parse_error,
            }
            for r in reports
        ],
    }
