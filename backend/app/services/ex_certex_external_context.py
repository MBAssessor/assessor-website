"""Pending CERTEX authority evidence for exact IE515 certificate candidates.

Source-named candidate types are not dated code-list membership, format
validity, or clearance approval. No CERTEX or local database is queried.
"""

from hashlib import sha256

from app.services.ex_goods_validation import rows
from app.services import ex_certificate_validation as local_certificates


R1209 = "R1209LT"
RULE_SHA256 = {
    R1209: "74d3b928bf340307671ef67685f57cd21283f538cd31cf7a1dcff735e05fe272",
    "R1224LT": "dd34378750f0315ba1603a98d6d481569e542bcd2a65b2e9acca6dc72185b206",
    "R1212LT": "0fd5a405da7d37c328c323a1a40cd6c4493fa9eb1759c043fda066d42c53d00a",
    "R1221LT": "3dedf2df5f8fe012d354eeb5c1fd24c8c8a710a4977b63cb056f3612626cf3aa",
}
# R1226 is official volume III pp. 513–514 corroboration, but has no root
# definition in this local profile. Do not invent a profile-bound R1226 SHA.
SUPPORTING_LINE = frozenset(("C640", "C678", "N853", "C085", "C644",
                             "L049", "L050", "L065", "C646"))
