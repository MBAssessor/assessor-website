"""Pure, read-only projection of registered gap assessments and approval prerequisites.

The inputs must be the current business-review inventory and the assessment
response produced after current receipt verification. A positive assessment is
only a recorded human assertion; it never closes a hard blocker or proves the
case's complete set of applicable obligations.
"""
from __future__ import annotations

import re

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import business_assessments as assessments
from app.domain.preparation import business_review


CONTRACT_VERSION = "1"
SCOPE = "final_preparation_prerequisites"
STATE = "read_only_approval_prerequisites"
MAX_REPORT_BYTES = 5_000_000
MAX_RESPONSE_BYTES = 1_500_000
PREREQUISITES = ["authoritative_obligation_inventory_required",
                 "case_applicability_review_required"]
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_REPORT_KEYS = frozenset({
    "contract_version", "scope", "inventory_exhaustive", "draft_id",
    "record_id", "dataset_id", "binding_fingerprint", "xml_sha256",
    "inventory_sha256", "fingerprint", "gaps", "coverage",
    "rule_inventory", "scope_inventory", "issue_count",
    "open_clarifications", "hard_blockers", "complete", "changed",
    "business_rules_checked", "ready_for_submission", "handoff",
    "handoff_available",
})
_RESPONSE_KEYS = frozenset({
    "scope", "draft_id", "record_id", "dataset_id", "binding_fingerprint",
    "report_fingerprint", "hard_blockers", "can_record_assessment",
    "items", "changed", "replayed", "business_rules_checked",
    "ready_for_submission", "handoff", "handoff_available",
})
_PENDING_KEYS = frozenset({
    "gap_id", "kind", "path", "rules", "reason", "label",
    "source_pages", "item_sha256", "rule",
})
_CLASSIFIER_KEYS = frozenset({
    "gap_id", "kind", "classifier_list", "path", "rule", "rules",
    "reason", "item_sha256",
})


def _invalid():
    raise packages.DeclarationAttachmentValidationError(["approval_gate_projection_invalid"])


