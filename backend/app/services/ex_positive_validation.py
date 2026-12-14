"""Local R581LT positivity for five fields lacking an XSD positive minimum.

The other eight linked fields retain their existing minExclusive facet checks.
This reports entered values only; it does not require optional data or approve a
declaration.
"""
from decimal import Decimal, InvalidOperation
import hashlib
import re

from app.services.ex_goods_validation import FieldChecks, rows


RULE = "R581LT"
RULE_SHA256 = "5d245e5e57a9a5869e22d5533da2a3d536815f0264d345f5699595d2f68e4d92"
ROOT = "IE515.Declaration"
PREFIX = ROOT + ".GoodsShipment.GoodsItem"
# Page numbers below belong to the five *fields*, not a claimed rule page.
FIELDS = {
    ("Vehicle", "capacityOfEngine"): {"facets": {"base": "integer", "totalDigits": "5"},
                                       "rules": [RULE, "R963LT"], "de": None, "page": 151},
    ("Vehicle", "powerOfEngine"): {"facets": {"base": "integer", "totalDigits": "4"},
                                    "rules": [RULE], "de": None, "page": 151},
    ("SupportingDocument", "documentLineItemNumber"): {
        "facets": {"base": "integer", "totalDigits": "5"}, "rules": [RULE],
        "de": "12 03 013 000", "page": 144},
    ("SupportingDocument", "amount"): {
        "facets": {"base": "decimal", "totalDigits": "16", "fractionDigits": "2"},
        "rules": [RULE], "de": "12 03 014 000", "page": 144},
    ("SupportingDocument", "quantity"): {
        "facets": {"base": "decimal", "totalDigits": "16", "fractionDigits": "6"},
        "rules": [RULE], "de": "12 03 006 000", "page": 144},
}
GROUPS = {
    "Vehicle": {"min": 0, "max": 1, "rules": ["R919LT", "R920LT"], "page": 150},
    "SupportingDocument": {"min": 0, "max": 99, "rules": [], "page": None},
}
REASON = "Įvesta šio lauko skaitinė reikšmė pagal vietinį R581LT aprašą turi būti didesnė už nulį."
NOTE = ("R581LT tikrina tik penkis įvestus Vehicle ir GoodsItem SupportingDocument laukus be "
        "minExclusive. Kiti aštuoni susieti laukai tikrinami esamais schemos facetais; "
        "privalomumas, visa verslo aprėptis ir pateikimo parengtis nepatvirtinami.")


def _one(parent, tag):
    if not isinstance(parent, dict) or not isinstance(parent.get("children"), list):
        return None
    found = [child for child in parent["children"] if isinstance(child, dict)
             and child.get("tag") == tag]
    return found[0] if len(found) == 1 else None


def _bound(spec):
    if spec.get("id") != "ex-ie515-3.10" or spec.get("record_type") != "EX":
        return False
    definitions = spec.get("rules")
    definition = definitions.get(RULE) if isinstance(definitions, dict) else None
    try:
        exact_rule = (isinstance(definition, str)
                      and hashlib.sha256(definition.encode("utf-8")).hexdigest() == RULE_SHA256)
    except UnicodeError:
        exact_rule = False
    if not exact_rule:
        return False
    root = spec.get("tree")
    shipment = _one(root, "GoodsShipment")
    item = _one(shipment, "GoodsItem")
    if (not isinstance(root, dict) or root.get("path") != ROOT
            or shipment is None or shipment.get("path") != ROOT + ".GoodsShipment"
            or shipment.get("min") != shipment.get("max") or shipment.get("min") != 1
            or shipment.get("system") is not False
            or item is None or item.get("path") != PREFIX
            or item.get("min") != 1 or item.get("max") != 999
            or item.get("system") is not False):
        return False
    for group_tag, expected in GROUPS.items():
        group = _one(item, group_tag)
        if (group is None or group.get("path") != PREFIX + "." + group_tag
                or group.get("min") != expected["min"] or group.get("max") != expected["max"]
                or group.get("rules") != expected["rules"]
                or group.get("source_page") != expected["page"]
                or group.get("system") is not False):
            return False
        for (owner, tag), fields in FIELDS.items():
            if owner != group_tag:
                continue
            field = _one(group, tag)
            if (field is None or field.get("path") != group["path"] + "." + tag
                    or field.get("min") != 0 or field.get("max") != 1
                    or field.get("rules") != fields["rules"]
                    or field.get("facets") != fields["facets"]
                    or field.get("de") != fields["de"]
                    or field.get("source_page") != fields["page"]
                    or field.get("system") is not False or field.get("children") != []):
                return False
    return True


