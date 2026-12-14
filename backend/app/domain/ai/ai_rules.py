from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.billing_event import BillingEvent
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.order_status_event import OrderStatusEvent
from app.services.billing import get_billing_policy_for_status
from app.services.declaration_storage import load_declaration
from app.services.submission_store import list_submissions


@dataclass
class AiContext:
    order: Order
    documents: list[OrderDocument]
    submissions: list[Any]
    declaration_exists: bool
    billing_exists_for_status: bool
    submitted_for_too_long: bool
    required_docs_missing: list[str]


def _extract_required_docs() -> list[str]:
    # Keep this aligned with workflow guards for prepared status.
    return ["invoice", "packing_list", "cmr"]


def build_ai_context(db: Session, order: Order) -> AiContext:
    docs = (
        db.execute(
            select(OrderDocument).where(
                OrderDocument.order_id == order.id,
                OrderDocument.client_id == order.client_id,
            )
        )
        .scalars()
        .all()
    )

    required = _extract_required_docs()
    present_doc_types = {d.doc_type for d in docs if d.doc_type}
    missing = [d for d in required if d not in present_doc_types]

    submissions = list_submissions(order.id)
    declaration_exists = load_declaration(order.id) is not None

    policy = get_billing_policy_for_status(order.status)
    billing_exists = True
    if policy:
        billing_exists = (
            db.execute(
                select(BillingEvent.id).where(
                    BillingEvent.order_id == order.id,
                    BillingEvent.service_code == policy.service_code,
                )
            ).first()
            is not None
        )

    submitted_for_too_long = False
    if order.status == "submitted":
        submitted_evt = (
            db.execute(
                select(OrderStatusEvent)
                .where(OrderStatusEvent.order_id == order.id, OrderStatusEvent.to_status == "submitted")
                .order_by(OrderStatusEvent.ts_utc.desc())
            )
            .scalars()
            .first()
        )
        if submitted_evt and submitted_evt.ts_utc:
            now = datetime.now(timezone.utc)
            evt_ts = submitted_evt.ts_utc
            if evt_ts.tzinfo is None:
                evt_ts = evt_ts.replace(tzinfo=timezone.utc)
            submitted_for_too_long = (now - evt_ts) > timedelta(hours=72)

    return AiContext(
        order=order,
        documents=docs,
        submissions=submissions,
        declaration_exists=declaration_exists,
        billing_exists_for_status=billing_exists,
        submitted_for_too_long=submitted_for_too_long,
        required_docs_missing=missing,
    )

