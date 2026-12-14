"""Narrow local R1199LT check for dated, explicitly national 24CMP units.

An absent national attribute is unknown, not the string "0". This check does
not decide customs-office rights, clearance eligibility, or readiness.
"""
from contextlib import closing
from datetime import date
import hashlib
import json
import re
import sqlite3

from app.services.ex_goods_validation import FieldChecks, SNAPSHOT, rows


RULE = "R1199LT"
RULE_SHA256 = "9b05f1461d3d40bef4d32f14b93916574af0d40d44890b1d9fc3bd963e3fa88e"
# These are the office and unit *field* pages, not a rule page.
FIELD_PAGES = {RULE: [129, 149]}
SOURCE = "Declaration/CustomsOfficeOfPresentation[1]/referenceNumber[1]"
SOURCE_GROUP = "Declaration/CustomsOfficeOfPresentation[1]"
TARGET_NAME = "measurementUnitAndQualifier"
NOTE = ("R1199LT tikrina vietinio datuoto COL įstaigos ir 24CMP aiškaus national=1/0 įrašo "
        "ryšį. Trūkstama national žyma nėra 0; CCE teisės, kitos taisyklės ir pateikimo parengtis netikrinamos.")


def _one(parent, tag):
    if not isinstance(parent, dict) or not isinstance(parent.get("children"), list):
        return None
    found = [child for child in parent["children"] if isinstance(child, dict)
             and child.get("tag") == tag]
    return found[0] if len(found) == 1 else None


def _bound(spec):
    if spec.get("id") != "ex-ie515-3.10" or spec.get("record_type") != "EX":
        return False
    rules = spec.get("rules")
    definition = rules.get(RULE) if isinstance(rules, dict) else None
    try:
        exact_rule = (isinstance(definition, str)
                      and hashlib.sha256(definition.encode("utf-8")).hexdigest() == RULE_SHA256)
    except UnicodeError:
        exact_rule = False
    if not exact_rule:
        return False
    root = spec.get("tree")
    office = _one(root, "CustomsOfficeOfPresentation")
    reference = _one(office, "referenceNumber")
    shipment = _one(root, "GoodsShipment")
    goods = _one(shipment, "GoodsItem")
    taxes = _one(goods, "DutiesAndTaxes")
    base = _one(taxes, "TaxBase")
    unit = _one(base, TARGET_NAME)
    links = (
        (root, "IE515.Declaration", 1, 1, []),
        (office, "IE515.Declaration.CustomsOfficeOfPresentation", 1, 1, []),
        (reference, "IE515.Declaration.CustomsOfficeOfPresentation.referenceNumber", 1, 1,
         ["R730LT", "R1236LT"]),
        (shipment, "IE515.Declaration.GoodsShipment", 1, 1, []),
        (goods, "IE515.Declaration.GoodsShipment.GoodsItem", 1, 999, []),
        (taxes, "IE515.Declaration.GoodsShipment.GoodsItem.DutiesAndTaxes", 0, 99, []),
        (base, "IE515.Declaration.GoodsShipment.GoodsItem.DutiesAndTaxes.TaxBase", 1, 99, []),
        (unit, "IE515.Declaration.GoodsShipment.GoodsItem.DutiesAndTaxes.TaxBase.measurementUnitAndQualifier",
         0, 1, ["R917LT", RULE]),
    )
    if any(node is None or node.get("path") != path or node.get("min") != minimum
           or node.get("max") != maximum or node.get("rules") != rules
           or node.get("system") is not False
           for node, path, minimum, maximum, rules in links):
        return False
    return (reference.get("source_page") == 129
            and reference.get("de") == "17 09 001 000"
            and reference.get("codelist") == "COL"
            and reference.get("facets") == {"base": "string", "length": "8"}
            and reference.get("children") == []
            and unit.get("source_page") == 149
            and unit.get("de") == "14 03 040 005"
            and unit.get("codelist") == "24CMP"
            and unit.get("facets") == {"base": "string", "maxLength": "4"}
            and unit.get("children") == [])


def _day(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        return None
    try:
        date.fromisoformat(value)
    except ValueError:
        return None
    return value


def _literal(raw, maximum, *, exact=None):
    return (isinstance(raw, str) and bool(raw) and len(raw) <= maximum
            and (exact is None or len(raw) == exact)
            and all(33 <= ord(char) <= 126 for char in raw))


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate classifier attribute")
        result[key] = value
    return result


def _active(rows_for_code, on):
    result = []
    for valid_from, valid_to, attributes in rows_for_code:
        if not isinstance(valid_from, str) or not isinstance(valid_to, str):
            return None
        if (valid_from and _day(valid_from) is None) or (valid_to and _day(valid_to) is None):
            return None
        if valid_from and valid_to and valid_from > valid_to:
            return None
        if (not valid_from or valid_from <= on) and (not valid_to or valid_to >= on):
            result.append((valid_from, valid_to, attributes))
    return result


def _national(attributes, code, valid_from, valid_to):
    if not isinstance(attributes, str) or len(attributes) > 100_000:
        return None
    try:
        meta = json.loads(attributes, object_pairs_hook=_unique_pairs,
                          parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("nonfinite")))
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return None
    if (not isinstance(meta, dict) or meta.get("code") != code
            or meta.get("validFrom") != valid_from or meta.get("validTo") != valid_to
            or not isinstance(meta.get("details"), list)
            or type(meta.get("national")) is not str or meta["national"] not in {"0", "1"}):
        return None
    return meta["national"]