def _sha(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def _positive(value):
    return type(value) is int and value > 0


def _digest(value):
    try:
        return packages._digest(value)
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        _invalid()


def _bounded(value, maximum):
    try:
        if len(packages._json(value).encode("utf-8")) > maximum:
            _invalid()
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        _invalid()


def _valid_gap(gap):
    if not isinstance(gap, dict) or not _sha(gap.get("gap_id")) or not _sha(gap.get("item_sha256")):
        return False
    if gap.get("kind") == "pending_condition":
        if set(gap) != _PENDING_KEYS:
            return False
        rules = gap["rules"]
        if (not isinstance(rules, list) or not 1 <= len(rules) <= 20
                or any(not isinstance(rule, str) or business_review._RULE.fullmatch(rule) is None
                       for rule in rules)
                or gap["rule"] != (rules[0] if len(rules) == 1 else ", ".join(rules))
                or not business_review._text(gap["path"], 500)
                or not business_review._text(gap["reason"], 2000)
                or not business_review._text(gap["label"], 300)
                or not isinstance(gap["source_pages"], list)
                or len(gap["source_pages"]) > 20
                or any(not _positive(page) for page in gap["source_pages"])):
            return False
        descriptor = {key: gap[key] for key in (
            "kind", "path", "rules", "reason", "label", "source_pages", "item_sha256")}
        return gap["gap_id"] == _digest(descriptor)
    if gap.get("kind") == "classifier_unavailable":
        if (set(gap) != _CLASSIFIER_KEYS or gap["path"] is not None
                or gap["rule"] is not None or gap["rules"] != []
                or not isinstance(gap["classifier_list"], str)
                or business_review._RULE.fullmatch(gap["classifier_list"]) is None
                or gap["reason"] != "Vietinio žinyno patikra neprieinama."):
            return False
        descriptor = {"kind": "classifier_unavailable",
                      "classifier_list": gap["classifier_list"]}
        digest = _digest(descriptor)
        return gap["gap_id"] == digest and gap["item_sha256"] == digest
    return False


def _validate_report(report):
    if not isinstance(report, dict) or set(report) != _REPORT_KEYS:
        _invalid()
    _bounded(report, MAX_REPORT_BYTES)
    if (report["contract_version"] != "1"
            or report["scope"] != "known_frozen_business_review_gaps"
            or any(not _positive(report[key]) for key in ("draft_id", "record_id", "dataset_id"))
            or any(not _sha(report[key]) for key in (
                "binding_fingerprint", "xml_sha256", "inventory_sha256", "fingerprint"))
            or any(report[key] is not False for key in (
                "inventory_exhaustive", "complete", "changed", "business_rules_checked",
                "ready_for_submission", "handoff", "handoff_available"))
            or type(report["issue_count"]) is not int or report["issue_count"] < 0
            or type(report["open_clarifications"]) is not int
            or report["open_clarifications"] < 0
            or not isinstance(report["gaps"], list)
            or len(report["gaps"]) > business_review.MAX_GAPS
            or not isinstance(report["hard_blockers"], list)
            or len(report["hard_blockers"]) > 100
            or any(not business_review._text(code, 80) for code in report["hard_blockers"])
            or report["hard_blockers"] != sorted(set(report["hard_blockers"]))
            or not isinstance(report["coverage"], dict)
            or report["coverage"].get("complete") is not False
            or report["coverage"].get("inventory_exhaustive") is not False
            or not isinstance(report["scope_inventory"], dict)
            or report["scope_inventory"].get("inventory_exhaustive") is not False
            or report["scope_inventory"].get("case_applicability_assessed") is not False
            or not isinstance(report["rule_inventory"], dict)):
        _invalid()
    gaps = report["gaps"]
    if (any(not _valid_gap(gap) for gap in gaps)
            or len({gap["gap_id"] for gap in gaps}) != len(gaps)
            or gaps != sorted(gaps, key=lambda gap: (
                gap["kind"], gap["path"] or "", gap["rule"] or "", gap["gap_id"]))):
        _invalid()
    inventory = {key: report[key] for key in (
        "gaps", "coverage", "rule_inventory", "scope_inventory", "issue_count",
        "open_clarifications", "hard_blockers")}
    if (report["inventory_sha256"] != _digest(inventory)
            or report["fingerprint"] != _digest({
                "binding_fingerprint": report["binding_fingerprint"],
                "xml_sha256": report["xml_sha256"],
                "inventory_sha256": report["inventory_sha256"]})):
        _invalid()


def _validate_response(report, response):
    if not isinstance(response, dict) or set(response) != _RESPONSE_KEYS:
        _invalid()
    _bounded(response, MAX_RESPONSE_BYTES)
    if (response["scope"] != assessments.SCOPE
            or any(type(response[key]) is not int or response[key] != report[key]
                   for key in ("draft_id", "record_id", "dataset_id"))
            or response["binding_fingerprint"] != report["binding_fingerprint"]
            or response["report_fingerprint"] != report["fingerprint"]
            or _digest(response["hard_blockers"]) != _digest(report["hard_blockers"])
            or any(type(response[key]) is not bool for key in (
                "can_record_assessment", "changed", "replayed", "business_rules_checked",
                "ready_for_submission", "handoff", "handoff_available"))
            or response["changed"] and response["replayed"]
            or any(response[key] is not False for key in (
                "business_rules_checked", "ready_for_submission", "handoff",
                "handoff_available"))
            or not isinstance(response["items"], list)
            or len(response["items"]) > assessments.MAX_ITEMS
            or response["can_record_assessment"] is not (
                len(response["items"]) < assessments.MAX_ITEMS)):
        _invalid()
    current_gaps = {gap["gap_id"]: gap for gap in report["gaps"]}
    latest, seen = {}, set()
    client_id = None
    current = {}
    for wrapper in response["items"]:
        if not isinstance(wrapper, dict) or set(wrapper) != {"receipt", "state"}:
            _invalid()
        item, state = wrapper["receipt"], wrapper["state"]
        if not isinstance(item, dict):
            _invalid()
        if client_id is None:
            client_id = item.get("client_id")
        if (not _positive(client_id) or item.get("client_id") != client_id
                or not assessments._valid_receipt(item, report["draft_id"], client_id)
                or item["request_id"] in seen):
            _invalid()
        seen.add(item["request_id"])
        key = (item["binding_fingerprint"], item["gap_id"])
        if item["request"]["supersedes_request_id"] != latest.get(key):
            _invalid()
        latest[key] = item["request_id"]
    for wrapper in response["items"]:
        item = wrapper["receipt"]
        gap = current_gaps.get(item["gap_id"])
        matches = (item["binding_fingerprint"] == report["binding_fingerprint"]
                   and item["report_fingerprint"] == report["fingerprint"]
                   and gap is not None)
        expected = ("stale" if not matches else "current" if
                    latest[(item["binding_fingerprint"], item["gap_id"])] == item["request_id"]
                    else "superseded")
        if wrapper["state"] != expected:
            _invalid()
        if matches:
            if (item["record_id"] != report["record_id"]
                    or item["dataset_id"] != report["dataset_id"]
                    or item["gap_item_sha256"] != gap["item_sha256"]
                    or item["gap_kind"] != gap["kind"]
                    or _digest(item["gap_rules"]) != _digest(gap["rules"])):
                _invalid()
            if expected == "current":
                if item["gap_id"] in current:
                    _invalid()
                current[item["gap_id"]] = item
    return current


def project_approval_prerequisites(report: dict, assessments_response: dict) -> dict:
    """Summarize current registered assertions without granting approval.

    The caller must first produce the report with ``business_review._inventory``
    and the response with ``business_assessments._response`` after
    ``_verify_current_receipts``. This function performs no source reads or
    independent authorization and is never a substitute for those checks.
    """
    _validate_report(report)
    current = _validate_response(report, assessments_response)
    counts = {"total": len(report["gaps"]), "registered_positive": 0,
              "failed": 0, "unresolved": 0, "unassessed": 0}
    rows = []
    for gap in report["gaps"]:
        item = current.get(gap["gap_id"])
        result = item["request"]["result"] if item is not None else None
        state = ("registered_positive" if result in assessments._POSITIVE else
                 "failed" if result == "failed" else
                 "unresolved" if result == "unresolved" else "unassessed")
        counts[state] += 1
        rows.append({"gap_id": gap["gap_id"], "kind": gap["kind"],
                     "assessment_state": state,
                     "request_id": item["request_id"] if item is not None else None})
    ledger_sha = _digest(assessments_response["items"])
    projection = {
        "contract_version": CONTRACT_VERSION, "scope": SCOPE, "state": STATE,
        "draft_id": report["draft_id"], "record_id": report["record_id"],
        "dataset_id": report["dataset_id"],
        "binding_fingerprint": report["binding_fingerprint"],
        "report_fingerprint": report["fingerprint"],
        "report_sha256": _digest(report),
        "assessment_ledger_revision": len(assessments_response["items"]),
        "assessment_ledger_sha256": ledger_sha,
        "counts": counts, "gaps": rows,
        "hard_blockers": list(report["hard_blockers"]),
        "prerequisites": list(PREREQUISITES),
        "can_approve": False, "approved": False, "complete": False,
        "business_rules_checked": False, "ready_for_submission": False,
        "handoff": False, "handoff_available": False,
    }
    return {**projection, "fingerprint": _digest(projection)}
