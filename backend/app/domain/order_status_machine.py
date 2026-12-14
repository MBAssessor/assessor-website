from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.order_document_coverage import OrderDocumentCoverage
from app.schemas.order_status import ALLOWED_STATUSES

REQUIRED_DOC_TYPES_FOR_PREPARED = ("invoice", "packing_list", "cmr")

# Keep aligned with WORKFLOW_RULES.MD
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "new": {"in_review"},
    "in_review": {"waiting_client", "prepared", "new"},
    "waiting_client": {"in_review", "prepared"},
    "prepared": {"submitted", "in_review"},
    "submitted": {"released", "in_review"},
    "released": {"done", "in_review"},
    "done": set(),
}


def validate_order_status_change(db: Session, order: Order, to_status: str) -> None:
    if to_status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=422, detail=f"Invalid status: {to_status}")

    from_status = order.status
    if from_status == to_status:
        return

    allowed_next = ALLOWED_TRANSITIONS.get(from_status, set())
    if to_status not in allowed_next:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status transition: {from_status} -> {to_status}",
        )

    if to_status == "prepared":
        _validate_prepared_documents(db, order_id=order.id, client_id=order.client_id)


def _validate_prepared_documents(db: Session, *, order_id: int, client_id: int) -> None:
    rows = db.execute(
        select(OrderDocument.doc_type)
        .where(
            OrderDocument.order_id == order_id,
            OrderDocument.client_id == client_id,
            OrderDocument.doc_type.in_(REQUIRED_DOC_TYPES_FOR_PREPARED),
        )
        .distinct()
    ).all()
    present = {r[0] for r in rows}

    cov_rows = db.execute(
        select(OrderDocumentCoverage.covered_doc_type)
        .where(
            OrderDocumentCoverage.order_id == order_id,
            OrderDocumentCoverage.client_id == client_id,
            OrderDocumentCoverage.covered_doc_type.in_(REQUIRED_DOC_TYPES_FOR_PREPARED),
        )
        .distinct()
    ).all()
    present |= {r[0] for r in cov_rows}

    missing = [t for t in REQUIRED_DOC_TYPES_FOR_PREPARED if t not in present]
    if not missing:
        return

    has_bundle = (
        db.execute(
            select(OrderDocument.id)
            .where(
                OrderDocument.order_id == order_id,
                OrderDocument.client_id == client_id,
                OrderDocument.doc_type == "other",
            )
            .limit(1)
        ).first()
        is not None
    )
    if has_bundle:
        return

    raise HTTPException(
        status_code=422,
        detail=f"Missing required documents for prepared: {', '.join(missing)}",
    )
