"""Raw IE515 R1143LT/R940LT checks pinned to the retained v3.10 profile.

The official prose and the extracted R940LT regex differ at its first class.
The actual cdmSTypes.xsd and IE515 profile both use ``[!-~]``. This module
uses that exact schema expression and leaves requiredness to structural checks.
"""

from hashlib import sha256


R1143 = "R1143LT"
R940 = "R940LT"
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
CONSIGNMENT = SHIPMENT + ".Consignment"
AUTH = ROOT + ".Authorisation"
ITEM_AUTH = ITEM + ".Authorisation"
EQUIPMENT = CONSIGNMENT + ".TransportEquipment"
PATTERN_1143 = "[ -~]{1,35}"
PATTERN_940 = "[!-~][ -~]{1,}[!-~]|[!-~]{1,2}"
DESCRIPTION_SHA = {
    AUTH: "8b160c67ab6554d7be30fca0ba84e1357dc5e352ba9f58825fd2277fed38bb25",
    ITEM_AUTH: "849b771e4722008a214408582933d1679671978ef5439a11044542c7aec1e6b5",
    EQUIPMENT: "3d21fe349ba3fc917c1597d3647e58153fce7ea8227088eb48036c79529b11b8",
}
NOTE = ("Tik R1143LT ir R940LT žalių IE515 laukų leksika; privalomumas, "
        "kontekstas, pilnas XML ir pateikimo parengtis vertinami atskirai. "
        "R940LT PDF ištraukos pirmoji klasė skiriasi nuo faktinio v3.10 XSD; "
        "čia taikomas XSD ir profilio [!-~] intervalas.")
DRIFT = ("Neatitinka užfiksuotas v3.10 schemos ryšys arba lauko struktūra "
         "dviprasmė; leksikos išvada nenustatyta.")


def _rows(node, tag):
    children = node.get("children") if isinstance(node, dict) else None
    return [child for child in children if isinstance(child, dict)
            and child.get("tag") == tag] if isinstance(children, list) else []


def _one(node, tag):
    found = _rows(node, tag)
    return found[0] if len(found) == 1 else None


def _group(node, path, minimum, maximum, rules, page):
    return (isinstance(node, dict) and node.get("path") == path
            and type(node.get("min")) is int and node["min"] == minimum
            and type(node.get("max")) is int and node["max"] == maximum
            and node.get("rules") == rules and node.get("source_page") == page
            and node.get("status") == ("R" if minimum else "O")
            and node.get("system") is False
            and isinstance(node.get("children"), list))


def _field(node, parent, tag, page, rule, max_length):
    expected = (["R729LT"] if rule == R1143 else ["R753LT"])
    pattern = PATTERN_1143 if rule == R1143 else PATTERN_940
    description = node.get("description") if isinstance(node, dict) else None
    try:
        description_sha = sha256(description.encode("utf-8")).hexdigest()
    except (AttributeError, UnicodeError):
        description_sha = None
    return (isinstance(node, dict) and node.get("path") == parent + "." + tag
            and node.get("label") == ("Nuorodos numeris" if rule == R1143 else tag)
            and type(node.get("min")) is int and node["min"] == (1 if rule == R1143 else 0)
            and type(node.get("max")) is int and node["max"] == 1
            and node.get("rules") == expected and node.get("source_page") == page
            and node.get("de") == ("12 12 001 000" if rule == R1143 else "19 07 063 000")
            and node.get("status") == ("R" if rule == R1143 else "O")
            and node.get("system") is False and node.get("codelist") is None
            and node.get("facets") == {"base": "string", "maxLength": str(max_length),
                                        "pattern": [pattern]}
            and node.get("children") == [] and description_sha == DESCRIPTION_SHA[parent])


def _bindings(spec):
    if not isinstance(spec, dict):
        return {AUTH: False, ITEM_AUTH: False, EQUIPMENT: False}, {}
    root = spec.get("tree")
    shipment = _one(root, "GoodsShipment")
    item = _one(shipment, "GoodsItem")
    consignment = _one(shipment, "Consignment")
    parents = {AUTH: _one(root, "Authorisation"),
               ITEM_AUTH: _one(item, "Authorisation"),
               EQUIPMENT: _one(consignment, "TransportEquipment")}
    source_files = spec.get("source_files")
    source_files = source_files if isinstance(source_files, dict) else {}
    root_ok = (spec.get("id") == "ex-ie515-3.10" and spec.get("record_type") == "EX"
               and spec.get("message") == "IE515" and spec.get("version") == "3.10"
               and spec.get("volume") == "III"
               and source_files.get("IE515.xsd") ==
                   "e42c98b390a3d8d4e5aecb3fb71bb2702426ee6fdec0f5ea41024511433c1054"
               and source_files.get("cdmSTypes.xsd") ==
                   "4f5b1959a138fcc3c9a6b3fdaf467e15b509034f7c9588734af85845859eebd4"
               and _group(root, ROOT, 1, 1, [], 124)
               and _group(shipment, SHIPMENT, 1, 1, [], None))
    item_ok = _group(item, ITEM, 1, 999, [], None)
    consignment_ok = _group(consignment, CONSIGNMENT, 1, 1, [], 133)
    layouts = {
        AUTH: (root_ok and _group(parents[AUTH], AUTH, 0, 9, [], None),
               "referenceNumber", 125, R1143, 35),
        ITEM_AUTH: (root_ok and item_ok and _group(parents[ITEM_AUTH], ITEM_AUTH,
                                                   0, 9, ["R614LT", "R1233LT"], 145),
                    "referenceNumber", 146, R1143, 35),
        EQUIPMENT: (root_ok and consignment_ok and _group(parents[EQUIPMENT],
                                                           EQUIPMENT, 0, 9999, [], None),
                    "containerIdentificationNumber", 139, R940, 17),
    }
    fields = {path: _one(parents[path], layout[1]) for path, layout in layouts.items()}
    bound = {path: bool(layout[0] and _field(fields[path], path, *layout[1:]))
             for path, layout in layouts.items()}
    return bound, fields


