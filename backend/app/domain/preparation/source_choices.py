"""Explicit staff application of current source candidates to draft summary only."""
from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from app.domain.declarations import attachment_packager as packages
from app.domain.drafts.service import _apply_summary_patch
from app.domain.preparation.evidence import inspect_sources_in_session
from app.domain.preparation.carrier_fields import CARRIER_FIELDS, normalize_carrier_field

TARGETS = {"invoice_number": ("invoice", "invoice_number"), "date": ("invoice", "invoice_date"),
           "currency": ("invoice", "currency"), "total_amount": ("invoice", "total_amount"),
           "incoterm": ("invoice", "incoterm"), "incoterm_place": ("instructions", "incoterm_place"),
           "gross_weight": ("packing", "gross_weight"), "net_weight": ("packing", "net_weight"),
           "package_count": ("packing", "package_count"), "vehicle": ("transport", "vehicle"),
           "temperature": ("instructions", "temperature"), "delivery_address": ("instructions", "delivery_address"),
           "permit_reference": ("instructions", "permit_reference"),
           "carrier_name": ("transport", "carrier_name"), "carrier_address": ("transport", "carrier_address"),
           "carrier_eori": ("transport", "carrier_eori")}


def _normalize(field, value):
    if field in CARRIER_FIELDS:
        return normalize_carrier_field(field, value)
    if value is None or isinstance(value, bool):
        raise ValueError("invalid_value")
    text = str(value).strip()
    if not text or len(text) > 300:
        raise ValueError("invalid_value")
    if field == "date":
        return date.fromisoformat(text).isoformat()
    if field == "currency":
        if not re.fullmatch(r"[A-Z]{3}", text):
            raise ValueError("invalid_currency")
    if field == "incoterm" and text not in {"EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF"}:
        raise ValueError("invalid_incoterm")
    if field == "package_count":
        if not re.fullmatch(r"[0-9]{1,9}", text):
            raise ValueError("invalid_count")
        return int(text)
    if field in {"total_amount", "gross_weight", "net_weight"}:
        if not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,6})?", text):
            raise ValueError("invalid_decimal")
        amount = Decimal(text)
        if not amount.is_finite() or amount < 0:
            raise ValueError("invalid_decimal")
        if field == "total_amount" and amount != amount.quantize(Decimal("0.01")):
            raise ValueError("amount_precision_requires_review")
        return text
    return text


def source_choice_state(draft, evidence):
    """Describe recorded choices without repairing or deleting stale values."""
    summary = (draft.extracted_data or {}).get("summary") or {}
    if not isinstance(summary, dict):
        return {"fields": [], "current_count": 0, "stale_count": 0, "unreviewed_count": 0,
                "issues": ["summary_invalid"], "requires_review": True,
                "evidence_fingerprint": evidence["evidence_fingerprint"], "changed": False}
    journal = summary.get("_source_choices") or {}
    invalid_journal = not isinstance(journal, dict)
    candidates = {candidate["candidate_id"]: candidate for candidate in evidence["inventory"]["candidates"]}
    fields = []
    for field, (section, key) in TARGETS.items():
        section_value = summary.get(section) or {}
        value = section_value.get(key) if isinstance(section_value, dict) else None
        chosen = journal if invalid_journal else journal.get(field)
        if chosen is None and value is None:
            continue
        issues = []
        if chosen is None:
            state = "unreviewed"
        elif not isinstance(chosen, dict):
            state = "stale"
            issues.append("source_choice_invalid")
        else:
            candidate = candidates.get(chosen.get("candidate_id"))
            if (not evidence["input_context_fingerprint"] or
                    chosen.get("input_context_fingerprint") != evidence["input_context_fingerprint"]):
                issues.append("source_context_changed")
            if (not candidate or candidate["field"] != field or candidate["source"].get("incomplete")
                    or candidate["source"] != chosen.get("source")):
                issues.append("source_candidate_unavailable")
            else:
                try:
                    if _normalize(field, candidate["value"]) != chosen.get("value"):
                        issues.append("source_value_changed")
                except (ValueError, ArithmeticError):
                    issues.append("source_value_invalid")
            if value != chosen.get("value"):
                issues.append("summary_value_changed")
            if not chosen.get("reviewed_by") or not chosen.get("reason"):
                issues.append("source_review_missing")
            state = "stale" if issues else "current"
        record = chosen if isinstance(chosen, dict) else {}
        fields.append({"field": field, "state": state, "issues": issues,
                       "value": value, "source": record.get("source"),
                       "reviewed_by": record.get("reviewed_by"), "reviewed_at": record.get("reviewed_at")})
    stale = sum(item["state"] == "stale" for item in fields)
    return {"fields": fields, "current_count": sum(item["state"] == "current" for item in fields),
            "stale_count": stale, "issues": ["source_choice_journal_invalid"] if invalid_journal else [],
            "requires_review": bool(stale or invalid_journal),
            "unreviewed_count": sum(item["state"] == "unreviewed" for item in fields),
            "evidence_fingerprint": evidence["evidence_fingerprint"], "changed": False}


