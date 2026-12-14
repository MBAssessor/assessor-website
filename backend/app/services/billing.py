from decimal import Decimal, InvalidOperation
from typing import NamedTuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.billing_event import BillingEvent


SERVICE_DEFS: dict[str, str] = {
    "EX_DECLARATION": "EX declaration",
    "RELEASE": "Release / goods released",
    "ORDER_DONE": "Order done / administration",
}

STATUS_TO_SERVICE_CODE: dict[str, str] = {
    "submitted": "EX_DECLARATION",
    "released": "RELEASE",
    "done": "ORDER_DONE",
}

# MVP kainynas (galėsi vėliau perkelti į DB ar konfigą)
# Sumos be PVM (vat_rate taikomas atskirai, jei Contour to reikia)
SERVICE_PRICES: dict[str, Decimal] = {
    "EX_DECLARATION": Decimal("40.00"),
    "RELEASE": Decimal("10.00"),
    "ORDER_DONE": Decimal("5.00"),
}


class BillingPolicy(NamedTuple):
    service_code: str
    service_name: str
    qty: Decimal
    unit_price: Decimal
    vat_rate: Decimal


def get_billing_policy_for_status(to_status: str) -> BillingPolicy | None:
    """
    Single source of truth for status -> billing policy mapping.
    """
    service_code = STATUS_TO_SERVICE_CODE.get(to_status)
    if not service_code:
        return None
    service_name = SERVICE_DEFS.get(service_code, service_code)
    return BillingPolicy(
        service_code=service_code,
        service_name=service_name,
        qty=Decimal("1.0"),
        unit_price=SERVICE_PRICES.get(service_code, Decimal("0.00")),
        vat_rate=Decimal("0.21"),
    )


def _to_decimal(val) -> Decimal | None:
    if val is None:
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError, TypeError):
        return None


def ensure_billing_event_for_status(
    db: Session,
    *,
    client_id: int,
    order_id: int,
    to_status: str,
    actor_user_id: int | None,
) -> BillingEvent | None:
    """
    Create a billing event when order reaches certain statuses.
    Idempotent via UNIQUE(order_id, service_code).
    Returns created event, or None if not applicable / already exists.
    """
    policy = get_billing_policy_for_status(to_status)
    if not policy:
        return None

    amount = policy.qty * policy.unit_price

    ev = BillingEvent(
        client_id=client_id,
        order_id=order_id,
        service_code=policy.service_code,
        service_name=policy.service_name,
        qty=float(policy.qty),
        unit_price=float(policy.unit_price),
        amount=float(amount),
        vat_rate=float(policy.vat_rate),
        created_by_user_id=actor_user_id,
    )
    db.add(ev)

    try:
        db.commit()
        db.refresh(ev)
        return ev
    except IntegrityError:
        # already exists -> idempotent behavior
        db.rollback()
        return None
