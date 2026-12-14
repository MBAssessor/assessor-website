"""Bounded, read-only inventory of the locally bundled EX rule catalog.

The catalog, validator declarations, and observed diagnostics are distinct
sources of information. None establishes complete official rule coverage.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import math
import re

from app.domain.declarations import attachment_packager as packages


MAX_NODES = 10_000
MAX_TREE_NODES = 10_000
MAX_DEPTH = 128
MAX_RULES = 1_000
MAX_BYTES = 4_000_000
MAX_TEXT = 20_000
_RULE = re.compile(r"[A-Za-z0-9_.-]{1,80}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_STATUSES = frozenset({"required", "optional", "prohibited", "constraint", "pending"})


def _invalid():
    raise packages.DeclarationAttachmentValidationError(["business_rule_inventory_invalid"])


def _text(value, limit=MAX_TEXT, *, nonempty=True):
    return (isinstance(value, str) and len(value) <= limit
            and (not nonempty or bool(value.strip()))
            and not any(0xD800 <= ord(char) <= 0xDFFF for char in value))


def _rule(value):
    return isinstance(value, str) and _RULE.fullmatch(value) is not None


def _rules(value):
    if (not isinstance(value, list) or len(value) > MAX_RULES
            or any(not _rule(rule) for rule in value)
            or len(set(value)) != len(value)):
        _invalid()
    return value


def _bounded(value):
    """Validate plain JSON values before hashing or walking nested input."""
    stack = [(value, 0)]
    nodes = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            _invalid()
        if isinstance(item, dict):
            if any(not _text(key) for key in item):
                _invalid()
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
        elif isinstance(item, str):
            if not _text(item, MAX_BYTES, nonempty=False):
                _invalid()
        elif item is None or type(item) is bool or type(item) is int:
            continue
        elif type(item) is float and math.isfinite(item):
            continue
        else:
            _invalid()
    try:
        if len(packages._json(value).encode("utf-8")) > MAX_BYTES:
            _invalid()
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        _invalid()


def _digest(value):
    try:
        return packages._digest(value)
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        _invalid()


def catalog_fingerprint(spec):
    """Canonical hash of the full bounded local profile (not source proof)."""
    _bounded(spec)
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10" or spec.get("record_type") != "EX":
        _invalid()
    return _digest(spec)


def _source(spec):
    for key in ("version", "volume", "effective_date", "source_url", "deferred_until"):
        if not _text(spec.get(key), 2_000):
            _invalid()
    files = spec.get("source_files")
    if (not isinstance(files, dict) or len(files) > 100
            or any(not _text(name, 300) or not isinstance(sha, str)
                   or _SHA.fullmatch(sha) is None for name, sha in files.items())):
        _invalid()
    return {"kind": "bundled_local_profile", "version": spec["version"],
            "volume": spec["volume"], "effective_date": spec["effective_date"],
            "source_url": spec["source_url"], "deferred_until": spec["deferred_until"],
            "source_files": files, "source_files_status": "declared_hashes_not_independently_verified"}


def _schema_links(tree):
    if not isinstance(tree, dict):
        _invalid()
    links = defaultdict(list)
    paths = set()
    stack = [(tree, 0)]
    nodes = 0
    occurrences = 0
    while stack:
        node, depth = stack.pop()
        nodes += 1
        if nodes > MAX_TREE_NODES or depth > MAX_DEPTH or not isinstance(node, dict):
            _invalid()
        path, label, page = node.get("path"), node.get("label"), node.get("source_page")
        if (not _text(path, 500) or not _text(label, 300)
                or path in paths or (page is not None and (type(page) is not int or page <= 0))):
            _invalid()
        paths.add(path)
        children = node.get("children")
        if not isinstance(children, list):
            _invalid()
        for rule in _rules(node.get("rules")):
            links[rule].append({"path": path, "label": label, "source_page": page})
            occurrences += 1
        stack.extend((child, depth + 1) for child in children)
    if tree.get("path") != "IE515.Declaration":
        _invalid()
    for occurrences_for_rule in links.values():
        occurrences_for_rule.sort(key=lambda link: (link["path"], link["source_page"] or 0))
    return links, occurrences


def _observed(inspection, profile_id):
    if not isinstance(inspection, dict):
        _invalid()
    conditional = inspection.get("conditional_checks")
    if not isinstance(conditional, dict) or conditional.get("profile_id") != profile_id:
        _invalid()
    declared = set(_rules(conditional.get("rules")))
    conditions, issues = inspection.get("field_conditions"), inspection.get("issues")
    if (not isinstance(conditions, list) or len(conditions) > MAX_NODES
            or not isinstance(issues, list) or len(issues) > MAX_NODES
            or type(inspection.get("issue_count")) is not int
            or inspection["issue_count"] != len(issues)):
        _invalid()
    emitted = defaultdict(int)
    pending = defaultdict(int)
    issue_counts = defaultdict(int)
    pending_paths = set()
    unattributed_issues = 0
    for item in conditions:
        if (not isinstance(item, dict) or not isinstance(item.get("status"), str)
                or item["status"] not in _STATUSES):
            _invalid()
        if (not _text(item.get("path"), 500)
                or not _text(item.get("reason"), MAX_TEXT)):
            _invalid()
        rules = _rules(item.get("rules"))
        if item["status"] == "pending":
            pending_paths.add(item["path"])
        for rule in rules:
            emitted[rule] += 1
            if item["status"] == "pending":
                pending[rule] += 1
    declared_pending = conditional.get("pending_fields")
    if (type(declared_pending) is not int or declared_pending != len(pending_paths)):
        _invalid()
    for item in issues:
        if (not isinstance(item, dict) or not _text(item.get("path"), 500)
                or ("message" in item and not _text(item["message"], MAX_TEXT))):
            _invalid()
        rules = _rules(item.get("rules", []))
        if not rules:
            unattributed_issues += 1
        for rule in rules:
            issue_counts[rule] += 1
    return (declared, emitted, pending, issue_counts, len(conditions),
            sum(item["status"] == "pending" for item in conditions),
            len(pending_paths), unattributed_issues)


def build_rule_inventory(spec, inspection):
    """Describe local catalog links and observed checks, without approval claims."""
    profile_sha = catalog_fingerprint(spec)
    _bounded(inspection)
    if (not isinstance(spec.get("rules"), dict) or len(spec["rules"]) > MAX_RULES
            or any(not _rule(rule) or not _text(definition, MAX_TEXT)
                   for rule, definition in spec["rules"].items())):
        _invalid()
    source = _source(spec)
    deferred = set(_rules(spec.get("deferred_rules")))
    links, link_occurrences = _schema_links(spec.get("tree"))
    declared, emitted, pending, issue_counts, condition_total, pending_condition_total, pending_paths, unattributed_issues = _observed(
        inspection, spec["id"])
    definitions = spec["rules"]
    all_rules = set(definitions) | set(links) | declared | set(emitted) | set(issue_counts) | deferred
    if len(all_rules) > MAX_RULES:
        _invalid()
    rows = []
    for rule in sorted(all_rules):
        definition = definitions.get(rule)
        rule_links = links.get(rule, [])
        rows.append({"rule_id": rule, "definition_text": definition,
                     "definition_sha256": hashlib.sha256(definition.encode("utf-8")).hexdigest()
                     if definition is not None else None,
                     "schema_links": rule_links,
                     "source_pages": sorted({link["source_page"] for link in rule_links
                                             if link["source_page"] is not None}),
                     "schema_linked": bool(rule_links), "validator_declared": rule in declared,
                     "emitted_condition_count": emitted.get(rule, 0),
                     "pending_condition_count": pending.get(rule, 0),
                     "issue_occurrence_count": issue_counts.get(rule, 0),
                     "deferred_metadata": rule in deferred})
    observed = set(emitted) | set(issue_counts)
    summary = {"definition_count": len(definitions),
               "schema_link_occurrence_count": link_occurrences,
               "schema_linked_rule_count": len(links),
               "validator_declared_rule_count": len(declared),
               "observed_condition_count": condition_total,
               "pending_condition_count": pending_condition_total,
               "pending_rule_occurrence_count": sum(pending.values()),
               "pending_path_count": pending_paths,
               "issue_occurrence_count": len(inspection["issues"]),
               "unattributed_issue_count": unattributed_issues,
               "union_rule_count": len(all_rules),
               "unmatched": {
                   "definition_without_schema_links": sorted(set(definitions) - set(links)),
                   "schema_links_without_definition": sorted(set(links) - set(definitions)),
                   "schema_links_without_validator_declaration": sorted(set(links) - declared),
                   "validator_declarations_without_schema_links": sorted(declared - set(links)),
                   "observed_without_validator_declaration": sorted(observed - declared)}}
    inventory = {"catalog_version": "1", "scope": "local_derived_ex_catalog",
                 "profile_id": spec["id"], "profile_sha256": profile_sha,
                 "source": source, "official_source_provenance_verified": False,
                 "inventory_exhaustive": False, "business_rules_checked": False,
                 "ready_for_submission": False, "rules": rows, "summary": summary}
    _bounded(inventory)
    return {**inventory, "inventory_sha256": _digest(inventory)}
