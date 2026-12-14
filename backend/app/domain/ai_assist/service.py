from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from app.core.config import settings
from app.db.session import SessionLocal
from app.domain.ai_assist.provider_openai import AiAssistProviderError, generate_suggestions_with_openai
from app.domain.ai_assist.schemas import AiAssistContext, SuggestionResult, ALLOWED_SUMMARY_FIELDS
from app.domain.declarations import attachment_packager as packages
from app.services.audit import log_event_system


class AiAssistError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


_ALLOWED_SUMMARY_FIELDS = ALLOWED_SUMMARY_FIELDS
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_NUMBER_FIELDS = frozenset({"total_amount", "net_weight", "gross_weight", "package_count"})


def _enabled():
    if settings.AI_ASSIST_ENABLED is not True:
        raise AiAssistError("ai_assist_not_enabled")


def _fingerprint(context):
    proof = context.meta.get("checked_sources_v1") if isinstance(context.meta, dict) else None
    fingerprint = proof.get("context_fingerprint") if isinstance(proof, dict) else None
    if not isinstance(fingerprint, str) or _SHA.fullmatch(fingerprint) is None:
        raise AiAssistError("ai_context_fingerprint_invalid")
    return fingerprint


def _checked(db, draft_id, actor_user_id):
    from app.domain.ai_assist.checked_sources import build_checked_context_in_session
    # Refresh before every permission/source check, including after provider work.
    db.expire_all()
    context = build_checked_context_in_session(db, draft_id=draft_id, actor_user_id=actor_user_id)
    if context.draft_id != draft_id:
        raise AiAssistError("ai_context_identity_invalid")
    _fingerprint(context)
    return context


def build_ai_context(draft_id: int, *, actor_user_id: int) -> AiAssistContext:
    with SessionLocal() as db:
        return _checked(db, draft_id, actor_user_id)


def _valid_scalar(field, value):
    # Null means no suggestion. It never clears an existing reviewed value.
    if value is None:
        return True
    if not isinstance(value, str) or not value.strip() or len(value) > 300:
        return False
    if any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        return False
    if field in _NUMBER_FIELDS:
        if len(value) > 32 or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is None:
            return False
        whole, _, fraction = value.partition(".")
        if len(whole) > 16 or len(fraction) > (2 if field == "total_amount" else 3):
            return False
        try:
            number = Decimal(value)
            return number.is_finite() and number >= 0 and (field != "package_count" or number == number.to_integral_value())
        except InvalidOperation:
            return False
    if field in {"currency", "incoterm"}:
        return re.fullmatch(r"[A-Z]{3}", value) is not None
    if field == "invoice_date":
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
            return False
        try:
            date.fromisoformat(value)
        except ValueError:
            return False
    return True


def validate_suggestion_patch(patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        return {"ok": False, "errors": ["invalid_patch_type"]}
    errors = []
    if len(patch) > len(_ALLOWED_SUMMARY_FIELDS):
        return {"ok": False, "errors": ["invalid_patch_size"]}
    for section, fields in patch.items():
        if not isinstance(section, str) or section not in _ALLOWED_SUMMARY_FIELDS:
            errors.append("forbidden_summary_section")
            continue
        if not isinstance(fields, dict) or len(fields) > len(_ALLOWED_SUMMARY_FIELDS[section]):
            errors.append("invalid_summary_section")
            continue
        for field, value in fields.items():
            if not isinstance(field, str) or field not in _ALLOWED_SUMMARY_FIELDS[section]:
                errors.append("forbidden_summary_field")
            elif not _valid_scalar(field, value):
                errors.append("invalid_summary_value:" + field)
    return {"ok": not errors, "errors": sorted(set(errors))}


def _patch(patch):
    if not validate_suggestion_patch(patch)["ok"]:
        raise AiAssistError("ai_summary_patch_invalid")
    return {section: {field: value for field, value in fields.items() if value is not None}
            for section, fields in patch.items() if any(value is not None for value in fields.values())}


def _warnings(values):
    if (not isinstance(values, list) or len(values) > 100 or
            any(not isinstance(v, str) or len(v) > 500 or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in v)
                for v in values)):
        raise AiAssistError("ai_provider_invalid_response")
    return list(dict.fromkeys(values))


