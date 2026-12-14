from __future__ import annotations

from typing import Any


def validate_declaration_dataset(dataset: dict) -> dict:
    errors: list[str] = []

    if not isinstance(dataset, dict):
        return {"ok": False, "errors": ["invalid:dataset"]}

    client_id = dataset.get("client_id")
    if client_id is None:
        errors.append("missing:client_id")

    invoice = dataset.get("invoice")
    if not isinstance(invoice, dict):
        invoice = {}

    if _is_missing(invoice.get("total_amount")):
        errors.append("missing:invoice.total_amount")
    if _is_missing(invoice.get("currency")):
        errors.append("missing:invoice.currency")
    if _is_missing(invoice.get("invoice_date")):
        errors.append("missing:invoice.invoice_date")

    return {"ok": len(errors) == 0, "errors": errors}


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False
