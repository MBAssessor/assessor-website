from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.db.session import SessionLocal
from app.domain.declarations.schemas import (
    CertificatesSummary,
    DeclarationDataset,
    InvoiceSummary,
    PackingSummary,
    TransportSummary,
)
from app.models.order_draft import OrderDraft
from app.services.audit import log_event_system


def build_declaration_dataset(draft_id: int, actor_user_id: int) -> dict:
    with SessionLocal() as db:
        draft = db.execute(select(OrderDraft).where(OrderDraft.id == draft_id)).scalars().first()
        if draft is None:
            raise ValueError("draft_not_found")

        data = draft.extracted_data if isinstance(draft.extracted_data, dict) else {}
        summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}

        raw_client_id = data.get("client_id")
        client_id = raw_client_id if isinstance(raw_client_id, int) else None

        invoice_raw = summary.get("invoice") if isinstance(summary.get("invoice"), dict) else {}
        packing_raw = summary.get("packing") if isinstance(summary.get("packing"), dict) else {}
        transport_raw = summary.get("transport") if isinstance(summary.get("transport"), dict) else {}
        certificates_raw = (
            summary.get("certificates") if isinstance(summary.get("certificates"), dict) else {}
        )

        invoice = InvoiceSummary(
            invoice_number=_to_optional_str(invoice_raw.get("invoice_number")),
            invoice_date=_to_optional_str(invoice_raw.get("invoice_date")),
            total_amount=_to_optional_float(invoice_raw.get("total_amount")),
            currency=_to_optional_str(invoice_raw.get("currency")),
            incoterm=_to_optional_str(invoice_raw.get("incoterm")),
        )
        packing = PackingSummary(
            net_weight=_to_optional_float(packing_raw.get("net_weight")),
            gross_weight=_to_optional_float(packing_raw.get("gross_weight")),
            package_count=_to_optional_int(packing_raw.get("package_count")),
        )
        transport = TransportSummary(
            cmr_number=_to_optional_str(transport_raw.get("cmr_number")),
            awb_number=_to_optional_str(transport_raw.get("awb_number")),
            n760_number=_to_optional_str(transport_raw.get("n760_number")),
        )
        certificates = CertificatesSummary(
            eur1_number=_to_optional_str(certificates_raw.get("eur1_number")),
            chedpp_number=_to_optional_str(certificates_raw.get("chedpp_number")),
            veterinary_cert_number=_to_optional_str(certificates_raw.get("veterinary_cert_number")),
            phytosanitary_cert_number=_to_optional_str(
                certificates_raw.get("phytosanitary_cert_number")
            ),
            eu001_number=_to_optional_str(certificates_raw.get("eu001_number")),
            x061_number=_to_optional_str(certificates_raw.get("x061_number")),
            arrival_decl_number=_to_optional_str(certificates_raw.get("arrival_decl_number")),
        )

        warnings = _normalize_warnings(summary.get("_warnings"))
        missing = _build_missing(client_id=client_id, invoice=invoice)

        dataset = DeclarationDataset(
            draft_id=int(draft.id),
            client_id=client_id,
            invoice=invoice,
            packing=packing,
            transport=transport,
            certificates=certificates,
            warnings=warnings,
            missing=missing,
        )

        log_event_system(
            db,
            event_type="declaration_dataset_built",
            client_id=client_id,
            user_id=int(actor_user_id),
            meta_dict={"draft_id": int(draft.id), "actor_user_id": int(actor_user_id)},
        )
        return dataset.model_dump()


def _normalize_warnings(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []

    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        value = item.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _to_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return str(value)


def _to_optional_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False


def _build_missing(*, client_id: int | None, invoice: InvoiceSummary) -> list[str]:
    missing: list[str] = []
    if client_id is None:
        missing.append("client_id")
    if _is_missing(invoice.total_amount):
        missing.append("invoice.total_amount")
    if _is_missing(invoice.currency):
        missing.append("invoice.currency")
    if _is_missing(invoice.invoice_date):
        missing.append("invoice.invoice_date")
    return missing
