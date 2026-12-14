"""Unresolved AIS e-AD validity and cross-declaration reuse for IE515.

Local ARC/UBR syntax, a current-draft search, or an absent local collision is
not an AIS validity or other-export-declaration history check.
"""

from hashlib import sha256

from app.services.ex_goods_validation import rows


R1040 = "R1040LT"
R1041 = "R1041LT"
RULE_SHA256 = {
    R1040: "b04927639bb07f42e73b7ebf9fd7483b233148e4c8b15acda63e02001f4c8004",
    R1041: "b4d6b817a45335f473c3cb41946013e401c894535e1560913d256b632b05aaf8",
}
DESCRIPTION_SHA256 = {
    "type": "48505ee09cb35dbd1ff4af49667c77b4a24f1f6735c8a0a407a9fabba30cc3f9",
    "referenceNumber": "2beae97a8ab126e2ff2ad8c2e715612514e3e1719e05d4cd48efbf6a2caa6d09",
    "goodsItemIdentifier": "52818d42a1266fa0079620a27e8571957a00e6a58f2a4d506a962a646d72c377",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
DOCUMENT = ITEM + ".PreviousDocument"
EMCS = frozenset(("C651", "C658"))
REASONS = {
    R1040: ("R1040LT: tikras e-AD arba fallback e-AD ARC ir UBR galiojimas "
            "AIS sistemoje nepatikrintas. Vietinis R1043 formatas jo neįrodo."),
    R1041: ("R1041LT: to paties tipo, ARC ir UBR naudojimas kitose eksporto "
            "deklaracijose, atsižvelgiant į jų būsenas, nepatikrintas. "
            "Vietinių dabartinės bylos įrašų nebuvimas nėra šio fakto įrodymas."),
}
AMBIGUOUS = ("C651/C658 rūšies arba vietinio taisyklės / schemos ryšio "
             "dviprasmybė; AIS galiojimo ar kitų deklaracijų istorijos faktas "
             "nepatvirtintas, šaltinio puslapis nepriskirtas.")
NOTE = ("R1040LT ir R1041LT yra atskiros faktiškai įvestų C651/C658 prekės "
        "ankstesnių dokumentų AIS galiojimo bei kitų eksporto deklaracijų "
        "naudojimo prievolės. Nei ARC/UBR formatas, nei vietinių įrašų paieška "
        "nesuteikia teigiamo atsakymo ar pateikimo parengties.")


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
    matches = [child for child in parent["children"]
               if isinstance(child, dict) and child.get("tag") == tag]
    return matches[0] if len(matches) == 1 else None


def _node(node, *, path, label, minimum, maximum, rules, page, status,
          de=None, facets=None, codelist=None, description="", scalar=False):
    return (isinstance(node, dict)
            and node.get("path") == path and node.get("label") == label
            and type(node.get("min")) is int and node["min"] == minimum
            and type(node.get("max")) is int and node["max"] == maximum
            and node.get("rules") == rules
            and ((page is None and node.get("source_page") is None)
                 or (type(node.get("source_page")) is int and node["source_page"] == page))
            and node.get("status") == status and node.get("system") is False
            and node.get("de") == de and node.get("facets") == facets
            and node.get("codelist") == codelist
            and _digest(node.get("description")) ==
                (DESCRIPTION_SHA256[description] if description else _digest(""))
            and (not scalar or node.get("children") == []))


def _binding(spec):
    root = spec.get("tree")
    shipment = _one(root, "GoodsShipment")
    item = _one(shipment, "GoodsItem")
    document = _one(item, "PreviousDocument")
    kind = _one(document, "type")
    reference = _one(document, "referenceNumber")
    identifier = _one(document, "goodsItemIdentifier")
    definitions = spec.get("rules")
    literal = (isinstance(definitions, dict)
               and all(_digest(definitions.get(rule)) == RULE_SHA256[rule]
                       for rule in (R1040, R1041)))
    bound = (
        spec.get("record_type") == "EX" and literal
        and _node(root, path=ROOT, label="Deklaracija", minimum=1,
                  maximum=1, rules=[], page=124, status="R")
        and _node(shipment, path=SHIPMENT, label="Prekių siunta", minimum=1,
                  maximum=1, rules=[], page=None, status="R")
        and _node(item, path=ITEM, label="Prekė", minimum=1,
                  maximum=999, rules=[], page=None, status="R")
        and _node(document, path=DOCUMENT, label="Ankstesnis dokumentas",
                  minimum=0, maximum=99, rules=[], page=None, status="O")
        and _node(kind, path=DOCUMENT + ".type", label="Rūšies kodas",
                  minimum=1, maximum=1, rules=[R1041], page=142, status="R",
                  de="12 01 002 000", facets={"base": "string", "length": "4"},
                  codelist="444COM", description="type", scalar=True)
        and _node(reference, path=DOCUMENT + ".referenceNumber",
                  label="Nuorodos numeris", minimum=1, maximum=1,
                  rules=["R580LT"], page=142, status="R",
                  de="12 01 001 000",
                  facets={"base": "string", "maxLength": "70",
                          "pattern": [r"\S(.|\r|\n)*\S|\S"]},
                  description="referenceNumber", scalar=True)
        and _node(identifier, path=DOCUMENT + ".goodsItemIdentifier",
                  label="Prekės numeris ankstesniame dokumente", minimum=0,
                  maximum=1, rules=["R581LT", R1040, R1041, "R1043LT"],
                  page=143, status="O", de="12 01 007 000",
                  facets={"base": "integer", "totalDigits": "5",
                          "minExclusive": "0"},
                  description="goodsItemIdentifier", scalar=True))
    return bound, {"referenceNumber": reference,
                   "goodsItemIdentifier": identifier}


def validate_excise_external_context(spec, tree, existing_issues=(), unavailable_lists=()):
    """Report external unknowns for exact raw C651/C658 document occurrences."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound, schemas = _binding(spec)
    invalid = {issue.get("path") for issue in existing_issues
               if isinstance(issue, dict) and isinstance(issue.get("path"), str)}
    conditions = []
    shipments = rows(tree, "GoodsShipment")
    for shipment_index, shipment in enumerate(shipments, 1):
        shipment_path = f"Declaration/GoodsShipment[{shipment_index}]"
        for item_index, item in enumerate(rows(shipment, "GoodsItem"), 1):
            item_path = shipment_path + f"/GoodsItem[{item_index}]"
            for document_index, document in enumerate(rows(item, "PreviousDocument"), 1):
                document_path = item_path + f"/PreviousDocument[{document_index}]"
                types = rows(document, "type")
                # A duplicate containing an exact candidate is unresolved. A
                # different/trimmed code never becomes a C651/C658 fallback.
                if not any(type_row.get("text") in EMCS
                           for type_row in types if isinstance(type_row.get("text"), str)):
                    continue
                type_path = document_path + "/type[1]"
                unambiguous = (bound and len(shipments) == 1 and len(types) == 1
                               and types[0].get("text") in EMCS
                               and not types[0].get("children")
                               and type_path not in invalid
                               and document_path + "/type" not in invalid)
                for field, page in (("referenceNumber", 142),
                                    ("goodsItemIdentifier", 143)):
                    target_rows = rows(document, field)
                    for occurrence in range(1, len(target_rows) + 1) if target_rows else (1,):
                        target = target_rows[occurrence - 1] if target_rows else None
                        trusted = (unambiguous and len(target_rows) <= 1
                                   and (target is None or not target.get("children")))
                        for rule in (R1040, R1041):
                            conditions.append({
                                "path": document_path + f"/{field}[{occurrence}]",
                                "label": schemas[field]["label"] if trusted else field,
                                "de": schemas[field].get("de") if trusted else None,
                                "rules": [rule], "status": "pending",
                                "reason": REASONS[rule] if trusted else AMBIGUOUS,
                                "source_pages": [page] if trusted else [],
                            })
    return [], conditions, {"rules": [R1040, R1041],
                            "complete": False, "notes": [NOTE]}
