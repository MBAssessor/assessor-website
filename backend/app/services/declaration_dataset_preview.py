from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.core.config import settings
from app.models.order import Order


REQUIRED_FIELDS = (
    "invoice_number",
    "invoice_date",
    "invoice_total_amount",
    "packages_count",
    "gross_weight_kg",
    "transport_doc_no",
)


def build_dataset_from_order(
    order: Order,
    draft_data: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[str]]:
    data = draft_data or {}

    invoice_number = data.get("invoice_number")
    invoice_date = data.get("invoice_date")
    invoice_total_amount = data.get("invoice_total_amount")
    invoice_currency = data.get("invoice_currency") or settings.IMDAS_DEFAULT_CURRENCY
    packages_count = data.get("packages_count")
    gross_weight_kg = data.get("gross_weight_kg")
    net_weight_kg = data.get("net_weight_kg")
    transport_doc_no = data.get("transport_doc_no")

    dataset = {
        "order": {
            "order_id": int(order.id),
            "client_id": int(order.client_id),
            "direction": None,
        },
        "invoice": {
            "number": invoice_number,
            "date": invoice_date,
            "total_amount": invoice_total_amount,
            "currency": invoice_currency,
        },
        "shipment": {
            "packages_count": packages_count,
            "gross_weight_kg": gross_weight_kg,
            "net_weight_kg": net_weight_kg,
        },
        "transport": {
            "document_no": transport_doc_no,
        },
    }

    missing_fields: list[str] = []
    if not invoice_number:
        missing_fields.append("invoice_number")
    if not invoice_date:
        missing_fields.append("invoice_date")
    if invoice_total_amount in (None, ""):
        missing_fields.append("invoice_total_amount")
    if packages_count in (None, ""):
        missing_fields.append("packages_count")
    if gross_weight_kg in (None, ""):
        missing_fields.append("gross_weight_kg")
    if not transport_doc_no:
        missing_fields.append("transport_doc_no")

    # Keep explicit deterministic order.
    missing_fields = [name for name in REQUIRED_FIELDS if name in missing_fields]
    return dataset, missing_fields


def generated_at_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
