"""Raw R590 syntax at the thirteen schema-linked IE515 trader identifiers.

This is a lexical check only. It does not query EORI/MPR or infer a trader's
status, authority, representation rights, or submission readiness.
"""

from hashlib import sha256
import json

from app.services.ex_goods_validation import rows


RULE = "R590LT"
RULE_SHA256 = "c6b379e431454aef5127adae71667cc68bec02e432fb0e5c69879736c29820b2"
ROOT = "IE515.Declaration"
# SHA-256 of each node's complete non-children metadata as canonical UTF-8
# JSON (sorted keys, compact separators). Every leaf and ancestor is pinned.
NODE_SHA256 = {
    "": "74927e540e1cdc651f052399b6aef77f6616843bd357ad2a3609f14fecefcab1",
    "Authorisation": "3521e4337403f93085f5ecb11436a4545e008203ba66378b3555a49dabd264fe",
    "Authorisation.holderOfAuthorisation": "cb39e815bdda3128d73b3f88d2bea7c1f607013de61e0ece8eaf8a46c03b256c",
    "Declarant": "4d35ec1ebba3e5548d3388c0625626ba2811357dcacf44a6506f3220cb4bd65e",
    "Declarant.identificationNumber": "1ff5e525a1e8a179522e3c828f76992108f6def965892a47d6110ab01804133e",
    "Exporter": "f4371d7ed30dc3639d36935b55767a16863706deef013459f1344c2ea026121b",
    "Exporter.identificationNumber": "e4834d1b0bb64fcad22e5e5389bcf57ba3ace0ed30ae868c9e1e897809010e70",
    "GoodsShipment": "3bb2f764a60af3d1514950811e8223afed162f06298a3d037a3b8d127a18a954",
    "GoodsShipment.AdditionalSupplyChainActor": "ecfc2fb85fbd7c5fa70be52ce883c0d08c6d0d37616f03704a753483a997e2ea",
    "GoodsShipment.AdditionalSupplyChainActor.identificationNumber": "dbf6a08c9fc62a0e1b0e2218582b3f66808f8b4c6aaaae79cb4fd4380a518e79",
    "GoodsShipment.Consignment": "29b911b87ff8bd43a6ad789f76e22126df55abc87933e8b0864bf5c74715113a",
    "GoodsShipment.Consignment.Carrier": "421490b5cf44180afc8c47068c86ec79d3c2d5eaca6675e71a7b029247d2c0b8",
    "GoodsShipment.Consignment.Carrier.identificationNumber": "7a903b7d2d6a397b1b8337ebec5c224935473efc32187ce5e843ffaab9c72a2d",
    "GoodsShipment.Consignment.Consignee": "5f9502fd4250b9931c4f57be8d608c7c78a247e87a43ecdcb55f6bcb93e7da8f",
    "GoodsShipment.Consignment.Consignee.identificationNumber": "d7db9efa6e870c8f9f19cec86fbdf03926135dfc1f5dff835695a709943e0fa6",
    "GoodsShipment.Consignment.Consignor": "005a5cd94f076cf3d82b7fcc9511136abe663e230799dd1a68ed3bf3034036e8",
    "GoodsShipment.Consignment.Consignor.identificationNumber": "7de94d791a7749b92c884f68745f09d98502a05d13e48a4528dc6ce5b42ceaae",
    "GoodsShipment.Consignment.LocationOfGoods": "29308cb77a4c470327d1c2bd32961645036a8ea99c3336ec0485a87a367fafef",
    "GoodsShipment.Consignment.LocationOfGoods.EconomicOperator": "cf492137c227b557e5ad3d22fee06116d98e8752e33c4d0712e30e816c53bcca",
    "GoodsShipment.Consignment.LocationOfGoods.EconomicOperator.identificationNumber": "4dfb9bd9b50594dd0695da9b68232471cdfa5722b3d22aad4ccf15ecfcdb34bd",
    "GoodsShipment.GoodsItem": "ee7d068d8bc6205c9490505b2a8368ec470fbcbc4dc7fcc75f3936ccc11f90ac",
    "GoodsShipment.GoodsItem.AdditionalSupplyChainActor": "6090d811503b835f3bfdde19e6fec0bbaca004075f847f7dcf7f2f96226e5a98",
    "GoodsShipment.GoodsItem.AdditionalSupplyChainActor.identificationNumber": "211cb40f30bed033a8eb8052a1751157c87fa16f3483d1eefa21aeed66ce7dfc",
    "GoodsShipment.GoodsItem.Authorisation": "e83348185d057435d8d3c2a2a247140d0041835472c2ea75cb6510971d209f9d",
    "GoodsShipment.GoodsItem.Authorisation.holderOfAuthorisation": "4e148638ba08f33ab1ed5f2f7c70129591b0f78aecbcfb8b8bf65ad3ac3250d6",
    "GoodsShipment.GoodsItem.Consignee": "6d5858c154c0006ec9aaa8bdb3b208bf2e335406e7524803f7ac5dad88ed15d4",
    "GoodsShipment.GoodsItem.Consignee.identificationNumber": "05dc864d1f088c61190ab3e52743221ebfd700bc664d661e50f02a96aeee3484",
    "GoodsShipment.GoodsItem.Consignor": "94677f71e093aa00549625b14f5732a8d21b8414f667e8b9cf8f26ac376b422d",
    "GoodsShipment.GoodsItem.Consignor.identificationNumber": "7dc5fda906d62462636587790d48fd1db6e417e55ec588c00329ae729c635f8e",
    "Representative": "41b4f2d121e7b6f3e4e7226ac5f59eb293256bd23315f8a273161ae2165bd2e8",
    "Representative.identificationNumber": "e9c8824e26ebcf4570a4322ed0ae1f4583f2ba753da61e4249b0c1da79559702",
}
LEAF_PAGE = {
    "Authorisation.holderOfAuthorisation": 125,
    "Exporter.identificationNumber": 126,
    "Declarant.identificationNumber": 127,
    "Representative.identificationNumber": 128,
    "GoodsShipment.AdditionalSupplyChainActor.identificationNumber": 132,
    "GoodsShipment.Consignment.Consignor.identificationNumber": 134,
    "GoodsShipment.Consignment.Consignee.identificationNumber": 135,
    "GoodsShipment.Consignment.Carrier.identificationNumber": 135,
    "GoodsShipment.Consignment.LocationOfGoods.EconomicOperator.identificationNumber": 137,
    "GoodsShipment.GoodsItem.Authorisation.holderOfAuthorisation": 146,
    "GoodsShipment.GoodsItem.Consignor.identificationNumber": 146,
    "GoodsShipment.GoodsItem.Consignee.identificationNumber": 147,
    "GoodsShipment.GoodsItem.AdditionalSupplyChainActor.identificationNumber": 147,
}
NOTE = ("R590LT tikrina 13 tiesiogiai su IE515 susietų prekybininkų "
        "identifikatorių neapkarpytą ASCII leksiką. Bendras privalomumas ir "
        "daugiau kaip 17 simbolių riba vertinami atskirai. Sintaksė nepatvirtina "
        "EORI/TCUIN galiojimo, MPR būsenos, atstovavimo teisės ar parengties.")
