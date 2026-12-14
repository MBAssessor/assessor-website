"""Known IE515 text values whose transitional length limit is unresolved.

The fixed schema still checks its own 512-character maximum. This adapter only
records the separate R911/R925/R931 dependency on customs validationDate and
TPendDate; it never chooses a transitional branch or changes input.
"""

from hashlib import sha256

from app.services.ex_goods_validation import rows


R911 = "R911LT"
R925 = "R925LT"
R931 = "R931LT"
RULE_SHA256 = {
    R911: "f2f8126ae5f9bb19714bd58a4195f3a4028fca7758080399c6ec5d9990dedd0a",
    R925: "b12d4d840775975214bc27ce8a1bb59b4bc8791b1cb18095be8ee04513e85e80",
    R931: "8d82daedc49083a7400d0f350c9b0bf1e5c09bb12698baddbd60734885e3e665",
}
DESCRIPTION_SHA256 = {
    R911: "bf99beb803db7b4f41a9b08958351193bfdb076e1537d833d408bda1a833028d",
    R925: "e392e39c6f6cef5600ad8df1e462efdc70b8e8c317364fd2efcc30b5173f3036",
    R931: "bf4c644b95ce6e45f6281c6ffc6d81e1b85125af34f432a98a327b3ed483c8a8",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
LIMITS = {R911: 280, R925: 42, R931: 70}
NOTE = ("R911LT, R925LT ir R931LT: tik faktiškai įvestas ilgesnis tekstas "
        "palieka neišspręstą pereinamojo laikotarpio ilgio sąlygą. Reikia "
        "autoritetingos muitinės validationDate ir šiai redakcijai taikomos "
        "TPendDate; trumpesnė reikšmė nėra bendras taisyklės PASS ar parengtis.")
DRIFT_REASON = ("Vietinis taisyklės aprašas arba lauko schemos ryšys pasikeitęs, "
                "arba įvestis dviprasmė; pereinamojo laikotarpio ilgio sąlyga "
                "pending, šaltinio puslapis nepatvirtintas.")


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


def _valid_raw(raw):
    if not isinstance(raw, str):
        return False
    return all((ordinal in (9, 10, 13) or 32 <= ordinal <= 0xD7FF
                or 0xE000 <= ordinal <= 0xFFFD
                or 0x10000 <= ordinal <= 0x10FFFF)
               and ordinal not in (0xFFFE, 0xFFFF)
               for ordinal in map(ord, raw))


def _node(node, *, path, label, minimum, maximum, rules, page, status,
          de=None, facets=None, description="", scalar=False):
    return (isinstance(node, dict)
            and node.get("path") == path and node.get("label") == label
            and type(node.get("min")) is int and node["min"] == minimum
            and type(node.get("max")) is int and node["max"] == maximum
            and node.get("rules") == rules
            and ((page is None and node.get("source_page") is None)
                 or (type(node.get("source_page")) is int and node["source_page"] == page))
            and node.get("de") == de and node.get("facets") == facets
            and node.get("description") == description
            and node.get("status") == status and node.get("system") is False
            and (not scalar or node.get("children") == []))


def _bindings(spec):
    root = spec.get("tree")
    shipment = _one(root, "GoodsShipment")
    item = _one(shipment, "GoodsItem")
    packaging = _one(item, "Packaging")
    information = _one(item, "AdditionalInformation")
    targets = {
        R911: _one(item, "descriptionOfGoods"),
        R925: _one(packaging, "shippingMarks"),
        R931: _one(information, "text"),
    }
    common = (
        spec.get("record_type") == "EX"
        and _node(root, path=ROOT, label="Deklaracija", minimum=1, maximum=1,
                  rules=[], page=124, status="R")
        and _node(shipment, path=SHIPMENT, label="Prekių siunta", minimum=1,
                  maximum=1, rules=[], page=None, status="R")
        and _node(item, path=ITEM, label="Prekė", minimum=1, maximum=999,
                  rules=[], page=None, status="R"))
    definitions = spec.get("rules")

    def literal(rule):
        return (isinstance(definitions, dict)
                and _digest(definitions.get(rule)) == RULE_SHA256[rule])

    def field(node, rule, **expected):
        return (_node(node, **expected, description=node.get("description")
                      if isinstance(node, dict) else None, scalar=True)
                and _digest(node["description"]) == DESCRIPTION_SHA256[rule])

    description_bound = (
        common and literal(R911)
        and field(targets[R911], R911, path=ITEM + ".descriptionOfGoods",
                  label="Prekės aprašymas", minimum=1, maximum=1,
                  rules=["R580LT", R911], page=141, status="R",
                  de="18 05 000 000",
                  facets={"base": "string", "maxLength": "512",
                          "pattern": [r"\S(.|\r|\n)*\S|\S"]}))
    marks_bound = (
        common and literal(R925)
        and _node(packaging, path=ITEM + ".Packaging", label="Pakuotė",
                  minimum=1, maximum=99, rules=[], page=149, status="R")
        and field(targets[R925], R925, path=ITEM + ".Packaging.shippingMarks",
                  label="Ženklai ir numeriai", minimum=0, maximum=1,
                  rules=["R580LT", R925, "R927LT"], page=149, status="O",
                  de="18 06 054 000", facets={"base": "string", "maxLength": "512"}))
    information_bound = (
        common and literal(R931)
        and _node(information, path=ITEM + ".AdditionalInformation",
                  label="Papildoma informacija", minimum=0, maximum=99,
                  rules=[], page=None, status="O")
        and field(targets[R931], R931, path=ITEM + ".AdditionalInformation.text",
                  label="Paaiškinimas", minimum=0, maximum=1,
                  rules=["R580LT", R931, "R1234LT"], page=143, status="O",
                  de="12 02 009 000",
                  facets={"base": "string", "maxLength": "512",
                          "pattern": [r"\S(.|\r|\n)*\S|\S"]}))
    return {R911: description_bound, R925: marks_bound,
            R931: information_bound}, targets


def validate_transition_length_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    """Emit pending only for long supplied text or ambiguous/drifted supplied text."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound, targets = _bindings(spec)
    conditions = []

    def emit(parent, parent_path, tag, rule, page, ambiguous):
        leaves = rows(parent, tag)
        for index, leaf in enumerate(leaves, 1):
            raw = leaf.get("text")
            if isinstance(raw, str) and raw == "":
                continue
            trusted = (bound[rule] and not ambiguous and len(leaves) == 1
                       and not leaf.get("children") and _valid_raw(raw))
            if trusted and len(raw) <= LIMITS[rule]:
                continue
            reason = (f"Įvestas tekstas viršija {LIMITS[rule]} ženklų ribą, kuri taikoma "
                      "tik kai muitinės validationDate <= TPendDate. Autoritetingas "
                      "taikymo kontekstas nežinomas; ilgio klaida nenuspręsta."
                      if trusted else DRIFT_REASON)
            conditions.append({
                "path": parent_path + f"/{tag}[{index}]",
                "label": targets[rule]["label"] if trusted else tag,
                "de": targets[rule].get("de") if trusted else None,
                "rules": [rule], "status": "pending", "reason": reason,
                "source_pages": [page] if trusted else [],
            })

    shipments = rows(tree, "GoodsShipment")
    for shipment_index, shipment in enumerate(shipments, 1):
        shipment_path = f"Declaration/GoodsShipment[{shipment_index}]"
        items = rows(shipment, "GoodsItem")
        for item_index, item in enumerate(items, 1):
            item_path = shipment_path + f"/GoodsItem[{item_index}]"
            ambiguous = len(shipments) != 1
            emit(item, item_path, "descriptionOfGoods", R911, 141, ambiguous)
            for package_index, package in enumerate(rows(item, "Packaging"), 1):
                emit(package, item_path + f"/Packaging[{package_index}]",
                     "shippingMarks", R925, 149, ambiguous)
            for info_index, info in enumerate(rows(item, "AdditionalInformation"), 1):
                emit(info, item_path + f"/AdditionalInformation[{info_index}]",
                     "text", R931, 143, ambiguous)
    return [], conditions, {"rules": [R911, R925, R931],
                            "complete": False, "notes": [NOTE]}
