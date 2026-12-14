from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ai.ai_rules import build_ai_context
from app.domain.ai.ai_suggestions import build_ai_suggestions
from app.models.order import Order


def generate_order_suggestions(db: Session, order_id: int) -> dict:
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if not order:
        return {
            "risk_flags": [],
            "missing_fields": [],
            "recommendations": [],
            "confidence": 0.0,
        }

    ctx = build_ai_context(db, order)
    return build_ai_suggestions(ctx)

