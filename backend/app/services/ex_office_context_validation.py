"""Unresolved IE515 office-role and re-export office context.

The local draft has neither a trusted communication/fallback mode nor the
dated customs role/traffic correlation needed to decide these rules.
"""

import hashlib
import re
import sqlite3
from datetime import date

from app.services.ex_goods_validation import rows


R731 = "R731LT"
R1236 = "R1236LT"
RULE_SHA256 = {
    R731: "2973608039552ebf8452815b472ceae16f8ab511e1616ef4999f2b56370cd938",
    R1236: "9db5899fcf01c2a03ac6d9194661570c43d0a5f3e07ef140908878fbc8fe0b08",
}
ROOT = "IE515.Declaration"
SHIPMENT = ROOT + ".GoodsShipment"
ITEM = SHIPMENT + ".GoodsItem"
PROCEDURE = ITEM + ".Procedure"
PRESENTATION_DESCRIPTION = ("Reference number                                             "
                            "                                                                R1030LT")
REQUESTED_DESCRIPTION = ("Requested procedure                                           "
                         "                                                                R913LT")
R731_REASON = ("Eksporto įstaigos R731LT vaidmuo neįvertintas: nepatvirtintas elektroninio "
               "ryšio ar rankinės fallback registracijos režimas ir datuotas EXP / 9PM / "
               "9PI vaidmenų ryšys pagal 94LT.")
R1236_REASON = ("Įvesta prašoma procedūra 31. R1236LT įstaigų santykis ir COL vaidmens / "
                "transporto arba 30500 išimtys neįvertintos be autoritetingo konteksto.")
R1236_UNKNOWN = ("R1236LT taikymas nepatvirtintas autoritetingu datuotu 446COM "
                 "šaltiniu; prašomos procedūros reikšmė gali būti trūkstama, netinkama "
                 "ar dviprasmė. Įstaigų išimtys neįvertintos.")
DRIFT_REASON = ("Vietinio taisyklės aprašo arba lauko schemos ryšys pasikeitęs; "
                "įstaigos taisyklė lieka pending be patvirtinto šaltinio puslapio.")
NOTE = ("R731LT ir R1236LT žymi tik įvestų IE515 įstaigų neįvertintą taikymo "
        "kontekstą. Šis adapteris nepasirenka elektroninio ar fallback režimo, "
        "netikrina įstaigų lygybės ar 94LT / COL vaidmenų / transporto išimčių, "
        "nenusprendžia 30500 išimties ir nepatvirtina pateikimo parengties.")


def _one(parent, tag):
    if not isinstance(parent, dict) or not isinstance(parent.get("children"), list):
        return None
    found = [item for item in parent["children"]
             if isinstance(item, dict) and item.get("tag") == tag]
    return found[0] if len(found) == 1 else None


def _node(node, path, minimum, maximum, rules, page, de=None, facets=None,
          codelist=None, description="", *, scalar=False):
    return (isinstance(node, dict) and node.get("path") == path
            and type(node.get("min")) is int and node["min"] == minimum
            and type(node.get("max")) is int and node["max"] == maximum
            and node.get("rules") == rules
            and ((page is None and node.get("source_page") is None)
                 or (type(node.get("source_page")) is int and node["source_page"] == page))
            and node.get("de") == de and node.get("facets") == facets
            and node.get("codelist") == codelist
            and node.get("description") == description
            and node.get("status") == "R" and node.get("system") is False
            and (not scalar or node.get("children") == []))


def _definition(spec, rule):
    definitions = spec.get("rules")
    literal = definitions.get(rule) if isinstance(definitions, dict) else None
    try:
        return (isinstance(literal, str)
                and hashlib.sha256(literal.encode("utf-8")).hexdigest()
                == RULE_SHA256[rule])
    except UnicodeError:
        return False


