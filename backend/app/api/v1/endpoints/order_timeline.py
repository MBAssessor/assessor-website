from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db, require_roles
from app.core.client_resource_access import can_access_client
from app.models.order import Order
from app.models.order_status_event import OrderStatusEvent
from app.models.user import User
from app.schemas.order_timeline import OrderCommentCreate, OrderTimelineEventOut
from app.services.audit import log_event

router = APIRouter()


@router.get("/orders/{order_id}/timeline", response_model=list[OrderTimelineEventOut])
def list_timeline(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[OrderTimelineEventOut]:
    order = db.execute(
        select(Order).where(Order.id == order_id)
    ).scalar_one_or_none()
    if not order or not can_access_client(current_user, order.client_id, db=db):
        raise HTTPException(status_code=404, detail="Order not found")

    events = db.execute(
        select(OrderStatusEvent)
        .where(OrderStatusEvent.order_id == order_id, OrderStatusEvent.client_id == order.client_id)
        .order_by(OrderStatusEvent.id.desc())
    ).scalars().all()

    log_event(
        db=db,
        event_type="order_timeline.list",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, "order_id": order_id, "count": len(events)},
    )

    return [
        OrderTimelineEventOut(
            id=e.id,
            order_id=e.order_id,
            ts_utc=e.ts_utc,
            actor_user_id=e.actor_user_id,
            event_type=e.event_type,
            from_status=e.from_status,
            to_status=e.to_status,
            comment=e.comment,
        )
        for e in events
    ]


@router.post(
    "/orders/{order_id}/timeline/comment",
    response_model=OrderTimelineEventOut,
    status_code=status.HTTP_201_CREATED,
)
def add_comment(
    order_id: int,
    payload: OrderCommentCreate,
    request: Request,
    db: Session = Depends(get_db),
    # ✅ RBAC: tik admin/manager gali rašyti komentarus
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderTimelineEventOut:
    order = db.execute(
        select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    ev = OrderStatusEvent(
        order_id=order_id,
        client_id=current_user.client_id,
        actor_user_id=current_user.id,
        event_type="comment",
        comment=payload.comment,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)

    log_event(
        db=db,
        event_type="order_timeline.comment",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "event_id": ev.id},
    )

    return OrderTimelineEventOut(
        id=ev.id,
        order_id=ev.order_id,
        ts_utc=ev.ts_utc,
        actor_user_id=ev.actor_user_id,
        event_type=ev.event_type,
        from_status=ev.from_status,
        to_status=ev.to_status,
        comment=ev.comment,
    )
