"""Frozen IE515 R587 context, without an external uniqueness decision.

The saved record supplies LRN; the chosen sender role supplies the XML sender
path. Neither a local Records query nor an EX form ID can establish whether
that sender/LRN/declaration-type combination exists in customs systems.
"""

from copy import deepcopy
import hashlib
import re
import unicodedata

from app.domain.declarations import attachment_packager as packages
from app.services.ie515_export import PROFILE, SENDER_PATHS


RULE = "R587LT"
RULE_SHA256 = "38e695097f2672cfe93eb9ccd68afee102238b137bcab5a93f9f22efa45fbe09"
LRN_PATH = "Declaration/lrn[1]"
_SENDER_PATHS = {
    "declarant": "/IE515/Declaration/Declarant/identificationNumber",
    "representative": "/IE515/Declaration/Representative/identificationNumber",
}
_LRN_FACETS = {"base": "string", "maxLength": "22", "pattern": [r"[0-9A-Za-z_:/\-\.\\]{1,}"]}
_ID_FACETS = {"base": "string", "maxLength": "17", "pattern": [r"[A-Z]{2}[!-~]{1,15}"]}
_REASON = ("R587LT LRN, pasirinkto siuntėjo identifikavimo numerio ir tikro deklaracijos tipo "
           "unikalumas išorinėje muitinės sistemoje nepatikrintas; vietinis įrašas jo neįrodo.")
_MAX_INSPECTION_BYTES = 4_000_000
_MAX_NODES = 20_000
_MAX_DEPTH = 64


def _invalid():
    raise packages.DeclarationAttachmentValidationError(["uniqueness_context_invalid"])


def _one(parent, tag):
    if not isinstance(parent, dict) or not isinstance(parent.get("children"), list):
        return None
    matches = [child for child in parent["children"]
               if isinstance(child, dict) and child.get("tag") == tag]
    return matches[0] if len(matches) == 1 else None


def _schema(spec):
    if (not isinstance(spec, dict) or spec.get("id") != PROFILE
            or spec.get("record_type") != "EX" or SENDER_PATHS != _SENDER_PATHS):
        _invalid()
    definitions = spec.get("rules")
    definition = definitions.get(RULE) if isinstance(definitions, dict) else None
    if not isinstance(definition, str):
        _invalid()
    try:
        definition_sha = hashlib.sha256(definition.encode("utf-8")).hexdigest()
    except UnicodeError:
        _invalid()
    if definition_sha != RULE_SHA256:
        _invalid()
    root = spec.get("tree")
    lrn, kind = _one(root, "lrn"), _one(root, "declarationType")
    declarant, representative = _one(root, "Declarant"), _one(root, "Representative")
    declarant_id = _one(declarant, "identificationNumber")
    representative_id = _one(representative, "identificationNumber")
    expected = (
        (root, "IE515.Declaration", 1, 1, False, [], 124, None, None, None),
        (lrn, "IE515.Declaration.lrn", 1, 1, True, [RULE], 124,
         "12 09 000 000", None, _LRN_FACETS),
        (kind, "IE515.Declaration.declarationType", 1, 1, False, ["R971LT"], 124,
         "11 01 000 000", "426COM", {"base": "string", "maxLength": "5"}),
        (declarant, "IE515.Declaration.Declarant", 1, 1, False, [], 126,
         None, None, None),
        (declarant_id, "IE515.Declaration.Declarant.identificationNumber", 1, 1,
         False, ["R590LT"], 127, "13 05 017 000", None, _ID_FACETS),
        (representative, "IE515.Declaration.Representative", 0, 1, False, [], 128,
         None, None, None),
        (representative_id, "IE515.Declaration.Representative.identificationNumber",
         1, 1, False, ["R590LT", "R675LT", "R706LT"], 128,
         "13 06 017 000", None, _ID_FACETS),
    )
    for node, path, minimum, maximum, system, rules, page, de, codelist, facets in expected:
        if (not isinstance(node, dict) or node.get("path") != path
                or type(node.get("min")) is not int or node["min"] != minimum
                or type(node.get("max")) is not int or node["max"] != maximum
                or node.get("system") is not system or node.get("rules") != rules
                or type(node.get("source_page")) is not int or node["source_page"] != page
                or node.get("de") != de
                or node.get("codelist") != codelist
                or node.get("facets") != facets):
            _invalid()
    if lrn.get("label") != "lrn":
        _invalid()
    if any(node.get("children") != [] for node in (lrn, kind, declarant_id, representative_id)):
        _invalid()
    return lrn


def _bounded(value):
    stack = [(value, 0)]
    count = 0
    while stack:
        item, depth = stack.pop()
        count += 1
        if count > _MAX_NODES or depth > _MAX_DEPTH:
            _invalid()
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                _invalid()
            stack.extend((child, depth + 1) for child in item.values())
            stack.extend((key, depth + 1) for key in item)
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
        elif isinstance(item, str):
            if any(0xD800 <= ord(char) <= 0xDFFF for char in item):
                _invalid()
        elif item is None or type(item) in (bool, int):
            continue
        elif type(item) is float:
            _invalid()  # No floating-point identity or inspection status is expected.
        else:
            _invalid()
    try:
        if len(packages._json(value).encode("utf-8")) > _MAX_INSPECTION_BYTES:
            _invalid()
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError):
        _invalid()