def inspect_source_choices(draft_id, actor_user_id):
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        return source_choice_state(draft, inspect_sources_in_session(db, draft, docs, client_id))


def apply_source_choices(draft_id, actor_user_id, candidate_ids, expected_evidence_fingerprint, reason):
    if (not isinstance(candidate_ids, list) or not 1 <= len(candidate_ids) <= 20
            or len(set(candidate_ids)) != len(candidate_ids) or not isinstance(reason, str)
            or not 1 <= len(reason.strip()) <= 1000):
        raise packages.DeclarationAttachmentValidationError(["source_choice_invalid"])
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        evidence = inspect_sources_in_session(db, draft, docs, client_id)
        available = {c["candidate_id"]: c for c in evidence["inventory"]["candidates"]}
        if any(identity not in available for identity in candidate_ids):
            raise packages.DeclarationAttachmentConflictError("source_candidate_stale")
        choices = [available[identity] for identity in candidate_ids]
        if len({c["field"] for c in choices}) != len(choices):
            raise packages.DeclarationAttachmentValidationError(["choose_one_source_per_field"])
        if any(c["field"] not in TARGETS or c["source"].get("incomplete") for c in choices):
            raise packages.DeclarationAttachmentValidationError(["source_choice_requires_complete_supported_field"])
        if any(evidence["inventory"]["limits"].values()):
            raise packages.DeclarationAttachmentValidationError(["source_inventory_incomplete"])
        input_context = evidence["input_context_fingerprint"]
        if input_context is None:
            raise packages.DeclarationAttachmentConflictError("preparation_source_context_unavailable")
        summary = deepcopy((draft.extracted_data or {}).get("summary") or {})
        journal = deepcopy(summary.get("_source_choices") or {})
        batch = packages._digest({"candidate_ids": sorted(candidate_ids), "evidence": expected_evidence_fingerprint,
                                  "reason": reason.strip(), "actor": actor_user_id})
        if all(journal.get(c["field"], {}).get("batch_fingerprint") == batch
               and journal.get(c["field"], {}).get("input_context_fingerprint") == input_context
               and (summary.get(TARGETS[c["field"]][0]) or {}).get(TARGETS[c["field"]][1]) == journal[c["field"]].get("value")
               for c in choices):
            return {"ok": True, "applied_fields": sorted(c["field"] for c in choices), "idempotent": True,
                    "core_fields_changed": False, "declaration_fields_changed": False}
        if evidence["evidence_fingerprint"] != expected_evidence_fingerprint:
            raise packages.DeclarationAttachmentConflictError("preparation_evidence_changed")
        patch = {}
        for choice in choices:
            field = choice["field"]
            try:
                value = _normalize(field, choice["value"])
            except (ValueError, InvalidOperation) as exc:
                raise packages.DeclarationAttachmentValidationError(["source_value_requires_review"]) from exc
            section, key = TARGETS[field]
            patch.setdefault(section, deepcopy(summary.get(section) or {}))[key] = value
            journal[field] = {"candidate_id": choice["candidate_id"], "value": value, "source": choice["source"],
                              "reason": reason.strip(), "reviewed_by": actor_user_id, "reviewed_at": packages._now(),
                              "batch_fingerprint": batch, "evidence_fingerprint": expected_evidence_fingerprint,
                              "input_context_fingerprint": input_context}
        patch["_source_choices"] = journal
        # Existing explicit-Apply writer; does not mutate Order or a Records tree.
        _apply_summary_patch(db, draft_id=draft_id, summary_patch=patch, actor_user_id=actor_user_id)
        packages._audit(db, "preparation.source_choices_applied", draft, client_id, actor_user_id, batch)
        return {"ok": True, "applied_fields": sorted(c["field"] for c in choices), "idempotent": False,
                "core_fields_changed": False, "declaration_fields_changed": False,
                "notice": "Pakeista tik juodraščio suvestinė. Deklaraciją ir priedų paketą reikia patikrinti iš naujo."}
