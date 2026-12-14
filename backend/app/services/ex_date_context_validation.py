"""Entered IE515 dates whose future-time rule needs customs validation context.

This reports unresolved R966LT/R973LT checks only. The local clock and the
classifier snapshot date are not the authoritative customs validation instant.
"""

import hashlib

from app.services.ex_goods_validation import FieldChecks, rows


R966 = "R966LT"
R973 = "R973LT"
RULE_SHA256 = {
    R966: "5365d3a3e6df8b2f1883c2d3b0fddb5dbe76fdf84161d4270bb083d67956048c",
    R973: "88f44161585e8fdbef8354422a86377dd0ae7b74cb12924ea86edf4c3977a228",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
SHIPMENT_DESCRIPTION = ("Date of acceptance                                           "
                        "                                                                R966LT")
REASON = ("Įvesta datos reikšmė; autoritetinga muitinės validationDate / laiko zona "
          "nežinoma, todėl ateities datos ar laiko palyginimas neatliktas.")
DRIFT_REASON = ("Įvesta datos reikšmė, bet vietinio taisyklės aprašo arba lauko schemos "
                "ryšys pasikeitęs; muitinės validationDate / laiko zona nežinoma. Sąlyga pending.")
NOTE = ("R966LT ir R973LT žymi tik faktiškai įvestų IE515 datų išorinį palyginimą. "
        "Vietinis laikrodis, žinyno patikros diena, TPendDate ir laiko zonos spėjimai "
        "nenaudojami; privalomumas, ne-ateities PASS ir pateikimo parengtis nepatvirtinami.")


def _one(parent, tag):
    if not isinstance(parent, dict) or not isinstance(parent.get("children"), list):
        return None
    found = [child for child in parent["children"]
             if isinstance(child, dict) and child.get("tag") == tag]
    return found[0] if len(found) == 1 else None


def _node(node, path, minimum, maximum, rules, page, de, facets=None, *, scalar=False):
    return (isinstance(node, dict) and node.get("path") == path
            and type(node.get("min")) is int and node["min"] == minimum
            and type(node.get("max")) is int and node["max"] == maximum
            and node.get("rules") == rules
            and ((page is None and node.get("source_page") is None)
                 or (type(node.get("source_page")) is int and node["source_page"] == page))
            and node.get("de") == de and node.get("facets") == facets
            and node.get("system") is False
            and (not scalar or node.get("children") == []))


def _definition(spec, rule):
    definitions = spec.get("rules")
    value = definitions.get(rule) if isinstance(definitions, dict) else None
    try:
        return (isinstance(value, str)
                and hashlib.sha256(value.encode("utf-8")).hexdigest() == RULE_SHA256[rule])
    except UnicodeError:
        return False


def _bindings(spec):
    root = spec.get("tree")
    shipment = _one(root, "GoodsShipment")
    item = _one(shipment, "GoodsItem")
    declaration_date = _one(root, "dateAndTimeOfPresentationOfGoods")
    shipment_date = _one(shipment, "dateOfAcceptance")
    item_date = _one(item, "dateOfAcceptance")
    common = (spec.get("record_type") == "EX"
              and _node(root, ROOT, 1, 1, [], 124, None)
              and _node(shipment, SHIPMENT, 1, 1, [], None, None))
    declaration_bound = (
        spec.get("record_type") == "EX"
        and _node(root, ROOT, 1, 1, [], 124, None) and _definition(spec, R973)
        and _node(declaration_date, ROOT + ".dateAndTimeOfPresentationOfGoods", 0, 1,
                  [R973], 125, "15 08 000 000", {"base": "dateTime"}, scalar=True))
    shipment_bound = (
        common and _definition(spec, R966)
        and _node(shipment_date, SHIPMENT + ".dateOfAcceptance", 0, 1,
                  ["R965LT"], 129, "15 09 000 000", {"base": "dateTime"}, scalar=True)
        and shipment_date.get("description") == SHIPMENT_DESCRIPTION)
    item_bound = (
        common and _node(item, ITEM, 1, 999, [], None, None)
        and _definition(spec, R966)
        and _node(item_date, ITEM + ".dateOfAcceptance", 0, 1,
                  [R966], 140, "15 09 000 000", {"base": "dateTime"}, scalar=True))
    return declaration_bound, shipment_bound, item_bound


def _supplied(row):
    if not isinstance(row, dict) or "text" not in row:
        return False
    raw = row["text"]
    return raw != "" if isinstance(raw, str) else raw is not None


def validate_date_context_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    """Emit pending only for exact, supplied date occurrences; never compare time."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    declaration_bound, shipment_bound, item_bound = _bindings(spec)
    checks = FieldChecks(spec, existing_issues, unavailable_lists, {R966: [], R973: []})

    def pending(path, rule, tag, page, bound):
        if bound:
            condition = checks.condition(path, rule, "pending", REASON)
            condition["source_pages"] = [page]  # Pinned field page, not a rule page.
        else:
            checks.conditions.append({"path": path, "label": tag, "de": None,
                                      "rules": [rule], "status": "pending",
                                      "reason": DRIFT_REASON, "source_pages": []})

    for index, row in enumerate(rows(tree, "dateAndTimeOfPresentationOfGoods"), 1):
        if _supplied(row):
            pending(f"Declaration/dateAndTimeOfPresentationOfGoods[{index}]", R973,
                    "dateAndTimeOfPresentationOfGoods", 125,
                    declaration_bound and index == 1 and not row.get("children"))
    for ship_index, shipment in enumerate(rows(tree, "GoodsShipment"), 1):
        shipment_path = f"Declaration/GoodsShipment[{ship_index}]"
        for index, row in enumerate(rows(shipment, "dateOfAcceptance"), 1):
            if _supplied(row):
                pending(f"{shipment_path}/dateOfAcceptance[{index}]", R966,
                        "dateOfAcceptance", 129,
                        shipment_bound and ship_index == 1 and index == 1
                        and not row.get("children"))
        for item_index, item in enumerate(rows(shipment, "GoodsItem"), 1):
            item_path = shipment_path + f"/GoodsItem[{item_index}]"
            for index, row in enumerate(rows(item, "dateOfAcceptance"), 1):
                if _supplied(row):
                    pending(f"{item_path}/dateOfAcceptance[{index}]", R966,
                            "dateOfAcceptance", 140,
                            item_bound and ship_index == 1 and index == 1
                            and not row.get("children"))
    return checks.issues, checks.conditions, {
        "rules": [R966, R973], "complete": False, "notes": [NOTE]}