def _supplied(leaf):
    if not isinstance(leaf, dict):
        return False
    if "text" not in leaf:
        return True  # Malformed explicit field needs a pending condition.
    value = leaf["text"]
    return value != "" if isinstance(value, str) else value is not None


def _invalid(raw, rule):
    if not 1 <= len(raw) <= (35 if rule == R1143 else 17):
        return True
    if any(not " " <= char <= "~" for char in raw):
        return True
    return rule == R940 and (raw[0] == " " or raw[-1] == " ")


def validate_additional_lexical(spec, tree, existing_issues=(), unavailable_lists=()):
    """Return (issues, conditions, incomplete coverage) without changing inputs."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound, fields = _bindings(spec)
    issues, conditions = [], []

    def visit(parent, prefix, tag, binding, rule, pages, ambiguous=False):
        leaves = _rows(parent, tag)
        for index, leaf in enumerate(leaves, 1):
            if not _supplied(leaf):
                continue
            path = prefix + f"/{tag}[{index}]"
            raw = leaf.get("text")
            trusted = (bound[binding] and not ambiguous and len(leaves) == 1
                       and isinstance(raw, str) and leaf.get("children") == []
                       and set(leaf) <= {"tag", "text", "children"})
            field = fields[binding] if trusted else None
            condition = {
                "path": path, "label": field["label"] if trusted else tag,
                "de": field.get("de") if trusted else None, "rules": [rule],
                "status": "constraint" if trusted else "pending",
                "reason": ("Tikrinama nekeičiama ASCII/XSD lauko reikšmė."
                           if trusted else DRIFT),
                "source_pages": pages if trusted else [],
            }
            conditions.append(condition)
            if trusted and _invalid(raw, rule):
                issues.append({key: condition[key] for key in
                               ("path", "label", "de", "rules", "source_pages")}
                              | {"message": ("R1143LT leidžia 1–35 ASCII tarpo–~ "
                                               "simbolius." if rule == R1143 else
                                               "R940LT leidžia 1–17 ASCII !–~ simbolių "
                                               "kraštuose, tarpą tik viduje."),
                                 "kind": "conditional"})

    if not isinstance(tree, dict):
        return issues, conditions, {"rules": [R1143, R940], "complete": False,
                                    "notes": [NOTE]}
    root_ambiguous = tree.get("tag") != "Declaration"
    authors = _rows(tree, "Authorisation")
    for index, author in enumerate(authors, 1):
        visit(author, f"Declaration/Authorisation[{index}]", "referenceNumber",
              AUTH, R1143, [125, 505], root_ambiguous or len(authors) > 9)
    shipments = _rows(tree, "GoodsShipment")
    for ship_index, shipment in enumerate(shipments, 1):
        sp = f"Declaration/GoodsShipment[{ship_index}]"
        ambiguous_ship = root_ambiguous or len(shipments) != 1
        items = _rows(shipment, "GoodsItem")
        for item_index, item in enumerate(items, 1):
            ip = sp + f"/GoodsItem[{item_index}]"
            authors = _rows(item, "Authorisation")
            for author_index, author in enumerate(authors, 1):
                visit(author, ip + f"/Authorisation[{author_index}]",
                      "referenceNumber", ITEM_AUTH, R1143, [146, 505],
                      ambiguous_ship or len(authors) > 9)
        consignments = _rows(shipment, "Consignment")
        for consignment_index, consignment in enumerate(consignments, 1):
            cp = sp + f"/Consignment[{consignment_index}]"
            equipment_rows = _rows(consignment, "TransportEquipment")
            for equipment_index, equipment in enumerate(equipment_rows, 1):
                visit(equipment, cp + f"/TransportEquipment[{equipment_index}]",
                      "containerIdentificationNumber", EQUIPMENT, R940,
                      [139, 477], ambiguous_ship or len(consignments) != 1
                      or len(equipment_rows) > 9999)
    return issues, conditions, {"rules": [R1143, R940], "complete": False,
                                "notes": [NOTE]}
