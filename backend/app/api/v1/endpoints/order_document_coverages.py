from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db, require_roles
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.order_document_coverage import OrderDocumentCoverage
from app.models.user import User
from app.schemas.order_document import DOC_TYPES
from app.schemas.order_document_coverage import OrderDocumentCoverageCreate, OrderDocumentCoverageOut
from app.services.audit import log_event

router = APIRouter()


@router.get("/orders/{order_id}/document_coverages", response_model=list[OrderDocumentCoverageOut])
def list_coverages(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[OrderDocumentCoverageOut]:
    from app.core.client_resource_access import can_access_client
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if order is None or not can_access_client(current_user, order.client_id, db=db):
        raise HTTPException(status_code=404, detail="Order not found")

    rows = db.execute(
        select(OrderDocumentCoverage)
        .where(OrderDocumentCoverage.order_id == order_id)
        .order_by(OrderDocumentCoverage.id.desc())
    ).scalars().all()

    # Even global access cannot accept contradictory coverage/document owners.
    for row in rows:
        doc = db.get(OrderDocument, row.doc_id)
        if (row.order_id != order.id or row.client_id != order.client_id
                or doc is None or doc.order_id != order.id or doc.client_id != order.client_id):
            raise HTTPException(status_code=409, detail="document_coverage_owner_mismatch")

    log_event(
        db=db,
        event_type="order_document_coverage.list",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "count": len(rows), "actor_client_id": current_user.client_id, "target_client_id": order.client_id},
    )

    return [
        OrderDocumentCoverageOut(
            id=r.id,
            order_id=r.order_id,
            client_id=r.client_id,
            doc_id=r.doc_id,
            covered_doc_type=r.covered_doc_type,
            created_by=r.created_by_user_id,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/orders/{order_id}/documents/{doc_id}/coverages",
    response_model=list[OrderDocumentCoverageOut],
    status_code=status.HTTP_201_CREATED,
)
def set_coverages_for_doc(
    order_id: int,
    doc_id: int,
    payload: OrderDocumentCoverageCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[OrderDocumentCoverageOut]:
    order = db.execute(
        select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    doc = db.execute(
        select(OrderDocument).where(
            OrderDocument.id == doc_id,
            OrderDocument.order_id == order_id,
            OrderDocument.client_id == current_user.client_id,
        )
    ).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    if doc.doc_type != "other":
        raise HTTPException(status_code=400, detail="Coverages allowed only for bundle documents (doc_type=other)")

    requested = [t for t in payload.covered_doc_types if t in DOC_TYPES and t != "other"]
    requested = list(dict.fromkeys(requested))  # dedupe, keep order
    if not requested:
        raise HTTPException(status_code=400, detail="covered_doc_types is empty or invalid")

    existing = db.execute(
        select(OrderDocumentCoverage.covered_doc_type).where(
            OrderDocumentCoverage.order_id == order_id,
            OrderDocumentCoverage.client_id == current_user.client_id,
            OrderDocumentCoverage.doc_id == doc_id,
        )
    ).all()
    existing_set = {r[0] for r in existing}

    created: list[OrderDocumentCoverage] = []
    for t in requested:
        if t in existing_set:
            continue
        row = OrderDocumentCoverage(
            order_id=order_id,
            client_id=current_user.client_id,
            doc_id=doc_id,
            covered_doc_type=t,
            created_by_user_id=current_user.id,
        )
        db.add(row)
        created.append(row)

    db.commit()
    for r in created:
        db.refresh(r)

    log_event(
        db=db,
        event_type="order_document_coverage.set",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "doc_id": doc_id, "covered_doc_types": requested},
    )

    # Return all coverages for this doc (created + previously existing)
    rows = db.execute(
        select(OrderDocumentCoverage).where(
            OrderDocumentCoverage.order_id == order_id,
            OrderDocumentCoverage.client_id == current_user.client_id,
            OrderDocumentCoverage.doc_id == doc_id,
        )
        .order_by(OrderDocumentCoverage.id.desc())
    ).scalars().all()

    return [
        OrderDocumentCoverageOut(
            id=r.id,
            order_id=r.order_id,
            client_id=r.client_id,
            doc_id=r.doc_id,
            covered_doc_type=r.covered_doc_type,
            created_by=r.created_by_user_id,
            created_at=r.created_at,
        )
        for r in rows
    ]
