"""Narrow IE515 R965LT shipment acceptance-date presence check.

This does not validate date values, R966LT, transition dates, or readiness.
"""
from datetime import date
import hashlib
import re
import sqlite3

from app.services.ex_goods_validation import FieldChecks, dated_lists, rows


RULE = "R965LT"
RULE_SHA256 = "4f0822b89120fba5e6db2acededad54ae75882800a7fedc59a4526e9b6bfd90b"
# These are the source and target *field* pages, not a claimed rule page.
FIELD_PAGES = {RULE: [124, 129]}
SOURCE_PATH = "Declaration/additionalDeclarationType[1]"
TARGET_PATH = "Declaration/GoodsShipment[1]/dateOfAcceptance[1]"
KNOWN_PROHIBITED = frozenset({"A", "B", "C", "D", "E", "F", "X", "Y"})
KNOWN_REQUIRED = frozenset({"R", "Z"})
REASON_REQUIRED = "R arba Z papildomos deklaracijos atveju kiekvienoje prekių siuntoje reikia priėmimo datos."
REASON_PROHIBITED = "Šio papildomos deklaracijos tipo prekių siuntoje priėmimo datos pateikti negalima."
REASON_PENDING = "R965 taikymui reikia patvirtinto papildomos deklaracijos tipo ir vienareikšmės prekių siuntos."
NOTE = ("Tikrinamas tik vietinio R965LT aprašo R/Z buvimo ir žinomų A/B/C/D/E/F/X/Y nebuvimo atvejis. "
        "V/U nėra vietiniame 17CMP žinyne; R966 ateities datos ir kitos verslo taisyklės netikrinamos.")


def _binding(spec):
    if spec.get("id") != "ex-ie515-3.10" or spec.get("record_type") != "EX":
        return False
    definitions = spec.get("rules")
    text = definitions.get(RULE) if isinstance(definitions, dict) else None
    try:
        exact_rule = (isinstance(text, str)
                      and hashlib.sha256(text.encode("utf-8")).hexdigest() == RULE_SHA256)
    except UnicodeError:
        exact_rule = False
    if not exact_rule:
        return False
    root = spec.get("tree", {})
    if not isinstance(root, dict) or root.get("path") != "IE515.Declaration":
        return False
    children = root.get("children", [])
    if not isinstance(children, list):
        return False
    sources = [node for node in children if isinstance(node, dict)
               and node.get("tag") == "additionalDeclarationType"]
    shipments = [node for node in children if isinstance(node, dict)
                 and node.get("tag") == "GoodsShipment"]
    if len(sources) != 1 or len(shipments) != 1:
        return False
    source, shipment = sources[0], shipments[0]
    shipment_children = shipment.get("children", [])
    if not isinstance(shipment_children, list):
        return False
    targets = [node for node in shipment_children if isinstance(node, dict)
               and node.get("tag") == "dateOfAcceptance"]
    if len(targets) != 1:
        return False
    target = targets[0]
    return (source.get("path") == "IE515.Declaration.additionalDeclarationType"
            and source.get("min") == source.get("max") == 1
            and source.get("source_page") == 124
            and source.get("codelist") == "17CMP"
            and source.get("facets") == {"base": "string", "length": "1"}
            and source.get("rules") == ["R723LT", "R1031LT"]
            and source.get("system") is False and source.get("children") == []
            and shipment.get("path") == "IE515.Declaration.GoodsShipment"
            and shipment.get("min") == shipment.get("max") == 1
            and shipment.get("system") is False
            and target.get("path") == "IE515.Declaration.GoodsShipment.dateOfAcceptance"
            and target.get("min") == 0 and target.get("max") == 1
            and target.get("source_page") == 129
            and target.get("facets") == {"base": "dateTime"}
            and target.get("rules") == [RULE]
            and target.get("system") is False and target.get("children") == [])


def validate_acceptance_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    """Return indexed R965 conditions for the original, unmodified draft tree."""
    if spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    checks = FieldChecks(spec, existing_issues, unavailable_lists, FIELD_PAGES)
    shipments = rows(tree, "GoodsShipment")
    targets = [f"Declaration/GoodsShipment[{i}]/dateOfAcceptance[1]"
               for i in range(1, len(shipments) + 1)] or [TARGET_PATH]

    def pending(reason=REASON_PENDING):
        for path in targets:
            if re.sub(r"\[\d+\]", "", path) not in checks.schemas:
                path = SOURCE_PATH if "Declaration/additionalDeclarationType" in checks.schemas else "Declaration"
            checks.condition(path, RULE, "pending", reason)

    bound = _binding(spec)
    source_rows = rows(tree, "additionalDeclarationType")
    source = source_rows[0] if len(source_rows) == 1 else None
    raw = source.get("text") if source is not None else None
    source_clear = (bound and source is not None and isinstance(raw, str)
                    and not source.get("children") and not tree.get("text")
                    and raw == raw.strip() and raw not in {"", "U", "V"}
                    and SOURCE_PATH not in checks.invalid
                    and "Declaration/additionalDeclarationType" not in checks.invalid)
    codes = {}
    missing = ["17CMP"]
    if source_clear and not {"17CMP", "snapshot"} & checks.unavailable:
        try:
            codes, missing = dated_lists({"17CMP"}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            pass
    known = (source_clear and not missing and raw in codes.get("17CMP", set())
             and raw in KNOWN_REQUIRED | KNOWN_PROHIBITED)
    if not known or len(shipments) != 1 or not isinstance(shipments[0], dict) or shipments[0].get("text"):
        pending()
    else:
        target_rows = rows(shipments[0], "dateOfAcceptance")
        if (len(target_rows) > 1 or (target_rows and (not isinstance(target_rows[0], dict)
                                                or target_rows[0].get("children")
                                                or not isinstance(target_rows[0].get("text", ""), str)))):
            pending("R965 priėmimo datos laukas dviprasmis; buvimo patikra neatlikta.")
        else:
            status = "required" if raw in KNOWN_REQUIRED else "prohibited"
            reason = REASON_REQUIRED if status == "required" else REASON_PROHIBITED
            checks.field(shipments[0], "Declaration/GoodsShipment[1]", "dateOfAcceptance",
                         RULE, status, reason)
    return checks.issues, checks.conditions, {"rules": [RULE], "complete": False, "notes": [NOTE]}