def _lookup(on, office_code, unit_code):
    """Read exact codes and dated national metadata from the existing snapshot."""
    if not SNAPSHOT.is_file():
        return None
    with closing(sqlite3.connect(SNAPSHOT.as_uri() + "?mode=ro", uri=True)) as db:
        office_kind = db.execute("SELECT kind FROM lists WHERE id=?", ("COL",)).fetchone()
        if office_kind != ("CustomsOffice",):
            return None
        office_rows = db.execute(
            "SELECT valid_from,valid_to,attributes FROM entries WHERE list_id=? AND code=?",
            ("COL", office_code)).fetchall()
        active_office = _active(office_rows, on)
        if not active_office:
            return None
        if office_code[:2] == "LT":
            return "not_applicable"
        unit_kind = db.execute("SELECT kind FROM lists WHERE id=?", ("24CMP",)).fetchone()
        if unit_kind != ("SimpleItem",):
            return None
        if unit_code is None:
            return "absent"
        unit_rows = db.execute(
            "SELECT valid_from,valid_to,attributes FROM entries WHERE list_id=? AND code=?",
            ("24CMP", unit_code)).fetchall()
        active_unit = _active(unit_rows, on)
        if not active_unit:
            return None
        values = [_national(attributes, unit_code, valid_from, valid_to)
                  for valid_from, valid_to, attributes in active_unit]
        if None in values or len(set(values)) != 1:
            return None
        return values[0]


def validate_national_units_conditions(spec, tree, existing_issues=(), unavailable_lists=(), *, on=None):
    """Inspect each indexed TaxBase without changing the original declaration."""
    if spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    checks = FieldChecks(spec, existing_issues, unavailable_lists, FIELD_PAGES)
    bound = _bound(spec)
    day = _day(on if on is not None else date.today().isoformat())
    offices = rows(tree, "CustomsOfficeOfPresentation")
    office = offices[0] if len(offices) == 1 else None
    references = rows(office, "referenceNumber") if office else []
    source = references[0] if len(references) == 1 else None
    source_raw = source.get("text") if source else None
    source_clear = (bound and day is not None and len(offices) == 1 and len(references) == 1
                    and not office.get("text") and not source.get("children")
                    and _literal(source_raw, 8, exact=8)
                    and SOURCE not in checks.invalid and SOURCE_GROUP not in checks.invalid
                    and "Declaration/CustomsOfficeOfPresentation/referenceNumber" not in checks.invalid
                    and not {"COL", "snapshot"} & checks.unavailable)

    shipments = rows(tree, "GoodsShipment")
    for sn, shipment in enumerate(shipments, 1):
        for gi, goods in enumerate(rows(shipment, "GoodsItem"), 1):
            for ti, taxes in enumerate(rows(goods, "DutiesAndTaxes"), 1):
                for bi, base in enumerate(rows(taxes, "TaxBase"), 1):
                    parent = (f"Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]"
                              f"/DutiesAndTaxes[{ti}]/TaxBase[{bi}]")
                    path = parent + "/" + TARGET_NAME + "[1]"
                    report_path = path if re.sub(r"\[\d+\]", "", path) in checks.schemas else parent
                    entries = rows(base, TARGET_NAME)
                    unit = entries[0] if len(entries) == 1 else None
                    raw = unit.get("text", "") if unit else ""
                    ambiguous = (not source_clear or len(shipments) != 1 or len(entries) > 1
                                 or not isinstance(base, dict) or bool(base.get("text"))
                                 or (unit is not None and (unit.get("children") or not isinstance(raw, str)))
                                 or (source_clear and source_raw[:2] != "LT"
                                     and "24CMP" in checks.unavailable)
                                 or path in checks.invalid or parent + "/" + TARGET_NAME in checks.invalid)
                    if ambiguous:
                        checks.condition(report_path, RULE, "pending",
                                         "R1199 šaltinio ar matavimo vieneto tapatybė / žinynas nepatvirtinti.")
                        continue
                    if not raw:
                        unit_code = None
                    elif _literal(raw, 4):
                        unit_code = raw
                    else:
                        checks.condition(report_path, RULE, "pending",
                                         "Matavimo vieneto kodas nėra tikslus galiojantis XML kodas.")
                        continue
                    try:
                        national = _lookup(day, source_raw, unit_code)
                    except (OSError, sqlite3.Error, ValueError, UnicodeError):
                        national = None
                    if national is None:
                        checks.condition(report_path, RULE, "pending",
                                         "Datuotas COL / 24CMP įrašas arba national požymis nepatvirtinti.")
                    elif unit_code is None or national == "not_applicable":
                        checks.condition(report_path, RULE, "optional",
                                         "R1199 draudimas netaikomas nenurodytam vienetui arba LT įstaigai; R917 atskira.")
                    else:
                        condition = checks.condition(report_path, RULE, "constraint",
                                                     "Ne LT pateikimo įstaigai negalima naudoti 24CMP national=1 vieneto.")
                        if national == "1":
                            checks.issue(condition, "Ne LT pateikimo įstaigai pasirinktas nacionalinis 24CMP vienetas.")
    return checks.issues, checks.conditions, {"rules": [RULE], "complete": False, "notes": [NOTE]}


# Linux compatibility: the registry adapter owns the legacy public interface.
# Missing national metadata stays unknown; no invented national=0 fallback.
from app.services.ex_national_units_registry_validation import unit_flags, validate_national_units
