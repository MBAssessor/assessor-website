"""Pending-only IE515 departure transport rules that need customs TPendDate.

This diagnostic does not choose a transition branch or validate code lists.
"""

from hashlib import sha256

from app.services.ex_goods_validation import rows


R773 = "R773LT"
R776 = "R776LT"
R777 = "R777LT"
RULE_SHA256 = {
    R773: "b259ae9c963b317edb43a4ad80eefaaa007232a127e9e933ccce8a1d44070127",
    R776: "714a3ea4a9cf697617fe6f01c2bc5e0d0e02487ad7a0862d2af274b0aad3f414",
    R777: "97c5d705fc34acc642bc4ab93d9da9b358856d7b82492799c80dd4e804b10fee",
}
DESCRIPTION_SHA256 = {
    "typeOfIdentification": "dbaf6430bac4ec49781f619ff9eb36335a04d627486d69b87aa2f2c10c41fa7e",
    "identificationNumber": "d7c0a289cf59d002a930e11713c6454391dfa1c6771b1dd789ed2212eb6d3bd0",
    "nationality": "8fb1b6a148c218138d7ce8a6c9babf02e3b63fdff61ab066107299ea212d338e",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
CONSIGNMENT = SHIPMENT + ".Consignment"
MEANS = CONSIGNMENT + ".DepartureTransportMeans"
CASE_TYPES = frozenset(("10", "20", "21", "30", "31", "40", "41", "80"))
NOTE = ("R773LT, R776LT ir R777LT rodo tik faktiškai naudojamos išvykimo "
        "transporto priemonės neišspręstas pereinamojo laikotarpio sąlygas. "
        "Reikia autoritetingų muitinės validationDate ir TPendDate; ši patikra "
        "nepaverčia kodo, reikšmės ar deklaracijos tinkama pateikti.")
REQUIRED_REASON = ("Po TPendDate šis išvykimo transporto priemonės laukas būtų "
                   "privalomas, tačiau autoritetinga muitinės validationDate ir "
                   "TPendDate nežinomos; privalomumas lieka nenustatytas.")
CASE_REASON = ("Po TPendDate nurodyto tipo identifikavimo numeryje mažosios "
               "raidės būtų neleidžiamos, tačiau autoritetinga muitinės "
               "validationDate ir TPendDate nežinomos; draudimas nenuspręstas.")
TYPE_REASON = ("Įvestame identifikavimo numeryje yra mažųjų raidžių, bet "
               "identifikavimo tipas nėra vienareikšmiškai patvirtintas; "
               "pereinamojo laikotarpio taisyklės taikymas nenustatytas.")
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
    found = [item for item in parent["children"]
             if isinstance(item, dict) and item.get("tag") == tag]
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
    consignment = _one(shipment, "Consignment")
    means = _one(consignment, "DepartureTransportMeans")
    fields = {tag: _one(means, tag)
              for tag in ("typeOfIdentification", "identificationNumber", "nationality")}
    definitions = spec.get("rules")
    literal = {rule: (isinstance(definitions, dict)
                      and _digest(definitions.get(rule)) == digest)
               for rule, digest in RULE_SHA256.items()}
    common = (spec.get("record_type") == "EX"
              and _node(root, path=ROOT, label="Deklaracija", minimum=1,
                        maximum=1, rules=[], page=124, status="R")
              and _node(shipment, path=SHIPMENT, label="Prekių siunta", minimum=1,
                        maximum=1, rules=[], page=None, status="R")
              and _node(consignment, path=CONSIGNMENT, label="Krovinys", minimum=1,
                        maximum=1, rules=[], page=133, status="R")
              and _node(means, path=MEANS, label="Transporto priemonė išvykstant",
                        minimum=0, maximum=999, rules=[], page=None, status="O"))
    type_bound = (common and literal[R773]
                  and _node(fields["typeOfIdentification"],
                            path=MEANS + ".typeOfIdentification",
                            label="Identifikavimo rūšis", minimum=0, maximum=1,
                            rules=[R773], page=138, status="O",
                            de="19 05 061 000", facets={"base": "string", "length": "2"},
                            codelist="467COM", description="typeOfIdentification",
                            scalar=True))
    number_bound = (common and literal[R776]
                    and _node(fields["identificationNumber"],
                              path=MEANS + ".identificationNumber",
                              label="Identifikavimo numeris / EORI", minimum=1,
                              maximum=1, rules=["R580LT", R776], page=139,
                              status="R", de="19 05 017 000",
                              facets={"base": "string", "maxLength": "35",
                                      "pattern": [r"\S(.|\r|\n)*\S|\S"]},
                              description="identificationNumber", scalar=True))
    nationality_bound = (common and literal[R777]
                         and _node(fields["nationality"],
                                   path=MEANS + ".nationality", label="Registracijos šalis",
                                   minimum=0, maximum=1, rules=[R777], page=139,
                                   status="O", de="19 05 062 000",
                                   facets={"base": "string", "length": "2"},
                                   codelist="500COM", description="nationality", scalar=True))
    return {R773: type_bound, R776: number_bound, R777: nationality_bound}, fields


def _valid_raw(raw):
    if not isinstance(raw, str):
        return False
    return all((ordinal in (9, 10, 13) or 32 <= ordinal <= 0xD7FF
                or 0xE000 <= ordinal <= 0xFFFD
                or 0x10000 <= ordinal <= 0x10FFFF)
               and ordinal not in (0xFFFE, 0xFFFF)
               for ordinal in map(ord, raw))


def _blank(raw):
    return isinstance(raw, str) and not raw.strip()


def validate_transition_transport_context(spec, tree, existing_issues=(), unavailable_lists=()):
    """Expose unresolved field-level TP context without deciding rule outcomes."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound, fields = _bindings(spec)
    conditions = []

    def emit(path, tag, rule, page, trusted, reason):
        schema = fields[tag]
        conditions.append({
            "path": path,
            "label": schema["label"] if trusted else tag,
            "de": schema.get("de") if trusted else None,
            "rules": [rule], "status": "pending",
            "reason": reason,
            "source_pages": [page] if trusted else [],
        })

    shipments = rows(tree, "GoodsShipment")
    for shipment_index, shipment in enumerate(shipments, 1):
        sp = f"Declaration/GoodsShipment[{shipment_index}]"
        consignments = rows(shipment, "Consignment")
        for consignment_index, consignment in enumerate(consignments, 1):
            cp = sp + f"/Consignment[{consignment_index}]"
            for means_index, means in enumerate(rows(consignment, "DepartureTransportMeans"), 1):
                mp = cp + f"/DepartureTransportMeans[{means_index}]"
                ambiguous_group = len(shipments) != 1 or len(consignments) != 1
                types = rows(means, "typeOfIdentification")
                nationalities = rows(means, "nationality")
                numbers = rows(means, "identificationNumber")
                for tag, leaves, rule, page in (
                    ("typeOfIdentification", types, R773, 138),
                    ("nationality", nationalities, R777, 139),
                ):
                    if not leaves:
                        emit(mp + f"/{tag}[1]", tag, rule, page,
                             bound[rule] and not ambiguous_group, REQUIRED_REASON)
                    else:
                        for index, leaf in enumerate(leaves, 1):
                            raw = leaf.get("text")
                            trusted = (bound[rule] and not ambiguous_group
                                       and len(leaves) == 1 and not leaf.get("children")
                                       and _valid_raw(raw))
                            if _blank(raw):
                                emit(mp + f"/{tag}[{index}]", tag, rule, page,
                                     trusted, REQUIRED_REASON)
                            elif not trusted:
                                emit(mp + f"/{tag}[{index}]", tag, rule, page,
                                     False, DRIFT_REASON)

                type_raw = types[0].get("text") if len(types) == 1 else None
                type_trusted = (bound[R773] and len(types) == 1
                                and not types[0].get("children") and _valid_raw(type_raw)
                                and type_raw == type_raw.strip()
                                and len(type_raw) == 2 and type_raw.isascii()
                                and type_raw.isdigit())
                for index, number in enumerate(numbers, 1):
                    raw = number.get("text")
                    duplicate_source = len(numbers) != 1 or len(types) > 1
                    if duplicate_source:
                        emit(mp + f"/identificationNumber[{index}]",
                             "identificationNumber", R776, 139, False, DRIFT_REASON)
                        continue
                    # An uppercase/numeric value is independent of the TP branch.
                    if not isinstance(raw, str) or not any(char.islower() for char in raw):
                        if not _valid_raw(raw):
                            emit(mp + f"/identificationNumber[{index}]",
                                 "identificationNumber", R776, 139, False, DRIFT_REASON)
                        continue
                    trusted = (bound[R776] and bound[R773] and not ambiguous_group
                               and len(numbers) == 1 and not number.get("children")
                               and _valid_raw(raw) and type_trusted)
                    if trusted and type_raw not in CASE_TYPES:
                        continue
                    reason = CASE_REASON if trusted else TYPE_REASON
                    emit(mp + f"/identificationNumber[{index}]",
                         "identificationNumber", R776, 139, trusted, reason)
    return [], conditions, {"rules": [R773, R776, R777],
                            "complete": False, "notes": [NOTE]}
