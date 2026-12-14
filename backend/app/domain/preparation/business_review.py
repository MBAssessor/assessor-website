"""Read-only inventory for a current frozen declaration's unfinished business review.

This report records what still needs assessment. It never records a decision or
turns a review artifact into permission to hand off or submit a declaration.
"""
from __future__ import annotations

import re

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import review_artifact
from app.domain.preparation.rule_inventory import build_rule_inventory
from app.domain.preparation.scope_inventory import ScopeInventoryError, build_scope_inventory
from app.services.customs_forms import profile
from app.services.ie515_export import PROFILE


MAX_CONDITIONS = 1000
MAX_GAPS = 1000
MAX_COVERAGE_NOTES = 100
MAX_INVENTORY_BYTES = 4_000_000
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_RULE = re.compile(r"[A-Za-z0-9_.-]{1,80}\Z")
_KNOWN_ARTIFACT_BLOCKERS = frozenset({
    "business_rule_coverage_incomplete", "clarifications_require_review",
    "declaration_profile_issues", "declaration_classifiers_unavailable",
    "declaration_conditions_pending",
    "mass_sources_require_review",
})
_CONDITION_STATUSES = frozenset({"required", "optional", "prohibited", "constraint", "pending"})


def _invalid():
    raise packages.DeclarationAttachmentValidationError(["business_review_inventory_invalid"])


