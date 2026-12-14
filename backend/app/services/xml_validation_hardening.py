from __future__ import annotations

import re
from typing import Any


_SCHEMA_MARKERS = (
    "xsd",
    "schema",
    "cvc-",
    "invalid according to",
    "not valid",
    "facet",
    "datatype",
    "element",
    "attribute",
)
_MISSING_MARKERS = (
    "missing",
    "required",
    "mandatory",
    "must be provided",
    "is required",
    "cannot be empty",
    "no_items",
)
_CVC_CODE_RE = re.compile(r"\b(cvc-[a-z0-9._-]+)\b", flags=re.IGNORECASE)
_BR_CODE_RE = re.compile(r"\b(BR_[A-Z0-9._-]+)\b", flags=re.IGNORECASE)
_PATH_PATTERNS = (
    re.compile(r"(/(?:IE\d{3}[A-Z]?|CC\d{3}[A-Z]?)(?:/[A-Za-z0-9_.:-]+)+)"),
    re.compile(r"\b((?:IE\d{3}[A-Z]?|CC\d{3}[A-Z]?)(?:/[A-Za-z0-9_.:-]+)+)\b"),
    re.compile(r"((?:/[A-Za-z_][A-Za-z0-9_.:-]*)(?:/[A-Za-z_][A-Za-z0-9_.:-]*)+)"),
)


def _normalize_severity(value: Any, *, message: str) -> str:
    raw = (str(value or "")).strip().lower()
    if raw in {"warn", "warning"}:
        return "warning"
    if "warning" in message.lower() or "warn" in message.lower():
        return "warning"
    return "error"


def _extract_code(*, value: Any, message: str) -> str | None:
    if value is not None and str(value).strip():
        return str(value).strip()

    cvc_match = _CVC_CODE_RE.search(message or "")
    if cvc_match:
        return cvc_match.group(1).upper()

    br_match = _BR_CODE_RE.search(message or "")
    if br_match:
        return br_match.group(1).upper()

    return None


def _extract_path(*, value: Any, message: str, item: dict[str, Any]) -> str | None:
    if value is not None and str(value).strip():
        return str(value).strip()

    xpath = item.get("xpath")
    if xpath is not None and str(xpath).strip():
        return str(xpath).strip()

    json_path = item.get("json_path")
    if json_path is not None and str(json_path).strip():
        return str(json_path).strip()

    text = message or ""
    for pattern in _PATH_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        extracted = match.group(1).strip()
        if extracted.startswith("/"):
            return extracted
        return f"/{extracted}"
    return None


def _normalize_category(*, message: str, code: str | None, path: str | None) -> str:
    text = " ".join(
        [
            (message or "").lower(),
            (code or "").lower(),
            (path or "").lower(),
        ]
    )

    # Keep schema above missing: XSD violations often include required/missing words.
    if any(marker in text for marker in _SCHEMA_MARKERS):
        return "schema"
    if any(marker in text for marker in _MISSING_MARKERS):
        return "missing"
    if "expected" in text and "found" in text:
        return "missing"
    return "business"


def normalize_validation_results(raw_validation: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw_validation if isinstance(raw_validation, dict) else {}
    raw_items = raw.get("errors")
    if not isinstance(raw_items, list):
        raw_items = []

    items: list[dict[str, Any]] = []
    for item in raw_items:
        if isinstance(item, dict):
            message = str(item.get("message") or "").strip() or "Validation issue"
            code = _extract_code(value=item.get("code"), message=message)
            path = _extract_path(value=item.get("path"), message=message, item=item)
            severity = _normalize_severity(item.get("severity"), message=message)
        else:
            message = str(item).strip() or "Validation issue"
            code = _extract_code(value=None, message=message)
            path = _extract_path(value=None, message=message, item={})
            severity = _normalize_severity(None, message=message)
        category = _normalize_category(message=message, code=code, path=path)
        items.append(
            {
                "severity": severity,
                "category": category,
                "code": code,
                "path": path,
                "message": message,
            }
        )

    errors = [it for it in items if it["severity"] == "error"]
    warnings = [it for it in items if it["severity"] == "warning"]
    summary = {
        "errors": len(errors),
        "warnings": len(warnings),
        "schema_errors": len([it for it in errors if it["category"] == "schema"]),
        "business_errors": len([it for it in errors if it["category"] == "business"]),
        "missing_field_errors": len([it for it in errors if it["category"] == "missing"]),
    }

    ok = bool(raw.get("ok")) if "ok" in raw else summary["errors"] == 0
    ok = ok and summary["errors"] == 0

    return {
        "ok": ok,
        "summary": summary,
        "items": items,
        "raw": {
            "ok": bool(raw.get("ok")) if "ok" in raw else ok,
            "errors_count": len(raw_items),
        },
    }
