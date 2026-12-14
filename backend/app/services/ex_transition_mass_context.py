"""Pending-only IE515 gross-mass conditions requiring customs TPendDate.

No transition date, procedure validity, or mass is inferred from a draft.
"""

from decimal import Decimal, InvalidOperation
from hashlib import sha256
import re

from app.services.ex_goods_validation import rows


R757 = "R757LT"
R758 = "R758LT"
RULE_SHA256 = {
    R757: "195ae7793187f5bb884dcf580eefdf19df8e271e43faa00a19785dd25562b20b",
    R758: "5ddef5b4222492ea3d4c6dc61e7acaace4a41898670990c1e50c5e792762eb40",
}
DESCRIPTION_SHA256 = {
    "consignment": "00e44ed6be66559f0c64908e13d1af64c9f5dc55a3ffcc4640b6dde9bbb74f08",
    "item": "d5eb3705e1be7a7cd735a5180aef464f0da86be005bd76b0736055f8959a4582",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
CONSIGNMENT = SHIPMENT + ".Consignment"
ITEM = SHIPMENT + ".GoodsItem"
NOTE = ("R757LT taikoma tik schemoje tiesiogiai pažymėtai krovinio bruto masei; "
        "R758LT trūkstamos krovinio ir prekės bruto masės sąlygos priklauso nuo "
        "autoritetingų muitinės validationDate, TPendDate ir procedūros konteksto. "
        "Čia nėra naujų privalomumo klaidų, automatinio PASS ar pateikimo parengties.")
FORMAT_REASON = ("Įvesta krovinio bruto masė viršija prieš pereinamojo laikotarpio "
                 "pabaigą aprašytą n..11,3 ribą, bet autoritetingi muitinės "
                 "validationDate ir TPendDate nežinomi; šakos taikymas nenuspręstas.")
MISSING_REASON = ("Šioje naudojamoje grupėje bruto masė neįvesta. R758LT "
                  "privalomumas priklauso nuo autoritetingų muitinės validationDate, "
                  "TPendDate ir procedūros konteksto; rezultatas nenustatytas.")
DRIFT_REASON = ("Vietinis taisyklės aprašas, masės schemos ryšys arba pateikta "
                "lauko reikšmė dviprasmė; sąlyga pending be patvirtinto lauko "
                "šaltinio puslapio.")


def _digest(value):
    if not isinstance(value, str):
        return None
    try:
        return sha256(value.encode("utf-8")).hexdigest()
    except UnicodeError:
        return None


def _one(parent, tag):
    if not isinstance(parent, dict) or not isinstance(parent.get("children"), list):
        return None
    found = [child for child in parent["children"]
             if isinstance(child, dict) and child.get("tag") == tag]
    return found[0] if len(found) == 1 else None


def _node(node, *, path, label, minimum, maximum, rules, page, status,
          de=None, facets=None, description="", scalar=False):
    return (isinstance(node, dict) and node.get("path") == path
            and node.get("label") == label
            and type(node.get("min")) is int and node["min"] == minimum
            and type(node.get("max")) is int and node["max"] == maximum
            and node.get("rules") == rules
            and ((page is None and node.get("source_page") is None)
                 or (type(node.get("source_page")) is int and node["source_page"] == page))
            and node.get("status") == status and node.get("system") is False
            and node.get("de") == de and node.get("facets") == facets
            and node.get("codelist") is None
            and _digest(node.get("description")) ==
                (DESCRIPTION_SHA256[description] if description else _digest(""))
            and (not scalar or node.get("children") == []))


def _bindings(spec):
    root = spec.get("tree")
    shipment = _one(root, "GoodsShipment")
    consignment = _one(shipment, "Consignment")
    item = _one(shipment, "GoodsItem")
    consignment_mass = _one(consignment, "grossMass")
    item_mass = _one(item, "grossMass")
    definitions = spec.get("rules")
    literal = {rule: (isinstance(definitions, dict)
                      and _digest(definitions.get(rule)) == digest)
               for rule, digest in RULE_SHA256.items()}
    common = (spec.get("record_type") == "EX"
              and _node(root, path=ROOT, label="Deklaracija", minimum=1,
                        maximum=1, rules=[], page=124, status="R")
              and _node(shipment, path=SHIPMENT, label="Prekių siunta", minimum=1,
                        maximum=1, rules=[], page=None, status="R"))
    consignment_bound = (
        common and _node(consignment, path=CONSIGNMENT, label="Krovinys",
                         minimum=1, maximum=1, rules=[], page=133, status="R")
        and _node(consignment_mass, path=CONSIGNMENT + ".grossMass",
                  label="Bruto svoris", minimum=0, maximum=1,
                  rules=["R581LT", R757, R758], page=133, status="O",
                  de="18 04 000 000",
                  facets={"base": "decimal", "totalDigits": "16",
                          "fractionDigits": "6", "minExclusive": "0"},
                  description="consignment", scalar=True))
    item_bound = (
        common and _node(item, path=ITEM, label="Prekė", minimum=1,
                         maximum=999, rules=[], page=None, status="R")
        and _node(item_mass, path=ITEM + ".grossMass", label="Bruto svoris",
                  minimum=0, maximum=1,
                  rules=["R582LT", R758, "R908LT", "R909LT", "R910LT"],
                  page=141, status="O", de="18 04 000 000",
                  facets={"base": "decimal", "totalDigits": "16",
                          "fractionDigits": "6", "minInclusive": "0"},
                  description="item", scalar=True))
    return ({"consignment": consignment_bound, "item": item_bound,
             R757: literal[R757], R758: literal[R758]},
            {"consignment": consignment_mass, "item": item_mass})


def _value_space(raw, *, positive):
    """Return exact (value,totalDigits,fractionDigits) for a profile-valid mass."""
    if not isinstance(raw, str) or len(raw) > 256:
        return None
    lexical = re.sub(r"[ \t\r\n]+", " ", raw).strip(" ")
    if re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", lexical) is None:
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
    if total > 16 or fractional > 6 or (positive and value <= 0) or value < 0:
        return None
    return value, total, fractional


def _supplied(raw):
    return raw != "" if isinstance(raw, str) else raw is not None


def validate_transition_mass_context(spec, tree, existing_issues=(), unavailable_lists=()):
    """Report unresolved R757/R758 at actual indexed gross-mass fields only."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound, schema = _bindings(spec)
    invalid = {issue.get("path") for issue in existing_issues
               if isinstance(issue, dict) and isinstance(issue.get("path"), str)}
    conditions = []

    def emit(path, owner, rule, page, trusted, reason):
        field = schema[owner]
        conditions.append({
            "path": path,
            "label": field["label"] if trusted else "grossMass",
            "de": field.get("de") if trusted else None,
            "rules": [rule], "status": "pending", "reason": reason,
            "source_pages": [page] if trusted else [],
        })

    def inspect(owner, parent, parent_path, *, ambiguous):
        masses = rows(parent, "grossMass")
        page = 133 if owner == "consignment" else 141
        prefix = parent_path + "/grossMass"
        field_bound = bound[owner] and not ambiguous
        if not masses:
            trusted = field_bound and bound[R758]
            emit(prefix + "[1]", owner, R758, page, trusted,
                 MISSING_REASON if trusted else DRIFT_REASON)
            return
        for index, mass in enumerate(masses, 1):
            path = prefix + f"[{index}]"
            raw = mass.get("text")
            trusted_field = (field_bound and len(masses) == 1
                             and not mass.get("children"))
            trusted_r758 = trusted_field and bound[R758]
            if not _supplied(raw) or isinstance(raw, str) and not raw.strip():
                emit(path, owner, R758, page, trusted_r758,
                     MISSING_REASON if trusted_r758 else DRIFT_REASON)
                continue
            if not trusted_r758:
                emit(path, owner, R758, page, False, DRIFT_REASON)
            trusted_r757 = trusted_field and bound[R757]
            if owner == "consignment" and not trusted_r757:
                emit(path, owner, R757, page, False, DRIFT_REASON)
            if not trusted_field:
                continue
            if path in invalid or prefix in invalid or parent_path in invalid:
                continue  # The pre-existing format issue remains authoritative.
            parsed = _value_space(raw, positive=owner == "consignment")
            if parsed is None:
                continue  # Invalid numeric input is handled by the structural validator.
            if owner == "consignment" and trusted_r757 and (parsed[1] > 11 or parsed[2] > 3):
                emit(path, owner, R757, page, True, FORMAT_REASON)

    shipments = rows(tree, "GoodsShipment")
    for ship_index, shipment in enumerate(shipments, 1):
        sp = f"Declaration/GoodsShipment[{ship_index}]"
        consignments = rows(shipment, "Consignment")
        for cons_index, consignment in enumerate(consignments, 1):
            inspect("consignment", consignment, sp + f"/Consignment[{cons_index}]",
                    ambiguous=len(shipments) != 1 or len(consignments) != 1)
        items = rows(shipment, "GoodsItem")
        for item_index, item in enumerate(items, 1):
            inspect("item", item, sp + f"/GoodsItem[{item_index}]",
                    ambiguous=len(shipments) != 1)
    return [], conditions, {"rules": [R757, R758],
                            "complete": False, "notes": [NOTE]}