def _bindings(spec):
    root = spec.get("tree")
    export = _one(root, "CustomsOfficeOfExport")
    export_ref = _one(export, "referenceNumber")
    presentation = _one(root, "CustomsOfficeOfPresentation")
    presentation_ref = _one(presentation, "referenceNumber")
    exit_office = _one(root, "CustomsOfficeOfExit")
    exit_ref = _one(exit_office, "referenceNumber")
    shipment = _one(root, "GoodsShipment")
    item = _one(shipment, "GoodsItem")
    procedure = _one(item, "Procedure")
    requested = _one(procedure, "requestedProcedure")
    common = (spec.get("record_type") == "EX"
              and _node(root, ROOT, 1, 1, [], 124))
    export_bound = (common and _definition(spec, R731)
                    and _node(export, ROOT + ".CustomsOfficeOfExport", 1, 1, [], None)
                    and _node(export_ref, ROOT + ".CustomsOfficeOfExport.referenceNumber",
                              1, 1, [R731], 129, "17 02 001 000",
                              {"base": "string", "length": "8"}, "COL",
                              "Reference number", scalar=True))
    comparison_bound = (
        common and _definition(spec, R1236)
        and _node(presentation, ROOT + ".CustomsOfficeOfPresentation", 1, 1, [], None)
        and _node(presentation_ref, ROOT + ".CustomsOfficeOfPresentation.referenceNumber",
                  1, 1, ["R730LT", R1236], 129, "17 09 001 000",
                  {"base": "string", "length": "8"}, "COL",
                  PRESENTATION_DESCRIPTION, scalar=True)
        and _node(exit_office, ROOT + ".CustomsOfficeOfExit", 1, 1, [], None)
        and _node(exit_ref, ROOT + ".CustomsOfficeOfExit.referenceNumber",
                  1, 1, [R1236], 128, "17 01 001 000",
                  {"base": "string", "length": "8"}, "518COM",
                  "Reference number", scalar=True)
        and _node(shipment, SHIPMENT, 1, 1, [], None)
        and _node(item, ITEM, 1, 999, [], None)
        and _node(procedure, PROCEDURE, 1, 1, [], 141)
        and _node(requested, PROCEDURE + ".requestedProcedure", 1, 1,
                  ["R912LT", "R971LT", "R1163LT", "R1212LT", "R1221LT"],
                  142, "11 09 001 000", {"base": "string", "length": "2"},
                  "446COM", REQUESTED_DESCRIPTION, scalar=True))
    return export_bound, comparison_bound, export_ref, presentation_ref, exit_ref


def _supplied(row):
    if not isinstance(row, dict) or "text" not in row:
        return False
    raw = row["text"]
    return raw != "" if isinstance(raw, str) else raw is not None


def requested_procedure_reference():
    """Read the existing dated official snapshot; no network or application DB."""
    from app.services.ex_goods_validation import SNAPSHOT, dated_lists
    try:
        before = hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest()
        day = date.today().isoformat()
        codes, missing = dated_lists({'446COM'}, day)
        after = hashlib.sha256(SNAPSHOT.read_bytes()).hexdigest()
        values = codes.get('446COM', set())
        if missing or before != after or not values or any(not re.fullmatch(r'[0-9]{2}', c) for c in values):
            return None
        return {'list_id': '446COM', 'on': day, 'codes': sorted(values),
                'snapshot_sha256': before, 'verified': True}
    except (OSError, ValueError, sqlite3.Error):
        return None


def _dated_non31(tree, existing_issues, unavailable_lists, reference):
    if not isinstance(reference, dict) or {'446COM', 'snapshot'} & set(unavailable_lists):
        return False
    if (reference.get('list_id') != '446COM' or reference.get('on') != date.today().isoformat()
            or reference.get('verified') is not True
            or not re.fullmatch(r'[0-9a-f]{64}', str(reference.get('snapshot_sha256', '')))):
        return False
    codes = reference.get('codes')
    if not isinstance(codes, list) or not codes or any(not isinstance(c, str) or not re.fullmatch(r'[0-9]{2}', c) for c in codes):
        return False
    shipments = rows(tree, 'GoodsShipment')
    if len(shipments) != 1 or not rows(shipments[0], 'GoodsItem'):
        return False
    invalid = {i.get('path') for i in existing_issues if isinstance(i, dict)}
    for index, item in enumerate(rows(shipments[0], 'GoodsItem'), 1):
        procedures = rows(item, 'Procedure')
        if len(procedures) != 1:
            return False
        requested = rows(procedures[0], 'requestedProcedure')
        path = f'Declaration/GoodsShipment[1]/GoodsItem[{index}]/Procedure[1]/requestedProcedure[1]'
        if (len(requested) != 1 or requested[0].get('children') or path in invalid
                or path.removesuffix('[1]') in invalid or requested[0].get('text') not in codes
                or requested[0].get('text') == '31'):
            return False
    return True