def _raw(value, maximum, pattern=None):
    if (not isinstance(value, str) or not value.strip()
            or len(value) > maximum
            or any(unicodedata.category(char).startswith("C") for char in value)
            or len(value.encode("utf-8")) > maximum * 4):
        _invalid()
    if pattern is not None and re.fullmatch(pattern, value) is None:
        _invalid()
    return value


def _leaf(parent, tag):
    row = _one(parent, tag)
    if not isinstance(row, dict) or row.get("children") != []:
        _invalid()
    return row


def _inspection(value):
    if not isinstance(value, dict):
        _invalid()
    _bounded(value)
    conditional = value.get("conditional_checks")
    conditions = value.get("field_conditions")
    issues = value.get("issues")
    if (not isinstance(value.get("classifier_checks"), dict)
            or not isinstance(conditional, dict) or not isinstance(conditions, list)
            or not isinstance(issues, list) or type(value.get("issue_count")) is not int
            or value["issue_count"] != len(issues)
            or value.get("business_rules_checked") is not False
            or value.get("ready_for_submission") is not False
            or value.get("handoff_available", False) is not False
            or conditional.get("profile_id") != PROFILE
            or conditional.get("complete") is not False
            or not isinstance(conditional.get("rules"), list)
            or not isinstance(conditional.get("notes"), list)
            or type(conditional.get("pending_fields")) is not int
            or conditional["pending_fields"] < 0):
        _invalid()
    rules = conditional["rules"]
    if any(not isinstance(rule, str) or not rule for rule in rules) or len(rules) != len(set(rules)):
        _invalid()
    if any(not isinstance(item, dict) or not isinstance(item.get("path"), str)
           for item in issues):
        _invalid()
    for item in conditions:
        if (not isinstance(item, dict) or not isinstance(item.get("path"), str)
                or not isinstance(item.get("status"), str)
                or item["status"] not in {"pending", "required", "optional", "prohibited", "constraint"}
                or not isinstance(item.get("rules"), list)
                or any(not isinstance(rule, str) for rule in item["rules"])):
            _invalid()
    if conditional["pending_fields"] != len({item["path"] for item in conditions
                                              if item["status"] == "pending"}):
        _invalid()
    return conditional, conditions, issues


def add_uniqueness_context(spec, tree, inspection, *, record_lrn, sender_role):
    """Add one contextual pending R587 condition to a frozen inspection copy."""
    lrn_schema = _schema(spec)
    conditional, conditions, issues = _inspection(inspection)
    if not isinstance(sender_role, str) or sender_role not in _SENDER_PATHS:
        _invalid()
    if (not isinstance(tree, dict) or tree.get("tag") != "Declaration"
            or tree.get("text") != "" or not isinstance(tree.get("children"), list)
            or any(isinstance(child, dict) and child.get("tag") == "lrn"
                   for child in tree["children"])):
        _invalid()
    lrn = _raw(record_lrn, 22, _LRN_FACETS["pattern"][0])
    declaration_type = _raw(_leaf(tree, "declarationType").get("text"), 5)
    party_tag = "Declarant" if sender_role == "declarant" else "Representative"
    party = _one(tree, party_tag)
    if not isinstance(party, dict) or party.get("text") != "":
        _invalid()
    identity = _raw(_leaf(party, "identificationNumber").get("text"),
                    17, _ID_FACETS["pattern"][0])
    guard_paths = {"Declaration", "Declaration/declarationType", "Declaration/declarationType[1]",
                   "Declaration/" + party_tag, "Declaration/" + party_tag + "[1]",
                   "Declaration/" + party_tag + "[1]/identificationNumber",
                   "Declaration/" + party_tag + "[1]/identificationNumber[1]"}
    if any(isinstance(item, dict) and item.get("path") in guard_paths for item in issues):
        _invalid()
    context = {
        "version": "1", "rule": RULE, "definition_sha256": RULE_SHA256,
        "message_family": "IE515", "form_id": PROFILE, "record_type": "EX",
        "sender_role": sender_role, "sender_path": _SENDER_PATHS[sender_role],
        "sender_identification_number": identity, "lrn": lrn,
        "declaration_type": declaration_type,
        "scope": "external_declaration_uniqueness_per_sender_lrn_and_type",
        "external_check_performed": False, "unique": None,
    }
    context["context_fingerprint"] = packages._digest(context)
    condition = {
        "path": LRN_PATH, "label": lrn_schema["label"], "de": lrn_schema["de"],
        "rules": [RULE], "source_pages": [lrn_schema["source_page"]],
        "status": "pending", "reason": _REASON,
        "context_fingerprint": context["context_fingerprint"],
    }
    prior = [item for item in conditions if RULE in item["rules"]]
    if prior or RULE in conditional["rules"] or "uniqueness_context" in inspection:
        if (len(prior) != 1 or prior[0] != condition
                or conditional["rules"].count(RULE) != 1
                or inspection.get("uniqueness_context") != context):
            _invalid()
    result = deepcopy(inspection)
    if not prior:
        result["field_conditions"].append(condition)
        result["conditional_checks"]["rules"].append(RULE)
    result["conditional_checks"]["pending_fields"] = len({item["path"]
        for item in result["field_conditions"] if item["status"] == "pending"})
    result["conditional_checks"]["complete"] = False
    result["uniqueness_context"] = context
    return result
