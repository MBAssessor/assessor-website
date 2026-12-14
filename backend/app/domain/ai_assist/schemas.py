from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any


ALLOWED_SUMMARY_FIELDS: dict[str, frozenset[str]] = {
    "invoice": frozenset({"invoice_number", "invoice_date", "total_amount", "currency", "incoterm"}),
    "packing": frozenset({"net_weight", "gross_weight", "package_count"}),
    "transport": frozenset({"cmr_number", "awb_number", "n760_number"}),
    "certificates": frozenset({"eur1_number", "chedpp_number", "veterinary_cert_number",
        "phytosanitary_cert_number", "eu001_number", "x061_number", "arrival_decl_number"}),
}


@dataclass(frozen=True)
class AiAssistContext:
    draft_id: int
    summary: dict[str, Any]
    documents: list[dict[str, Any]]
    warnings: list[str]
    meta: dict[str, Any]
    checked_sources_v1: dict[str, Any] = field(default_factory=dict)


def context_payload(context: AiAssistContext) -> dict[str, Any]:
    """The one provider projection also used for the final serialized budget."""
    return {"draft_id": context.draft_id, "summary": context.summary,
            "documents": context.documents, "warnings": context.warnings,
            "meta": context.meta, "checked_sources_v1": context.checked_sources_v1}


def serialize_context(context: AiAssistContext) -> str:
    return json.dumps(context_payload(context), ensure_ascii=True, allow_nan=False,
                      sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class SuggestionResult:
    draft_id: int
    suggested_summary_patch: dict[str, Any]
    suggested_doc_code_overrides: list[dict[str, Any]]
    notes: str
    warnings: list[str]
