"""Exact IE515 Warehouse.identifier and GoodsItem UCR lexical checks.

The generic form validator does not execute these XSD string patterns. This
module checks only the two profile-linked raw fields, without normalization.
"""

from hashlib import sha256

from app.services.ex_goods_validation import rows


R1250 = "R1250LT"
R939 = "R939LT"
RULE_SHA256 = {
    R1250: "e3c5ff6fa3956e4a37af3896da2fa1c715828ac59b08d2e929d8d5f612ec2b55",
    R939: "023e00c79c851f6e37b3bb6b8c9378b0c9b201ed15a4c1288d227fc336d7ebde",
}
DESCRIPTION_SHA256 = {
    "warehouse": "9b10587f84a2c3749305f3421c8f2838ed88b0ab1e44326ff9eeb48083373144",
    "item_ucr": "e858b8eda0c6ad393ad180ba247b94cb4ee1dc3500c85a6721f0db54ef6dd8ff",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
WAREHOUSE = SHIPMENT + ".Warehouse"
NOTE = ("R1250LT ir R939LT tikrina tik dviejų tiesiogiai susietų IE515 laukų "
        "nepakeistų reikšmių leksiką. Bendras privalomumas, iki 35 simbolių "
        "riba, R747, R759/R760 ir pateikimo parengtis vertinami atskirai; "
        "sėkminga leksika nėra visos deklaracijos PASS.")
WAREHOUSE_REASON = ("Sandėlio identifikatoriaus R1250LT leksika leidžia tik "
                    "ASCII simbolius nuo tarpo iki ~; įvestis netaisoma.")
UCR_REASON = ("Prekės UCR R939LT leksika leidžia ASCII !–~ simbolius kraštuose "
              "ir ASCII tarpą tik viduje; įvestis netaisoma.")
DRIFT_REASON = ("Taisyklės aprašas, lauko schemos ryšys arba pateikta reikšmė "
                "dviprasmė; leksikos išvada nenustatyta ir lauko šaltinio "
                "puslapis nepatvirtintas.")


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
    warehouse = _one(shipment, "Warehouse")
    item = _one(shipment, "GoodsItem")
    fields = {R1250: _one(warehouse, "identifier"),
              R939: _one(item, "referenceNumberUCR")}
    definitions = spec.get("rules")
    literal = {rule: (isinstance(definitions, dict)
                      and _digest(definitions.get(rule)) == digest)
               for rule, digest in RULE_SHA256.items()}
    common = (spec.get("record_type") == "EX"
              and _node(root, path=ROOT, label="Deklaracija", minimum=1,
                        maximum=1, rules=[], page=124, status="R")
              and _node(shipment, path=SHIPMENT, label="Prekių siunta",
                        minimum=1, maximum=1, rules=[], page=None, status="R"))
    warehouse_bound = (
        common and literal[R1250]
        and _node(warehouse, path=WAREHOUSE, label="Warehouse", minimum=0,
                  maximum=1, rules=[], page=None, status="O")
        and _node(fields[R1250], path=WAREHOUSE + ".identifier",
                  label="identifier", minimum=1, maximum=1,
                  rules=[R1250], page=132, status="R", de="12 11 015 000",
                  facets={"base": "string", "maxLength": "35",
                          "pattern": ["[ -~]{1,35}"]},
                  description="warehouse", scalar=True))
    item_bound = (
        common and literal[R939]
        and _node(item, path=ITEM, label="Prekė", minimum=1, maximum=999,
                  rules=[], page=None, status="R")
        and _node(fields[R939], path=ITEM + ".referenceNumberUCR",
                  label="referenceNumberUCR", minimum=0, maximum=1,
                  rules=["R759LT", R939], page=140, status="O",
                  de="12 08 000 000",
                  facets={"base": "string", "maxLength": "35",
                          "pattern": ["[!-~][ -~]{1,33}[!-~]|[!-~]{1,2}"]},
                  description="item_ucr", scalar=True))
    return {R1250: warehouse_bound, R939: item_bound}, fields


def _supplied(row):
    if not isinstance(row, dict) or "text" not in row:
        return False
    raw = row["text"]
    return raw != "" if isinstance(raw, str) else raw is not None


def _lexical_issue(raw, rule):
    if rule == R1250:
        return any(not " " <= char <= "~" for char in raw)
    return (any(not " " <= char <= "~" for char in raw)
            or raw[0] == " " or raw[-1] == " ")


def validate_reference_warehouse_format(spec, tree, existing_issues=(), unavailable_lists=()):
    """Return raw lexical issues and indexed conditions; never rewrite a leaf."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound, fields = _bindings(spec)
    issues, conditions = [], []

    def visit(parent, parent_path, tag, rule, page, ambiguous):
        leaves = rows(parent, tag)
        for index, leaf in enumerate(leaves, 1):
            if not _supplied(leaf):
                continue  # Existing structural checks own missing/empty fields.
            path = parent_path + f"/{tag}[{index}]"
            raw = leaf.get("text")
            trusted = (bound[rule] and not ambiguous and len(leaves) == 1
                       and not leaf.get("children") and isinstance(raw, str))
            condition = {
                "path": path, "label": fields[rule]["label"] if trusted else tag,
                "de": fields[rule].get("de") if trusted else None,
                "rules": [rule], "status": "constraint" if trusted else "pending",
                "reason": (WAREHOUSE_REASON if rule == R1250 else UCR_REASON)
                          if trusted else DRIFT_REASON,
                "source_pages": [page] if trusted else [],
            }
            conditions.append(condition)
            if trusted and _lexical_issue(raw, rule):
                issues.append({key: condition[key]
                               for key in ("path", "label", "de", "rules", "source_pages")}
                              | {"message": ("Sandėlio identifikatoriuje yra neleidžiamų "
                                               "ASCII ribos simbolių." if rule == R1250 else
                                               "Prekės UCR turi būti ASCII !–~ kraštuose, "
                                               "o ASCII tarpas leidžiamas tik viduje."),
                                 "kind": "conditional"})

    shipments = rows(tree, "GoodsShipment")
    for ship_index, shipment in enumerate(shipments, 1):
        sp = f"Declaration/GoodsShipment[{ship_index}]"
        warehouses = rows(shipment, "Warehouse")
        for warehouse_index, warehouse in enumerate(warehouses, 1):
            visit(warehouse, sp + f"/Warehouse[{warehouse_index}]",
                  "identifier", R1250, 132,
                  len(shipments) != 1 or len(warehouses) != 1)
        items = rows(shipment, "GoodsItem")
        for item_index, item in enumerate(items, 1):
            visit(item, sp + f"/GoodsItem[{item_index}]",
                  "referenceNumberUCR", R939, 140, len(shipments) != 1)
    return issues, conditions, {"rules": [R1250, R939],
                                "complete": False, "notes": [NOTE]}
