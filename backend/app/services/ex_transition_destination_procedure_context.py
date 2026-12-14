"""Pending-only IE515 destination/procedure rules requiring customs TPendDate.

This adapter never queries 491COM, chooses a transition branch, or certifies a
country/procedure code. It only reports concrete unresolved draft occurrences.
"""

from hashlib import sha256

from app.services.ex_goods_validation import rows


R742 = "R742LT"
R912 = "R912LT"
RULE_SHA256 = {
    R742: "5a368142f51d35da407599d1c0b88c5897951cda6911a2801840679be1569ed9",
    R912: "62be7529345100a7d757fb6d8f86fd8b076dc528355f0d8d09bb9e2fe4252f71",
}
DESCRIPTION_SHA256 = {
    "declarationType": "a4ced895cc9e53100ad1fdf87a1a1128926378ad00e02cfae0a21a4e6afbe6f8",
    "countryOfDestination": "4f776bab945c3e5f528795db97105858ccc768693e710bcd69af7ea0839c4968",
    "requestedProcedure": "25e1bf6fa4f2c10dd3434234eb1927ca02808b1228d11e96547cdc02656d4e82",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
PROCEDURE = ITEM + ".Procedure"
INCLUDED = frozenset(("AD", "SM", "DE", "IT"))
EXCLUDED = frozenset(("QQ", "QR", "QV"))
POST_ALLOWED = {"EX": frozenset(("10", "11", "21", "22", "23", "31")),
                "CO": frozenset(("10", "76", "77"))}
POST_COMMON = POST_ALLOWED["EX"] & POST_ALLOWED["CO"]
NOTE = ("R742LT vertina tik faktiškai įvestų prekių paskirties šalių galimą "
        "mišrų rinkinį; 491COM narystė ir muitinės validationDate / TPendDate "
        "nepatvirtintos. R912LT nurodo tik galimą prašomos procedūros ribojimą "
        "po TPendDate. Nė vienas nutylėtas pending nėra kodo PASS ar pateikimo parengtis.")
R742_REASON = ("Skirtingų prekių paskirties šalių priklausymas R742LT aprašytam "
               "491COM rinkiniui (su pažodinėmis įtrauktimis / išimtimis) ir "
               "muitinės validationDate / TPendDate nepatvirtinti; mišraus "
               "rinkinio apribojimas nenuspręstas.")
R912_REASON = ("Įvesta prašoma procedūra gali neatitikti R912LT ribojimo po "
               "TPendDate, tačiau autoritetinga muitinės validationDate / "
               "TPendDate nežinomos; kodo galiojimas nenuspręstas.")
UNKNOWN_SELECTOR = ("Deklaracijos tipo arba prašomos procedūros reikšmė "
                    "dviprasmė; R912LT taikymo šaka ir muitinės TPendDate "
                    "nenustatyti, kodo galiojimas nepatvirtintas.")
DRIFT_REASON = ("Taisyklės aprašas, lauko schemos ryšys arba įvesta reikšmė "
                "dviprasmė; pereinamojo laikotarpio sąlyga lieka pending "
                "be patvirtinto lauko šaltinio puslapio.")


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
          de=None, facets=None, codelist=None, description="", scalar=False):
    return (isinstance(node, dict) and node.get("path") == path
            and node.get("label") == label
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


def _bindings(spec):
    root = spec.get("tree")
    shipment = _one(root, "GoodsShipment")
    item = _one(shipment, "GoodsItem")
    procedure = _one(item, "Procedure")
    fields = {
        "declarationType": _one(root, "declarationType"),
        "countryOfDestination": _one(item, "countryOfDestination"),
        "requestedProcedure": _one(procedure, "requestedProcedure"),
    }
    definitions = spec.get("rules")
    literal = {rule: (isinstance(definitions, dict)
                      and _digest(definitions.get(rule)) == digest)
               for rule, digest in RULE_SHA256.items()}
    common = (spec.get("record_type") == "EX"
              and _node(root, path=ROOT, label="Deklaracija", minimum=1,
                        maximum=1, rules=[], page=124, status="R")
              and _node(shipment, path=SHIPMENT, label="Prekių siunta",
                        minimum=1, maximum=1, rules=[], page=None, status="R")
              and _node(item, path=ITEM, label="Prekė", minimum=1,
                        maximum=999, rules=[], page=None, status="R"))
    country_bound = (
        common and literal[R742]
        and _node(fields["countryOfDestination"],
                  path=ITEM + ".countryOfDestination", label="Paskirties šalis",
                  minimum=0, maximum=1,
                  rules=["R740LT", R742, "R743LT", "R744LT"],
                  page=140, status="O", de="16 03 000 000",
                  facets={"base": "string", "length": "2"},
                  codelist="419COM", description="countryOfDestination",
                  scalar=True))
    procedure_bound = (
        common and literal[R912]
        and _node(fields["declarationType"], path=ROOT + ".declarationType",
                  label="Deklaracijos tipas", minimum=1, maximum=1,
                  rules=["R971LT"], page=124, status="R",
                  de="11 01 000 000",
                  facets={"base": "string", "maxLength": "5"},
                  codelist="426COM", description="declarationType", scalar=True)
        and _node(procedure, path=PROCEDURE, label="Procedūra", minimum=1,
                  maximum=1, rules=[], page=141, status="R")
        and _node(fields["requestedProcedure"],
                  path=PROCEDURE + ".requestedProcedure",
                  label="Prašoma procedūra", minimum=1, maximum=1,
                  rules=[R912, "R971LT", "R1163LT", "R1212LT", "R1221LT"],
                  page=142, status="R", de="11 09 001 000",
                  facets={"base": "string", "length": "2"},
                  codelist="446COM", description="requestedProcedure",
                  scalar=True))
    return {R742: country_bound, R912: procedure_bound}, fields


def _raw_code(node):
    raw = node.get("text") if isinstance(node, dict) else None
    if (not isinstance(raw, str) or len(raw) != 2 or not raw.isascii()
            or not raw.isalnum()
            or (any(char.isalpha() for char in raw) and not raw.isupper())
            or node.get("children")):
        return None
    return raw


def _supplied(row):
    if not isinstance(row, dict) or "text" not in row:
        return False
    raw = row["text"]
    return raw != "" if isinstance(raw, str) else raw is not None


def validate_transition_destination_procedure_context(spec, tree, existing_issues=(), unavailable_lists=()):
    """Emit only potentially impactful, actually supplied R742/R912 gaps."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound, schema = _bindings(spec)
    conditions = []

    def emit(path, tag, rule, page, trusted, reason):
        field = schema[tag]
        conditions.append({
            "path": path, "label": field["label"] if trusted else tag,
            "de": field.get("de") if trusted else None,
            "rules": [rule], "status": "pending", "reason": reason,
            "source_pages": [page] if trusted else [],
        })

    shipments = rows(tree, "GoodsShipment")
    countries = []
    procedures = []
    declaration_types = rows(tree, "declarationType")
    selector = (_raw_code(declaration_types[0])
                if len(declaration_types) == 1 else None)
    selector_ambiguous = len(declaration_types) != 1 or selector not in POST_ALLOWED
    selector_malformed = (len(declaration_types) > 1 or
                          len(declaration_types) == 1 and selector is None)
    for ship_index, shipment in enumerate(shipments, 1):
        sp = f"Declaration/GoodsShipment[{ship_index}]"
        items = rows(shipment, "GoodsItem")
        for item_index, item in enumerate(items, 1):
            ip = sp + f"/GoodsItem[{item_index}]"
            country_rows = rows(item, "countryOfDestination")
            for country_index, country in enumerate(country_rows, 1):
                if _supplied(country):
                    countries.append((ip + f"/countryOfDestination[{country_index}]",
                                      _raw_code(country),
                                      (bound[R742] and len(shipments) == 1
                                       and len(country_rows) == 1)))
            procedure_groups = rows(item, "Procedure")
            for group_index, group in enumerate(procedure_groups, 1):
                procedure_rows = rows(group, "requestedProcedure")
                for proc_index, proc in enumerate(procedure_rows, 1):
                    if _supplied(proc):
                        procedures.append((ip + f"/Procedure[{group_index}]"
                                           f"/requestedProcedure[{proc_index}]",
                                           _raw_code(proc),
                                           (bound[R912] and len(shipments) == 1
                                            and len(procedure_groups) == 1
                                            and len(procedure_rows) == 1)))

    distinct = {code for _, code, _ in countries}
    country_drift = any(not trusted or code is None for _, code, trusted in countries)
    if country_drift:
        for path, _, _ in countries:
            emit(path, "countryOfDestination", R742, 140, False, DRIFT_REASON)
    elif len(distinct) > 1:
        membership = {code: ("in" if code in INCLUDED else
                             "out" if code in EXCLUDED else "unknown")
                      for code in distinct}
        values = set(membership.values())
        if not values <= {"in"} and not values <= {"out"}:
            # Explicitly included/excluded values make only their opposite or
            # unknown peers impactful. Without a proven trigger, every distinct
            # supplied country can affect the outcome.
            implicated = {"out", "unknown"} if "in" in values else values
            for path, code, _ in countries:
                if membership[code] in implicated:
                    emit(path, "countryOfDestination", R742, 140, True, R742_REASON)

    for path, code, trusted in procedures:
        if not trusted or selector_malformed:
            emit(path, "requestedProcedure", R912, 142, False, DRIFT_REASON)
        elif selector_ambiguous:
            if code not in POST_COMMON:
                emit(path, "requestedProcedure", R912, 142, False, UNKNOWN_SELECTOR)
        elif code is None:
            emit(path, "requestedProcedure", R912, 142, False, UNKNOWN_SELECTOR)
        elif code not in POST_ALLOWED[selector]:
            emit(path, "requestedProcedure", R912, 142, True, R912_REASON)
    return [], conditions, {"rules": [R742, R912],
                            "complete": False, "notes": [NOTE]}
