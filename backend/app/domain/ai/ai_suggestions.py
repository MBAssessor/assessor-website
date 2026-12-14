from __future__ import annotations

from typing import Any

from app.domain.ai.ai_rules import AiContext


def _missing_doc_flags(ctx: AiContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not ctx.required_docs_missing:
        return out
    out.append(
        {
            "code": "missing_required_documents",
            "severity": "high",
            "message": "Truksta privalomu dokumentu paruosimui.",
            "details": {"missing_doc_types": ctx.required_docs_missing},
        }
    )
    return out


def _submission_xml_flags(ctx: AiContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sub in ctx.submissions:
        artifacts = set(getattr(sub, "artifacts", []) or [])
        if "xml/IE513.xml" not in artifacts:
            out.append(
                {
                    "code": "submission_missing_xml",
                    "severity": "medium",
                    "message": f"Submission #{sub.id} dar neturi XML.",
                    "details": {"submission_id": sub.id},
                }
            )
    return out


def _billing_flags(ctx: AiContext) -> list[dict[str, Any]]:
    if ctx.billing_exists_for_status:
        return []
    return [
        {
            "code": "billing_event_missing",
            "severity": "medium",
            "message": "Statusui tiketas billing event nerastas.",
            "details": {"order_status": ctx.order.status},
        }
    ]


def _stale_submitted_flags(ctx: AiContext) -> list[dict[str, Any]]:
    if not ctx.submitted_for_too_long:
        return []
    return [
        {
            "code": "submitted_too_long",
            "severity": "medium",
            "message": "Order per ilgai yra submitted busenoje.",
            "details": {"order_status": ctx.order.status},
        }
    ]


def _doc_type_hints(ctx: AiContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for d in ctx.documents:
        filename = (d.filename_original or "").lower()
        if filename.endswith(".pdf") and d.doc_type == "other":
            out.append(
                {
                    "code": "pdf_other_doc_type",
                    "severity": "low",
                    "message": f'Dokumentas "{d.filename_original}" yra PDF su doc_type=other.',
                    "details": {"doc_id": d.id, "doc_type": d.doc_type},
                }
            )
    return out


def build_ai_suggestions(ctx: AiContext) -> dict[str, Any]:
    risk_flags: list[dict[str, Any]] = []
    risk_flags.extend(_missing_doc_flags(ctx))
    risk_flags.extend(_submission_xml_flags(ctx))
    risk_flags.extend(_billing_flags(ctx))
    risk_flags.extend(_stale_submitted_flags(ctx))
    risk_flags.extend(_doc_type_hints(ctx))

    recommendations: list[str] = []
    if ctx.required_docs_missing:
        recommendations.append("Ikelkite trukstamus dokumentus pries statuso pakeitimus.")
    if ctx.submissions and any("xml/IE513.xml" not in set(getattr(s, "artifacts", []) or []) for s in ctx.submissions):
        recommendations.append("Sugeneruokite XML submission'ams, kuriems jo truksta.")
    if not ctx.declaration_exists:
        recommendations.append("Uzpildykite declaration_data pries submission eksporta.")
    if not ctx.billing_exists_for_status:
        recommendations.append("Patikrinkite billing event pagal dabartini statusa.")

    missing_fields: list[str] = []
    if not ctx.declaration_exists:
        missing_fields.append("declaration_data")
    missing_fields.extend([f"document:{d}" for d in ctx.required_docs_missing])

    base_conf = 1.0
    if risk_flags:
        base_conf = max(0.35, 1.0 - (0.08 * len(risk_flags)))

    return {
        "risk_flags": risk_flags,
        "missing_fields": missing_fields,
        "recommendations": recommendations,
        "confidence": round(base_conf, 2),
    }

