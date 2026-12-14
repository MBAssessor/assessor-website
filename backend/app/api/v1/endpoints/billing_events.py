from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db, require_roles
from app.models.billing_event import BillingEvent
from app.models.order import Order
from app.models.user import User
from app.schemas.billing_event import BillingEventOut
from app.services.audit import log_event

router = APIRouter()


@router.get("/orders/{order_id}/billing_events", response_model=list[BillingEventOut])
def list_order_billing_events(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[BillingEventOut]:
    # Ensure order belongs to same client (your current pattern in orders.py)
    order = db.execute(
        select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    rows = db.execute(
        select(BillingEvent)
        .where(BillingEvent.order_id == order_id, BillingEvent.client_id == current_user.client_id)
        .order_by(BillingEvent.id.desc())
    ).scalars().all()

    log_event(
        db=db,
        event_type="billing_event.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "count": len(rows)},
    )

    return rows
