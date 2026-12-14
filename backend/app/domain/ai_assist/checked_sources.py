"""Bounded, current source data for AI suggestions; never instruction authority.

This adapter reads existing preparation evidence. It neither extracts files again
nor writes reviews, declarations, mail, or submission state.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import re

from app.core.config import settings
from app.domain.ai_assist.schemas import (
    ALLOWED_SUMMARY_FIELDS, AiAssistContext, context_payload, serialize_context,
)
from app.domain.declarations import attachment_packager as packages
from app.domain.drafts.text_extract import validate_structured_rows
from app.domain.preparation import clarifications, evidence, invoice_lines
from app.domain.preparation.source_inventory import KNOWN_FIELDS
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.order_document import OrderDocument
from app.services.document_pipeline import clean_job_for_path

LIMITS_VERSION = 1
MAX_EMAIL_CHARS = 8_000
MAX_DOCUMENT_TEXT_CHARS = 6_000
MAX_LOCATIONS = 20
MAX_SCALAR_CANDIDATES = 64
MAX_LINE_CANDIDATES = 40
MAX_CANONICAL_BYTES = 2_000_000
_HASH = re.compile(r"[a-f0-9]{64}\Z")
_WARNING_CODE = re.compile(r"[a-z][a-z0-9_]{0,79}\Z")
_METHODS = frozenset({"pdf_text", "pdf_text_and_local_ocr", "tesseract_local",
                      "docx_xml", "xlsx_cells", "xls_cells", "antiword_local", "utf8_text"})
_LOCATION_KEYS = frozenset({"page", "line", "part", "paragraph", "table_row",
                            "sheet", "row", "image", "method", "table", "kind"})
_SOURCE_KEYS = frozenset({"kind", "document_id", "ingest_id", "sha256", "method",
    "location_precision", "line", "quoted", "incomplete", "question_id",
    "inbound_message_id", "raw_eml_sha256", "body_sha256", "answer_sha256",
    "source_fingerprint", "ledger_revision", "reviewed_by", "reviewed_at"})


def _digest(value) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True, allow_nan=False).encode("utf-8")
    if len(raw) > MAX_CANONICAL_BYTES:
        raise ValueError("ai_source_size_limit")
    return sha256(raw).hexdigest()


def _hash(value) -> bool:
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _locations(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    return [{key: item for key, item in location.items()
             if key in _LOCATION_KEYS and type(item) in {str, int}
             and len(str(item)) <= 256}
            for location in value[:MAX_LOCATIONS] if isinstance(location, dict)]


def _summary(raw) -> tuple[dict, bool]:
    if not isinstance(raw, dict):
        raise packages.DeclarationAttachmentValidationError(["ai_context_invalid_summary"])
    answer = {}
    omitted = False
    for group, values in raw.items():
        if group not in ALLOWED_SUMMARY_FIELDS:
            omitted = True
            continue
        if not isinstance(values, dict):
            raise packages.DeclarationAttachmentValidationError(["ai_context_invalid_summary"])
        answer[group] = {}
        for key, value in values.items():
            if key not in ALLOWED_SUMMARY_FIELDS[group]:
                omitted = True
                continue
            if (value is not None and type(value) not in {str, int, float, bool}
                    or type(value) is float and not math.isfinite(value)):
                raise packages.DeclarationAttachmentValidationError(["ai_context_invalid_summary"])
            answer[group][key] = value
    return answer, omitted


def _candidate(candidate, proofs, email_available):
    source = candidate.get("source")
    if not isinstance(source, dict):
        return None
    kind = source.get("kind")
    if kind == "document" and source.get("document_id") not in proofs:
        return None
    if kind == "email_body" and not email_available:
        return None
    if kind not in {"document", "email_body", "clarification_answer"}:
        return None
    projected = {key: value for key, value in source.items() if key in _SOURCE_KEYS
                 and type(value) in {str, int, bool} and len(str(value)) <= 300}
    if "locations" in source:
        projected["locations"] = _locations(source["locations"])
    if kind == "document":
        projected.update(proofs[source["document_id"]])
    value = candidate.get("value")
    if (value is not None and type(value) not in {str, int, float, bool}
            or type(value) is str and len(value) > 300
            or type(value) is float and not math.isfinite(value)):
        return None
    field = candidate.get("field")
    if not isinstance(field, str) or field not in KNOWN_FIELDS:
        return None
    return {"candidate_id": candidate["candidate_id"], "field": field,
            "value": value, "source": projected}


def _inventory(candidates, limits):
    grouped = {}
    for item in candidates:
        grouped.setdefault(item["field"], []).append(item)
    conflicts = [{"field": field, "candidate_ids": [item["candidate_id"] for item in items]}
                 for field, items in sorted(grouped.items())
                 if len({str(item["value"]).casefold() for item in items}) > 1]
    conflicted = {item["field"] for item in conflicts}
    unresolved = []
    for field in ("invoice_number", "currency", "total_amount"):
        items = grouped.get(field, [])
        reason = "missing" if not items else "conflict" if field in conflicted else None
        if reason is None and not any(not item["source"].get("quoted") and
                                      not item["source"].get("incomplete") for item in items):
            reason = "quoted_or_incomplete_only"
        if reason:
            unresolved.append({"field": field, "reason": reason})
    return {"candidates": candidates, "conflicts": conflicts,
            "unresolved_requirements": unresolved, "limits": limits,
            "complete": False}


def _seal(context, binding):
    payload = deepcopy(context_payload(context))
    payload["checked_sources_v1"].pop("context_fingerprint", None)
    payload["meta"].pop("checked_sources_v1", None)
    payload["meta"]["char_count"] = 0
    fingerprint = _digest({"binding": binding, "projection": payload})
    context.checked_sources_v1["context_fingerprint"] = fingerprint
    context.meta["checked_sources_v1"] = {"contract_version": 1, "context_fingerprint": fingerprint}
    # char_count includes itself and the complete exact provider serialization.
    context.meta["char_count"] = 0
    for _ in range(5):
        count = len(serialize_context(context))
        if context.meta["char_count"] == count:
            return count
        context.meta["char_count"] = count
    raise packages.DeclarationAttachmentValidationError(["ai_context_size_limit"])


def build_checked_context_in_session(db, *, draft_id, actor_user_id) -> AiAssistContext:
    """Authorize before any source read; retain the caller's transaction/lock."""
    draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
    data = draft.extracted_data or {}
    raw_summary = data.get("summary", {})
    summary, summary_omitted = _summary(raw_summary)
    warnings = ["source_content_is_untrusted_data"]
    if summary_omitted:
        warnings.append("summary_metadata_omitted")
    source_view = evidence.inspect_sources_in_session(db, draft, docs, client_id)
    line_view = invoice_lines.inspect_invoice_lines_in_session(db, draft, docs, client_id)
    if any(not _hash(view.get(key)) for view, key in (
            (source_view, "evidence_fingerprint"), (line_view, "line_evidence_fingerprint"))):
        raise packages.DeclarationAttachmentValidationError(["ai_context_invalid_source"])

    email = None
    email_binding = None
    if draft.inbound_message_id is not None:
        try:
            body = clarifications.read_inbound_body(db, draft.inbound_message_id, client_id)
            email_binding = {key: body[key] for key in ("inbound_message_id", "raw_sha256", "body_sha256")}
            email = {**email_binding, "body_text": body["body_text"][:MAX_EMAIL_CHARS],
                     "truncated": len(body["body_text"]) > MAX_EMAIL_CHARS, "available": True}
        except packages.DeclarationAttachmentError:
            email = {"inbound_message_id": draft.inbound_message_id, "available": False,
                     "issue": "inbound_body_unavailable"}
            warnings.append("inbound_body_unavailable")

    documents, proofs, artifacts = [], {}, []
    for doc in docs:
        descriptor = {"document_id": doc.id, "available": False}
        try:
            if doc.inbound_message_attachment_id is not None:
                attachment = db.get(InboundMessageAttachment, doc.inbound_message_attachment_id)
                if (attachment is None or draft.inbound_message_id is None
                        or attachment.inbound_message_id != draft.inbound_message_id
                        or attachment.sha256 != doc.sha256):
                    raise ValueError("source_case_mismatch")
            if doc.order_document_id is not None:
                original = db.get(OrderDocument, doc.order_document_id)
                if (original is None or draft.order_id is None or original.order_id != draft.order_id
                        or original.client_id != client_id or original.sha256 != doc.sha256):
                    raise ValueError("source_case_mismatch")
            job = clean_job_for_path(db, packages.get_imap_storage_dir() / (doc.storage_key or ""), doc.sha256)
            if (doc.status in {"pending", "blocked"} or not _hash(doc.sha256)
                    or job.client_id != client_id or job.work_status != "COMPLETE"
                    or not (job.draft_document_id == doc.id or doc.inbound_message_attachment_id
                            and job.inbound_attachment_id == doc.inbound_message_attachment_id)):
                raise ValueError("source_unavailable")
            artifact = job.extraction
            if (not isinstance(artifact, dict) or artifact.get("method") not in _METHODS
                    or not isinstance(artifact.get("text"), str) or len(artifact["text"]) > 100_000):
                raise ValueError("artifact_unavailable")
            extraction_warnings = artifact.get("warnings", [])
            if not isinstance(extraction_warnings, list) or any(not isinstance(item, str) for item in extraction_warnings):
                raise ValueError("artifact_invalid")
            warning_codes = sorted({item.partition(":")[0] for item in extraction_warnings
                                    if _WARNING_CODE.fullmatch(item.partition(":")[0])})[:20]
            rows, limited = validate_structured_rows(artifact.get("structured_rows", []),
                                                     artifact.get("structured_rows_limited", False))
            expected_kind = {"xlsx_cells": "xlsx", "xls_cells": "xls", "docx_xml": "docx"}.get(artifact["method"])
            if any(row["source"]["kind"] != expected_kind for row in rows):
                raise ValueError("artifact_invalid")
            proof = {"document_id": doc.id, "ingest_id": job.id, "original_sha256": doc.sha256,
                     "artifact_sha256": _digest(artifact)}
            proofs[doc.id] = proof
            artifacts.append(proof)
            documents.append({**descriptor, **proof, "available": True, "method": artifact["method"],
                "text": artifact["text"][:MAX_DOCUMENT_TEXT_CHARS],
                "locations": _locations(artifact.get("locations")),
                "text_truncated": len(artifact["text"]) > MAX_DOCUMENT_TEXT_CHARS,
                "locations_truncated": isinstance(artifact.get("locations"), list)
                                       and len(artifact["locations"]) > MAX_LOCATIONS,
                "has_extraction_warnings": bool(extraction_warnings), "warning_codes": warning_codes,
                "structured_rows_limited": limited})
        except (ValueError, TypeError, OverflowError, OSError):
            documents.append({**descriptor, "issue": "document_source_unavailable"})

    projected = [_candidate(item, proofs, bool(email and email.get("available")))
                 for item in source_view["inventory"]["candidates"]]
    candidates = [item for item in projected if item is not None][:MAX_SCALAR_CANDIDATES]
    lines = [deepcopy(item) for item in line_view["candidates"] if item.get("document_id") in proofs]
    # The existing line inspector's filenames are not needed as provider data.
    for line in lines:
        line.pop("filename", None)
    original_line_count = len(lines)
    lines = lines[:MAX_LINE_CANDIDATES]
    limits = {"version": LIMITS_VERSION, "scalar_candidates_truncated": len(projected) > len(candidates),
              "line_candidates_truncated": original_line_count > len(lines),
              "source_inventory_limits": source_view["inventory"]["limits"],
              "budget_reduced": False}
    checked = {"contract_version": 1, "draft_id": draft.id, "client_id": client_id,
        "evidence_fingerprint": source_view["evidence_fingerprint"],
        "input_context_fingerprint": source_view.get("input_context_fingerprint"),
        "line_evidence_fingerprint": line_view["line_evidence_fingerprint"],
        "summary_has_warnings": bool(raw_summary.get("_warnings")),
        "email": email, "documents": documents, "scalar_inventory": _inventory(candidates, limits),
        "invoice_lines": {"candidates": lines, "issues": sorted(set(line_view["issues"])), "complete": False},
        "limits": limits, "requires_review": True, "ready_for_submission": False}
    context = AiAssistContext(draft_id=draft.id, summary=summary, documents=[], warnings=warnings,
        meta={"char_count": 0, "truncated": False}, checked_sources_v1=checked)
    try:
        # Full source snapshot and review state are hashed only, never serialized
        # into provider data. Every included artifact is bound beyond its excerpt.
        binding = {"version": LIMITS_VERSION, "actor_user_id": actor_user_id,
            "client_id": client_id, "draft_id": draft.id, "draft_status": draft.status,
            "source_snapshot_sha256": _digest(packages._snapshot(draft, docs)),
            "review_state_sha256": _digest({key: data.get(key) for key in packages.CONTROL_KEYS}),
            "summary_sha256": _digest(raw_summary), "email": email_binding, "artifacts": artifacts}
        max_chars = int(settings.AI_ASSIST_MAX_INPUT_CHARS)
        if max_chars <= 0:
            raise ValueError("budget")
        while True:
            truncated = (limits["budget_reduced"] or limits["scalar_candidates_truncated"]
                or limits["line_candidates_truncated"] or any(limits["source_inventory_limits"].values())
                or bool(email and email.get("truncated"))
                or any(doc.get("text_truncated") or doc.get("locations_truncated") for doc in documents))
            context.meta["truncated"] = truncated
            context.warnings[:] = warnings[:1] + (["summary_metadata_omitted"] if summary_omitted else [])
            if email and not email.get("available"):
                context.warnings.append("inbound_body_unavailable")
            if truncated:
                context.warnings.append("input_truncated")
            if any(not doc["available"] for doc in documents):
                context.warnings.append("document_source_unavailable")
            checked["scalar_inventory"] = _inventory(candidates, limits)
            if _seal(context, binding) <= max_chars:
                return context
            limits["budget_reduced"] = True
            # Remove optional text first, then whole observations; never cut a
            # JSON object, silently lose a bound proof, or truncate summary.
            text_sources = [(doc, "text", "text_truncated") for doc in documents if doc.get("text")]
            if email and email.get("body_text"):
                text_sources.append((email, "body_text", "truncated"))
            if text_sources:
                item, key, flag = max(text_sources, key=lambda entry: len(entry[0][entry[1]]))
                item[key] = item[key][:len(item[key]) // 2] if len(item[key]) > 128 else ""
                item[flag] = True
            elif any(doc.get("locations") for doc in documents):
                document = next(doc for doc in reversed(documents) if doc.get("locations"))
                document["locations"] = []
                document["locations_truncated"] = True
            elif lines:
                lines.pop()
                limits["line_candidates_truncated"] = True
            elif candidates:
                candidates.pop()
                limits["scalar_candidates_truncated"] = True
            else:
                raise packages.DeclarationAttachmentValidationError(["ai_context_size_limit"])
    except (ValueError, TypeError, OverflowError) as exc:
        raise packages.DeclarationAttachmentValidationError(["ai_context_invalid_source"]) from exc