REASON = ("R590LT leksika: pirmieji du simboliai turi būti ASCII A–Z, "
          "po jų 1–15 ASCII simbolių iš !–~ intervalo. Įvestis netaisoma.")
DRIFT_REASON = ("Taisyklės aprašas, lauko ar protėvio schemos ryšys arba "
                "pateikta reikšmė dviprasmė; R590LT leksikos išvada pending "
                "be patvirtinto lauko puslapio.")


def _digest(value):
    if not isinstance(value, str):
        return None
    try:
        return sha256(value.encode("utf-8")).hexdigest()
    except UnicodeError:
        return None


def _node_digest(node):
    if not isinstance(node, dict):
        return None
    try:
        metadata = {key: value for key, value in node.items() if key != "children"}
        encoded = json.dumps(metadata, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
        return sha256(encoded).hexdigest()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return None


def _one(parent, tag):
    if not isinstance(parent, dict) or not isinstance(parent.get("children"), list):
        return None
    found = [child for child in parent["children"]
             if isinstance(child, dict) and child.get("tag") == tag]
    return found[0] if len(found) == 1 else None


def _prefixes(path):
    parts = path.split(".")
    return [".".join(parts[:index]) for index in range(1, len(parts) + 1)]


def _schema_node(root, path):
    node = root
    for tag in path.split("."):
        node = _one(node, tag)
        if node is None:
            return None
    return node


def _r590_paths(node):
    if not isinstance(node, dict):
        return []
    if not isinstance(node.get("rules"), list) or not isinstance(node.get("children"), list):
        return [None]
    found = [node.get("path")] if RULE in node["rules"] else []
    for child in node["children"]:
        found.extend(_r590_paths(child))
    return found


def _bindings(spec):
    """Return exact leaf-path binding booleans for the structural raw exception."""
    root = spec.get("tree")
    definitions = spec.get("rules")
    observed = _r590_paths(root)
    expected = {ROOT + "." + path for path in LEAF_PAGE}
    common = (spec.get("id") == "ex-ie515-3.10"
              and spec.get("record_type") == "EX"
              and isinstance(definitions, dict)
              and _digest(definitions.get(RULE)) == RULE_SHA256
              and len(observed) == len(expected) and set(observed) == expected)
    bound = {}
    for leaf in LEAF_PAGE:
        prefixes = [""] + _prefixes(leaf)
        bound[ROOT + "." + leaf] = bool(
            common and all(_node_digest(root if prefix == "" else
                                        _schema_node(root, prefix)) == NODE_SHA256[prefix]
                           for prefix in prefixes))
    return bound


def _syntax_error(raw):
    # The generic validator owns maxLength >17. Still identify independent
    # bad characters/prefixes on overlong raw values.
    return (len(raw) < 3
            or any(not "A" <= char <= "Z" for char in raw[:2])
            or any(not "!" <= char <= "~" for char in raw[2:]))


def _supplied(row):
    if not isinstance(row, dict) or "text" not in row:
        return False
    raw = row["text"]
    return raw != "" if isinstance(raw, str) else raw is not None


def validate_trader_identifier_format(spec, tree, existing_issues=(), unavailable_lists=()):
    """Emit lexical conditions/issues only at actually supplied trader leaves."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    bound = _bindings(spec)
    issues, conditions = [], []

    def visit(parent, schema_prefix, actual_prefix, segments, ambiguous):
        tag = segments[0]
        entries = rows(parent, tag)
        schema_path = schema_prefix + "." + tag
        schema_node = _schema_node(spec.get("tree"), schema_path[len(ROOT) + 1:])
        maximum = schema_node.get("max") if isinstance(schema_node, dict) else None
        repeated_invalid = type(maximum) is not int or len(entries) > maximum
        if len(segments) > 1:
            for index, entry in enumerate(entries, 1):
                visit(entry, schema_path, actual_prefix + f"/{tag}[{index}]",
                      segments[1:], ambiguous or repeated_invalid)
            return
        for index, entry in enumerate(entries, 1):
            if not _supplied(entry):
                continue  # Structural validation owns absent and empty leaves.
            path = actual_prefix + f"/{tag}[{index}]"
            raw = entry.get("text")
            trusted = (bound[schema_path] and not ambiguous and not repeated_invalid
                       and len(entries) == 1 and not entry.get("children")
                       and isinstance(raw, str))
            page = LEAF_PAGE[schema_path[len(ROOT) + 1:]]
            condition = {
                "path": path, "label": schema_node["label"] if trusted else tag,
                "de": schema_node.get("de") if trusted else None,
                "rules": [RULE], "status": "constraint" if trusted else "pending",
                "reason": REASON if trusted else DRIFT_REASON,
                "source_pages": [page] if trusted else [],
            }
            conditions.append(condition)
            if trusted and _syntax_error(raw):
                issues.append({key: condition[key]
                               for key in ("path", "label", "de", "rules", "source_pages")}
                              | {"message": ("Identifikatorius turi prasidėti dviem "
                                               "ASCII A–Z raidėmis ir turėti bent vieną "
                                               "ASCII !–~ simbolį be tarpų."),
                                 "kind": "conditional"})

    for leaf in LEAF_PAGE:
        visit(tree, ROOT, "Declaration", leaf.split("."), False)
    return issues, conditions, {"rules": [RULE], "complete": False,
                                "notes": [NOTE]}