def _number(raw, facets):
    """Parse XML integer/decimal value space without active-context rounding."""
    lexical = re.sub(r"[ \t\r\n]+", " ", raw).strip(" ")
    pattern = (r"[+-]?[0-9]+" if facets["base"] == "integer"
               else r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
    if re.fullmatch(pattern, lexical) is None:
        return None
    try:
        value = Decimal(lexical)
    except InvalidOperation:
        return None
    digits, exponent = value.as_tuple().digits, value.as_tuple().exponent
    if any(digits):
        end = len(digits)
        while digits[end - 1] == 0:
            end -= 1
            exponent += 1
        fractional = max(0, -exponent)
        total = max(end + max(0, exponent), fractional)
    else:
        fractional, total = 0, 1
    if total > int(facets["totalDigits"]):
        return None
    if "fractionDigits" in facets and fractional > int(facets["fractionDigits"]):
        return None
    return value


def validate_positive_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    """Check only entered, unambiguous values on original indexed item paths."""
    if spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    field_pages = {RULE: []}
    checks = FieldChecks(spec, existing_issues, unavailable_lists, field_pages)
    bound = _bound(spec)
    shipments = rows(tree, "GoodsShipment")
    for shipment_index, shipment in enumerate(shipments, 1):
        shipment_path = f"Declaration/GoodsShipment[{shipment_index}]"
        items = rows(shipment, "GoodsItem")
        for item_index, item in enumerate(items, 1):
            item_path = shipment_path + f"/GoodsItem[{item_index}]"
            for group_tag, group_info in GROUPS.items():
                groups = rows(item, group_tag)
                for group_index, group in enumerate(groups, 1):
                    group_path = item_path + f"/{group_tag}[{group_index}]"
                    ambiguous_group = (len(shipments) != 1 or len(groups) > group_info["max"]
                                       or not isinstance(group, dict) or bool(group.get("text")))
                    for (owner, tag), info in FIELDS.items():
                        if owner != group_tag:
                            continue
                        path = group_path + f"/{tag}[1]"
                        schema_path = re.sub(r"\[\d+\]", "", path)
                        report_path = path if schema_path in checks.schemas else (
                            group_path if re.sub(r"\[\d+\]", "", group_path) in checks.schemas
                            else item_path)
                        field_pages[RULE] = [info["page"]]
                        fields = rows(group, tag)
                        ambiguous = (not bound or ambiguous_group or len(fields) > 1
                                     or (fields and (not isinstance(fields[0], dict)
                                                     or fields[0].get("children"))))
                        raw = fields[0].get("text", "") if len(fields) == 1 else ""
                        if not isinstance(raw, str):
                            ambiguous = True
                        invalid = (path in checks.invalid or group_path + "/" + tag in checks.invalid
                                   or group_path in checks.invalid)
                        if ambiguous or invalid:
                            checks.condition(report_path, RULE, "pending",
                                             "R581 lauko schema, reikšmė arba ankstesnė klaida neleidžia patikimos skaitinės patikros.")
                        elif not raw or not raw.strip(" \t\r\n"):
                            checks.condition(report_path, RULE, "optional",
                                             "Neįvestas neprivalomas laukas neturi numanomos nulinės vertės.")
                        else:
                            number = _number(raw, info["facets"])
                            condition = checks.condition(report_path, RULE,
                                                         "constraint" if number is not None else "pending", REASON)
                            if number is not None and number <= 0:
                                checks.issue(condition, "Šio lauko reikšmė turi būti didesnė už nulį.")
    return checks.issues, checks.conditions, {"rules": [RULE], "complete": False, "notes": [NOTE]}