def _sha(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _text(value, limit, *, allow_empty=False):
    return (isinstance(value, str) and len(value) <= limit
            and (allow_empty or bool(value.strip()))
            and all(ord(char) >= 32 for char in value))


def _safe_digest(value):
    try:
        return packages._digest(value)
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        _invalid()


def _inventory(artifact, draft_id):
    if not isinstance(artifact, dict):
        _invalid()
    binding = artifact.get("binding")
    inspection = artifact.get("profile_inspection")
    if (not isinstance(binding, dict) or not isinstance(inspection, dict)
            or not _sha(artifact.get("binding_fingerprint"))
            or not _sha(artifact.get("xml_sha256"))
            or _safe_digest(binding) != artifact["binding_fingerprint"]
            or binding.get("profile_inspection_sha256") != _safe_digest(inspection)
            or type(artifact.get("draft_id")) is not int or artifact["draft_id"] != draft_id
            or type(binding.get("record_id")) is not int or binding["record_id"] <= 0
            or type(binding.get("dataset_id")) is not int or binding["dataset_id"] <= 0):
        _invalid()

    conditions = inspection.get("field_conditions")
    conditional = inspection.get("conditional_checks")
    classifiers = inspection.get("classifier_checks")
    issues = inspection.get("issues")
    blockers = artifact.get("blockers")
    if (not isinstance(conditions, list) or len(conditions) > MAX_CONDITIONS
            or not isinstance(conditional, dict) or not isinstance(classifiers, dict)
            or not isinstance(issues, list) or type(inspection.get("issue_count")) is not int
            or inspection["issue_count"] != len(issues)
            or not isinstance(blockers, list) or len(blockers) > 100
            or any(not _text(value, 80) for value in blockers)):
        _invalid()
    pending_fields = conditional.get("pending_fields")
    if type(pending_fields) is not int or pending_fields < 0:
        _invalid()
    rules_inventory = conditional.get("rules")
    notes = conditional.get("notes", [])
    unavailable = classifiers.get("unavailable_lists")
    if (not isinstance(rules_inventory, list) or len(rules_inventory) > 1000
            or any(not isinstance(rule, str) or _RULE.fullmatch(rule) is None
                   for rule in rules_inventory)
            or not isinstance(notes, list) or len(notes) > MAX_COVERAGE_NOTES
            or any(not _text(note, 2000) for note in notes)
            or not isinstance(unavailable, list) or len(unavailable) > MAX_GAPS
            or any(not isinstance(name, str) or _RULE.fullmatch(name) is None
                   for name in unavailable)
            or not _text(conditional.get("profile_id"), 80)):
        _invalid()

    gaps = []
    seen_items = set()
    pending_paths = set()
    for item in conditions:
        if (not isinstance(item, dict) or not isinstance(item.get("status"), str)
                or item["status"] not in _CONDITION_STATUSES):
            _invalid()
        path, reason, rules = item.get("path"), item.get("reason"), item.get("rules")
        label, source_pages = item.get("label"), item.get("source_pages")
        if (not _text(path, 500) or not _text(reason, 2000)
                or not _text(label, 300)
                or not isinstance(source_pages, list) or len(source_pages) > 20
                or any(type(page) is not int or page <= 0 for page in source_pages)
                or not isinstance(rules, list) or not 1 <= len(rules) <= 20
                or any(not isinstance(rule, str) or _RULE.fullmatch(rule) is None
                       for rule in rules)):
            _invalid()
        if item["status"] != "pending":
            continue
        pending_paths.add(path)
        item_sha = _safe_digest(item)
        if item_sha in seen_items:
            continue
        seen_items.add(item_sha)
        descriptor = {"kind": "pending_condition", "path": path,
                      "rules": rules, "reason": reason, "label": label,
                      "source_pages": source_pages, "item_sha256": item_sha}
        gaps.append({"gap_id": _safe_digest(descriptor), **descriptor,
                     "rule": rules[0] if len(rules) == 1 else ", ".join(rules)})
    if pending_fields != len(pending_paths):
        _invalid()
    for name in sorted(set(unavailable)):
        descriptor = {"kind": "classifier_unavailable", "classifier_list": name}
        gaps.append({"gap_id": _safe_digest(descriptor), "kind": "classifier_unavailable",
                     "classifier_list": name, "path": None, "rule": None, "rules": [],
                     "reason": "Vietinio žinyno patikra neprieinama.",
                     "item_sha256": _safe_digest(descriptor)})
    if len(gaps) > MAX_GAPS:
        _invalid()
    gaps.sort(key=lambda gap: (gap["kind"], gap["path"] or "", gap["rule"] or "", gap["gap_id"]))

    open_clarifications = binding.get("open_clarifications")
    if type(open_clarifications) is not int or open_clarifications < 0:
        _invalid()
    hard_blockers = {"business_rule_coverage_incomplete"}
    if inspection["issue_count"]:
        hard_blockers.add("declaration_profile_issues")
    if open_clarifications:
        hard_blockers.add("clarifications_require_review")
    if unavailable:
        hard_blockers.add("declaration_classifiers_unavailable")
    if pending_paths:
        hard_blockers.add("declaration_conditions_pending")
    if set(blockers) - _KNOWN_ARTIFACT_BLOCKERS:
        hard_blockers.add("review_artifact_unknown_blockers")
    hard_blockers.update(set(blockers) & _KNOWN_ARTIFACT_BLOCKERS)
    coverage = {"profile_id": conditional["profile_id"], "complete": False,
                "rule_count": len(rules_inventory), "notes": notes,
                "obligation": "complete_business_rule_coverage",
                "scope": "known_frozen_business_review_gaps", "inventory_exhaustive": False}
    rule_inventory = build_rule_inventory(profile(PROFILE), inspection)
    if (binding.get("business_rule_catalog_version") != "1"
            or binding.get("business_rule_catalog_sha256") != rule_inventory["profile_sha256"]):
        raise packages.DeclarationAttachmentConflictError("business_rule_catalog_changed")
    try:
        scope_inventory = build_scope_inventory()
    except ScopeInventoryError:
        _invalid()
    inventory = {"gaps": gaps, "coverage": coverage, "rule_inventory": rule_inventory,
                 "scope_inventory": scope_inventory,
                 "issue_count": inspection["issue_count"],
                 "open_clarifications": open_clarifications,
                 "hard_blockers": sorted(hard_blockers)}
    try:
        if len(packages._json(inventory).encode("utf-8")) > MAX_INVENTORY_BYTES:
            _invalid()
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise packages.DeclarationAttachmentValidationError(["business_review_inventory_invalid"]) from exc
    inventory_sha = _safe_digest(inventory)
    return {"contract_version": "1", "scope": "known_frozen_business_review_gaps",
            "inventory_exhaustive": False, "draft_id": draft_id,
            "record_id": binding["record_id"], "dataset_id": binding["dataset_id"],
            "binding_fingerprint": artifact["binding_fingerprint"],
            "xml_sha256": artifact["xml_sha256"],
            "inventory_sha256": inventory_sha,
            "fingerprint": _safe_digest({"binding_fingerprint": artifact["binding_fingerprint"],
                                         "xml_sha256": artifact["xml_sha256"],
                                         "inventory_sha256": inventory_sha}),
            **inventory, "complete": False, "changed": False,
            "business_rules_checked": False, "ready_for_submission": False,
            "handoff": False, "handoff_available": False}


def inspect_business_review(draft_id: int, actor_id: int) -> dict:
    """Read the same current tenant-scoped frozen artifact as its GET endpoint."""
    with packages.SessionLocal() as db:
        artifact = review_artifact._read(db, draft_id, actor_id)
        return _inventory(artifact, draft_id)