def generate_suggestions(context: AiAssistContext) -> SuggestionResult:
    _enabled()
    _fingerprint(context)
    if not settings.OPENAI_API_KEY:
        return SuggestionResult(context.draft_id, {}, [], "ai_not_configured",
                                list(dict.fromkeys([*context.warnings, "ai_not_configured"])))
    try:
        result = generate_suggestions_with_openai(context)
    except AiAssistProviderError:
        # Provider details/content are never returned or audited as error text.
        return SuggestionResult(context.draft_id, {}, [], "ai_provider_unavailable",
                                list(dict.fromkeys([*context.warnings, "ai_provider_unavailable"])))
    if (not isinstance(result, SuggestionResult) or result.draft_id != context.draft_id or
            result.suggested_doc_code_overrides != [] or not isinstance(result.notes, str) or len(result.notes) > 2000 or
            any(0xD800 <= ord(c) <= 0xDFFF for c in result.notes)):
        raise AiAssistError("ai_provider_invalid_response")
    suggestions = _patch(result.suggested_summary_patch)
    return SuggestionResult(context.draft_id, suggestions, [], result.notes,
                            _warnings([*_warnings(context.warnings), *_warnings(result.warnings)]))


def generate_checked_suggestions(draft_id: int, *, actor_user_id: int) -> dict:
    _enabled()
    context = build_ai_context(draft_id, actor_user_id=actor_user_id)
    fingerprint = _fingerprint(context)
    result = generate_suggestions(context)
    # Do not hold a DB lock across provider execution; verify again afterwards.
    latest = build_ai_context(draft_id, actor_user_id=actor_user_id)
    if _fingerprint(latest) != fingerprint:
        raise packages.DeclarationAttachmentConflictError("ai_context_stale")
    return {"draft_id": draft_id, "suggested_summary_patch": result.suggested_summary_patch,
            "suggested_doc_code_overrides": [], "notes": result.notes, "warnings": result.warnings,
            "context_fingerprint": fingerprint, "requires_review": True,
            "ready_for_submission": False, "handoff_available": False}


def apply_ai_summary_patch(draft_id: int, *, actor_user_id: int, summary_patch: dict,
                           expected_context_fingerprint: str, reviewed: bool) -> dict:
    _enabled()
    if type(reviewed) is not bool or reviewed is not True:
        raise AiAssistError("ai_explicit_review_required")
    if not isinstance(expected_context_fingerprint, str) or _SHA.fullmatch(expected_context_fingerprint) is None:
        raise AiAssistError("ai_context_fingerprint_invalid")
    patch = _patch(summary_patch)
    with SessionLocal() as db:
        try:
            context = _checked(db, draft_id, actor_user_id)
            if _fingerprint(context) != expected_context_fingerprint:
                raise packages.DeclarationAttachmentConflictError("ai_context_stale")
            draft, _, client_id = packages._context(db, draft_id, actor_user_id)
            data = deepcopy(draft.extracted_data)
            summary = data.get("summary", {})
            if not isinstance(summary, dict):
                raise AiAssistError("ai_context_invalid_summary")
            merged = deepcopy(summary)
            for section, fields in patch.items():
                previous = merged.get(section, {})
                if not isinstance(previous, dict):
                    raise AiAssistError("ai_context_invalid_summary")
                merged[section] = {**previous, **fields}
            changed = merged != summary
            if changed:
                data["summary"] = merged
                draft.extracted_data = data
                # The audit is the sole commit, including the business mutation.
                log_event_system(db, "ai_suggestions_applied", client_id=client_id, user_id=actor_user_id,
                                 meta_dict={"draft_id": draft_id, "context_fingerprint": expected_context_fingerprint,
                                            "patch_sha256": packages._digest(patch),
                                            "keys_applied": sorted(section + "." + field for section, fields in patch.items() for field in fields),
                                            "reviewed": True, "scope": "draft_summary_only"})
            return {"ok": True, "changed": changed, "requires_review": True,
                    "ready_for_submission": False, "handoff_available": False}
        except Exception:
            db.rollback()
            raise