def _trigger(tree, existing_issues, unavailable_lists, procedure_reference=None):
    """Only a dated verified reference can resolve the all-non31 branch."""
    if _dated_non31(tree, existing_issues, unavailable_lists, procedure_reference):
        return "non31"
    if "446COM" in unavailable_lists or "snapshot" in unavailable_lists:
        return "unknown"
    invalid = {issue.get("path") for issue in existing_issues
               if isinstance(issue, dict) and isinstance(issue.get("path"), str)}
    shipments = rows(tree, "GoodsShipment")
    if len(shipments) != 1:
        return "unknown"
    goods = rows(shipments[0], "GoodsItem")
    if not goods:
        return "unknown"
    for index, item in enumerate(goods, 1):
        procedures = rows(item, "Procedure")
        if len(procedures) != 1:
            continue
        requested = rows(procedures[0], "requestedProcedure")
        path = (f"Declaration/GoodsShipment[1]/GoodsItem[{index}]"
                "/Procedure[1]/requestedProcedure[1]")
        if len(requested) != 1 or path in invalid or path.removesuffix("[1]") in invalid:
            continue
        raw = requested[0].get("text")
        if not requested[0].get("children") and raw == "31":
            return "31"
    return "unknown"


def validate_office_context_conditions(spec, tree, existing_issues=(), unavailable_lists=(), *, procedure_reference=None):
    """Report only unresolved office conditions for supplied raw fields."""
    if not isinstance(spec, dict) or spec.get("id") != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "notes": []}
    export_bound, comparison_bound, export_ref, presentation_ref, exit_ref = _bindings(spec)
    trigger = _trigger(tree, existing_issues, unavailable_lists, procedure_reference)
    conditions = []

    def emit(office, schema, rule, page, de, bound, reason, status="pending"):
        office_rows = rows(tree, office)
        for office_index, occurrence in enumerate(office_rows, 1):
            refs = rows(occurrence, "referenceNumber")
            for ref_index, ref in enumerate(refs, 1):
                if not _supplied(ref):
                    continue
                trusted = (bound and len(office_rows) == len(refs) == 1
                           and office_index == ref_index == 1
                           and not ref.get("children"))
                conditions.append({
                    "path": (f"Declaration/{office}[{office_index}]"
                             f"/referenceNumber[{ref_index}]"),
                    "label": schema["label"] if trusted else "referenceNumber",
                    "de": de if trusted else None,
                    "rules": [rule], "status": status if trusted else "pending",
                    "reason": reason if trusted else DRIFT_REASON,
                    "source_pages": [page] if trusted else [],
                })
                if trusted and status == "constraint" and rule == R1236:
                    conditions[-1]["reference_evidence"] = {k: procedure_reference[k]
                        for k in ("list_id", "on", "snapshot_sha256")}

    emit("CustomsOfficeOfExport", export_ref, R731, 129, "17 02 001 000",
         export_bound, R731_REASON)
    reason = ("Speciali reeksporto įstaigų taisyklė šiai deklaracijai netaikoma: visų prekių prašomos procedūros patikrintos galiojančiame žinyne ir nėra reeksportas. Kitos įstaigų bei teisių taisyklės lieka atskiros." if trigger == "non31" else R1236_REASON if trigger == "31" else R1236_UNKNOWN)
    status = "constraint" if trigger == "non31" else "pending"
    emit("CustomsOfficeOfPresentation", presentation_ref, R1236, 129,
         "17 09 001 000", comparison_bound, reason, status)
    emit("CustomsOfficeOfExit", exit_ref, R1236, 128, "17 01 001 000",
         comparison_bound, reason, status)
    return [], conditions, {"rules": [R731, R1236], "complete": False, "notes": [NOTE]}