SUPPORTING_ODS = frozenset(("E013",))
ADDITIONAL_FGAS = frozenset(("Y123", "Y154", "Y161", "Y168"))
DESCRIPTION_SHA256 = {
    "ship_support_type": "d27a3283ae4590b7b3d36b31fb032b75b647634377584b1028c440cd781fa6c6",
    "ship_support_ref": "e5de086d8a358d7a6e16e157715c5a436a48226d1557957c397e1acde6719922",
    "item_support_type": "26e96214780bf5543a2964513a0faa149a016ebab352c3504ae2153242a742c7",
    "item_support_ref": "956cf8a44e861acdcac108fb8759d0f5b2281e85cf823dafac1c65c071715541",
    "ship_additional_type": "949f669954aa953d25670e4c03beb3c55c931cb46f888b1e9bc7e35ab2c2fae9",
    "ship_additional_ref": "e5de086d8a358d7a6e16e157715c5a436a48226d1557957c397e1acde6719922",
    "item_additional_type": "da5e0688c19ed80b87762ad1a5098c24b1de3766b81bfc66a94d4c5b6e2a3c01",
    "item_additional_ref": "bdbfbfd1e635c6003f7bf884dda9b53eb99620769cb95d4cc226c959aac3065a",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
REASON = ("R1209LT: deklaruoto sertifikato egzistavimas, galiojimas, "
          "leidžianti muitinį įforminimą būsena, turėtojo suderinamumas ir "
          "kiekio pakankamumas, kai taikoma, CERTEX nepatikrinti. "
          "Vietinis kodas ar numerio formatas nėra CERTEX atsakymas.")
DRIFT_REASON = ("Taisyklės aprašas, dokumento schemos ryšys arba rūšies "
                "occurrence dviprasmė; CERTEX faktai pending, lauko šaltinio "
                "puslapis nepatvirtintas.")
NOTE = ("R1209LT atvaizduojama tik tiksliems vietinio šaltinio CERTEX "
        "kandidatų tipams. R1224/R1212/R1221 pažodiniai profilio aprašai ir "
        "esami vietinio validatoriaus rinkiniai riboja atranką; R1226 yra "
        "atskiras oficialaus teksto patvirtinimas be profilio aprašo. "
        "Kandidato kodas, įskaitant L049/L050/L065, nėra galiojantis "
        "datuotas 3CMP/5CMP kodas ar CERTEX teigiamas atsakymas.")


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
    definitions = spec.get("rules")
    literal = {rule: (isinstance(definitions, dict)
                      and _digest(definitions.get(rule)) == digest)
               for rule, digest in RULE_SHA256.items()}
    local_guard = (frozenset(local_certificates.LINE_REQUIRED) == SUPPORTING_LINE
                   and frozenset(local_certificates.CONSIGNEE_REFERENCES) == ADDITIONAL_FGAS)
    common = (
        spec.get("record_type") == "EX" and local_guard and literal[R1209]
        and _node(root, path=ROOT, label="Deklaracija", minimum=1,
                  maximum=1, rules=[], page=124, status="R")
        and _node(shipment, path=SHIPMENT, label="Prekių siunta", minimum=1,
                  maximum=1, rules=[], page=None, status="R"))
    item_bound = (common and _node(item, path=ITEM, label="Prekė",
                                   minimum=1, maximum=999, rules=[],
                                   page=None, status="R"))

    def path_binding(parent, prefix, group_tag, page, type_rules,
                     type_description, ref_description, ancestor):
        group = _one(parent, group_tag)
        group_path = prefix + "." + group_tag
        support = group_tag == "SupportingDocument"
        return (
            ancestor
            and _node(group, path=group_path,
                      label="Pateikiamas dokumentas" if support else "Papildoma nuoroda",
                      minimum=0, maximum=99, rules=[], page=None, status="O")
            and _node(_one(group, "type"), path=group_path + ".type",
                      label="Rūšies kodas", minimum=1, maximum=1,
                      rules=type_rules, page=page, status="R",
                      de="12 03 002 000" if support else "12 04 002 000",
                      facets={"base": "string", "length": "4"},
                      codelist="3CMP" if support else "5CMP",
                      description=type_description, scalar=True)
            and _node(_one(group, "referenceNumber"),
                      path=group_path + ".referenceNumber",
                      label="Nuorodos numeris", minimum=1 if support else 0,
                      maximum=1, rules=["R580LT"], page=page,
                      status="R" if support else "O",
                      de="12 03 001 000" if support else "12 04 001 000",
                      facets={"base": "string", "maxLength": "70",
                              "pattern": [r"\S(.|\r|\n)*\S|\S"]},
                      description=ref_description, scalar=True))

    paths = {
        "ship_support": path_binding(shipment, SHIPMENT, "SupportingDocument", 131,
                                     ["R750LT", R1209], "ship_support_type",
                                     "ship_support_ref", common),
        "item_support": path_binding(item, ITEM, "SupportingDocument", 144,
                                     ["R750LT"], "item_support_type",
                                     "item_support_ref", item_bound),
        "ship_additional": path_binding(shipment, SHIPMENT, "AdditionalReference", 131,
                                        ["R750LT"], "ship_additional_type",
                                        "ship_additional_ref", common),
        "item_additional": path_binding(item, ITEM, "AdditionalReference", 145,
                                        ["R750LT", "R1212LT", "R1221LT"],
                                        "item_additional_type", "item_additional_ref",
                                        item_bound),
    }
    return paths, literal


def validate_certex_external_context(spec, tree, existing_issues=(), unavailable_lists=()):
    """Emit one unresolved authority fact per exact candidate type occurrence."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    paths, literal = _bindings(spec)
    conditions = []
    shipments = rows(tree, "GoodsShipment")

    def visit(parent, parent_path, tag, key, page, ambiguous=False):
        candidates = SUPPORTING_LINE | SUPPORTING_ODS if tag == "SupportingDocument" else ADDITIONAL_FGAS
        for doc_index, document in enumerate(rows(parent, tag), 1):
            doc_path = parent_path + f"/{tag}[{doc_index}]"
            types = rows(document, "type")
            refs = rows(document, "referenceNumber")
            for type_index, entry in enumerate(types, 1):
                raw = entry.get("text")
                if not isinstance(raw, str) or raw not in candidates:
                    continue
                candidate_source = (literal["R1224LT"] if raw in SUPPORTING_LINE else
                                    literal["R1212LT"] if raw in SUPPORTING_ODS else
                                    literal["R1221LT"])
                trusted = (paths[key] and candidate_source and not ambiguous
                           and len(types) == 1 and len(refs) <= 1
                           and not entry.get("children")
                           and (not refs or not refs[0].get("children")))
                conditions.append({
                    "path": doc_path + f"/type[{type_index}]",
                    "label": "Rūšies kodas" if trusted else "type",
                    "de": ("12 03 002 000" if tag == "SupportingDocument" else
                           "12 04 002 000") if trusted else None,
                    "rules": [R1209], "status": "pending",
                    "reason": REASON if trusted else DRIFT_REASON,
                    "source_pages": [page] if trusted else [],
                })

    for ship_index, shipment in enumerate(shipments, 1):
        sp = f"Declaration/GoodsShipment[{ship_index}]"
        visit(shipment, sp, "SupportingDocument", "ship_support", 131,
              len(shipments) != 1)
        visit(shipment, sp, "AdditionalReference", "ship_additional", 131,
              len(shipments) != 1)
        for item_index, item in enumerate(rows(shipment, "GoodsItem"), 1):
            ip = sp + f"/GoodsItem[{item_index}]"
            visit(item, ip, "SupportingDocument", "item_support", 144,
                  len(shipments) != 1)
            visit(item, ip, "AdditionalReference", "item_additional", 145,
                  len(shipments) != 1)
    return [], conditions, {"rules": [R1209], "complete": False, "notes": [NOTE]}
