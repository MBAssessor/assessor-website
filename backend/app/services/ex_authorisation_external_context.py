"""Unresolved MPR EORI and MLS authorisation evidence for IE515 drafts.

This adapter reports only selected local catalogue links. It never queries
MPR/MLS, chooses an EORI holder, or infers a valid authorisation from syntax.
"""

from hashlib import sha256

from app.services.ex_goods_validation import rows


R647 = "R647LT"
R729 = "R729LT"
RULE_SHA256 = {
    R647: "876c8d2c087d0289eb6440d422a75fa53c672facd08829a39189d91459fb34d7",
    R729: "70fd26ad7fc461918c18a4ab7a976b7674e65003ee8d4e4c1fb351c7b32ddfc4",
}
DESCRIPTION_SHA256 = {
    "root_type": "7b08ddd6f2290c6ba1fa009ef116b2eb6e7d492fe4adaa1573b3b9dbf7f17700",
    "root_ref": "8b160c67ab6554d7be30fca0ba84e1357dc5e352ba9f58825fd2277fed38bb25",
    "root_holder": "fa1aa45882e435d0bb1a403ac72ca104b75b9156f7f398509941c66266794e40",
    "item_type": "baaddf70fb5d432b8bd948ef91d6f910124a6d138edae4d5f000c4610ddc8eae",
    "item_ref": "849b771e4722008a214408582933d1679671978ef5439a11044542c7aec1e6b5",
    "ship_doc_type": "d27a3283ae4590b7b3d36b31fb032b75b647634377584b1028c440cd781fa6c6",
    "ship_doc_ref": "e5de086d8a358d7a6e16e157715c5a436a48226d1557957c397e1acde6719922",
    "item_doc_type": "26e96214780bf5543a2964513a0faa149a016ebab352c3504ae2153242a742c7",
    "item_doc_ref": "956cf8a44e861acdcac108fb8759d0f5b2281e85cf823dafac1c65c071715541",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
R647_REASON = ("R647LT: faktiškai įvesto pagrindinio leidimo turėtojo EORI "
               "būsena MPR nepatikrinta. Vietinis R590 formatas nėra MPR atsakymas.")
R729_REASON = ("R729LT: nurodyto leidimo egzistavimas ir galiojimas MLS "
               "nepatikrinti; kai taikoma, EX leidimo turėtojo ryšys su Exporter "
               "arba Declarant EORI taip pat nepatvirtintas. C517/C518/C519 "
               "išimtis nepakeičia egzistavimo ir galiojimo patikros.")
DRIFT_REASON = ("Vietinis taisyklės aprašas, schemos ryšys arba pasirinkto "
                "dokumento rūšis dviprasmė; MPR/MLS faktas pending, šaltinio "
                "puslapis nepriskirtas.")
NOTE = ("R647LT taikomas tik įvestam Declaration.Authorisation.holderOfAuthorisation; "
        "R729LT apima naudojamų Authorisation numerius ir tik tiksliai įvesto "
        "9ED0 SupportingDocument numerius. MPR/MLS egzistavimo, galiojimo ir "
        "turėtojo ryšio faktai netikrinami; parengtis nepatvirtinama.")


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
    root_auth = _one(root, "Authorisation")
    item_auth = _one(item, "Authorisation")
    ship_doc = _one(shipment, "SupportingDocument")
    item_doc = _one(item, "SupportingDocument")
    definitions = spec.get("rules")
    def literal(rule):
        return (isinstance(definitions, dict)
                and _digest(definitions.get(rule)) == RULE_SHA256[rule])
    common = (
        spec.get("record_type") == "EX"
        and _node(root, path=ROOT, label="Deklaracija", minimum=1, maximum=1,
                  rules=[], page=124, status="R"))
    ship_bound = (common and _node(shipment, path=SHIPMENT, label="Prekių siunta",
                                    minimum=1, maximum=1, rules=[], page=None,
                                    status="R"))
    item_bound = (ship_bound and _node(item, path=ITEM, label="Prekė", minimum=1,
                                       maximum=999, rules=[], page=None, status="R"))
    root_auth_bound = (
        common and _node(root_auth, path=ROOT + ".Authorisation", label="Leidimas",
                         minimum=0, maximum=9, rules=[], page=None, status="O")
        and _node(_one(root_auth, "type"), path=ROOT + ".Authorisation.type",
                  label="Rūšies kodas", minimum=1, maximum=1,
                  rules=["R727LT", "R968LT"], page=125, status="R",
                  de="12 12 002 000", facets={"base": "string", "maxLength": "4"},
                  codelist="412COM", description="root_type", scalar=True))
    root_holder_bound = (
        root_auth_bound and literal(R647)
        and _node(_one(root_auth, "holderOfAuthorisation"),
                  path=ROOT + ".Authorisation.holderOfAuthorisation",
                  label="holderOfAuthorisation", minimum=0, maximum=1,
                  rules=["R590LT", R647], page=125, status="O",
                  de="12 12 080 000",
                  facets={"base": "string", "maxLength": "17",
                          "pattern": ["[A-Z]{2}[!-~]{1,15}"]},
                  description="root_holder", scalar=True))
    root_ref_bound = (
        root_auth_bound and literal(R729)
        and _node(_one(root_auth, "referenceNumber"),
                  path=ROOT + ".Authorisation.referenceNumber",
                  label="Nuorodos numeris", minimum=1, maximum=1,
                  rules=[R729], page=125, status="R", de="12 12 001 000",
                  facets={"base": "string", "maxLength": "35",
                          "pattern": ["[ -~]{1,35}"]},
                  description="root_ref", scalar=True))
    item_ref_bound = (
        item_bound and literal(R729)
        and _node(item_auth, path=ITEM + ".Authorisation", label="Leidimas",
                  minimum=0, maximum=9, rules=["R614LT", "R1233LT"],
                  page=145, status="O")
        and _node(_one(item_auth, "type"), path=ITEM + ".Authorisation.type",
                  label="Rūšies kodas", minimum=1, maximum=1, rules=[],
                  page=145, status="R", de="12 12 002 000",
                  facets={"base": "string", "maxLength": "4"},
                  codelist="486COM", description="item_type", scalar=True)
        and _node(_one(item_auth, "referenceNumber"),
                  path=ITEM + ".Authorisation.referenceNumber",
                  label="Nuorodos numeris", minimum=1, maximum=1,
                  rules=[R729], page=146, status="R", de="12 12 001 000",
                  facets={"base": "string", "maxLength": "35",
                          "pattern": ["[ -~]{1,35}"]},
                  description="item_ref", scalar=True))

    def supporting(group, path, page, type_rules, type_description, ref_description,
                   ancestor_bound):
        return (
            ancestor_bound and literal(R729)
            and _node(group, path=path, label="Pateikiamas dokumentas",
                      minimum=0, maximum=99, rules=[], page=None, status="O")
            and _node(_one(group, "type"), path=path + ".type",
                      label="Rūšies kodas", minimum=1, maximum=1,
                      rules=type_rules, page=page, status="R",
                      de="12 03 002 000",
                      facets={"base": "string", "length": "4"},
                      codelist="3CMP", description=type_description, scalar=True)
            and _node(_one(group, "referenceNumber"),
                      path=path + ".referenceNumber", label="Nuorodos numeris",
                      minimum=1, maximum=1, rules=["R580LT"], page=page,
                      status="R", de="12 03 001 000",
                      facets={"base": "string", "maxLength": "70",
                              "pattern": [r"\S(.|\r|\n)*\S|\S"]},
                      description=ref_description, scalar=True))

    ship_doc_bound = supporting(ship_doc, SHIPMENT + ".SupportingDocument", 131,
                                ["R750LT", "R1209LT"], "ship_doc_type",
                                "ship_doc_ref", ship_bound)
    item_doc_bound = supporting(item_doc, ITEM + ".SupportingDocument", 144,
                                ["R750LT"], "item_doc_type", "item_doc_ref", item_bound)
    return {"root_holder": root_holder_bound, "root_ref": root_ref_bound,
            "item_ref": item_ref_bound, "ship_doc_ref": ship_doc_bound,
            "item_doc_ref": item_doc_bound}


def validate_authorisation_external_context(spec, tree, existing_issues=(),
                                            unavailable_lists=()):
    """Describe unverified MPR/MLS facts for exact used local fields/groups."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound = _bindings(spec)
    conditions = []
    shipments = rows(tree, "GoodsShipment")

    def emit(group, parent_path, tag, rule, binding, page, *, require_value,
             ambiguous=False):
        leaves = rows(group, tag)
        for index in range(1, len(leaves) + 1) if leaves else (1,):
            leaf = leaves[index - 1] if leaves else None
            raw = leaf.get("text") if leaf is not None else None
            if require_value and (leaf is None or raw == ""):
                continue
            trusted = (binding and not ambiguous and len(leaves) <= 1
                       and (leaf is None or not leaf.get("children"))
                       and (not require_value or isinstance(raw, str)))
            conditions.append({
                "path": parent_path + f"/{tag}[{index}]",
                "label": ("holderOfAuthorisation" if rule == R647 else
                          "Nuorodos numeris") if trusted else tag,
                "de": ("12 12 080 000" if rule == R647 else
                       "12 03 001 000" if "SupportingDocument" in parent_path else
                       "12 12 001 000") if trusted else None,
                "rules": [rule], "status": "pending",
                "reason": (R647_REASON if rule == R647 else R729_REASON)
                          if trusted else DRIFT_REASON,
                "source_pages": [page] if trusted else [],
            })

    def authorisations(parent, parent_path, kind, ambiguous=False):
        for index, group in enumerate(rows(parent, "Authorisation"), 1):
            path = parent_path + f"/Authorisation[{index}]"
            # A used Authorisation group can have an empty required reference.
            # This is an external-evidence pending, not a new requiredness issue.
            type_rows = rows(group, "type")
            uncertain = ambiguous or len(type_rows) != 1 or bool(type_rows[0].get("children"))
            emit(group, path, "referenceNumber", R729, bound[kind + "_ref"],
                 125 if kind == "root" else 146, require_value=False,
                 ambiguous=uncertain)
            if kind == "root":
                emit(group, path, "holderOfAuthorisation", R647,
                     bound["root_holder"], 125, require_value=True,
                     ambiguous=ambiguous)

    def supporting(parent, parent_path, kind, page, ambiguous=False):
        for index, group in enumerate(rows(parent, "SupportingDocument"), 1):
            path = parent_path + f"/SupportingDocument[{index}]"
            types = rows(group, "type")
            if not any(isinstance(row.get("text"), str) and row["text"] == "9ED0"
                       for row in types):
                continue
            uncertain = (ambiguous or len(types) != 1
                         or bool(types[0].get("children")))
            emit(group, path, "referenceNumber", R729,
                 bound[kind + "_doc_ref"], page,
                 require_value=False, ambiguous=uncertain)

    authorisations(tree, "Declaration", "root")
    for ship_index, shipment in enumerate(shipments, 1):
        sp = f"Declaration/GoodsShipment[{ship_index}]"
        supporting(shipment, sp, "ship", 131, len(shipments) != 1)
        for item_index, item in enumerate(rows(shipment, "GoodsItem"), 1):
            ip = sp + f"/GoodsItem[{item_index}]"
            authorisations(item, ip, "item", len(shipments) != 1)
            supporting(item, ip, "item", 144, len(shipments) != 1)
    return [], conditions, {"rules": [R647, R729],
                            "complete": False, "notes": [NOTE]}
