"""Pure placement assessment, for a future authenticated saved-draft preview.

This does not authenticate a receipt, select a goods item, read/write a dataset,
or grant approval. The caller must bind a current verified receipt and dataset.
"""
from copy import deepcopy
from decimal import Decimal
import re

from app.services.customs_forms import _exact_ex_mass_decimal

UNIT_SOURCE = {
    "url": "https://www.revenue.ie/en/online-services/support/software-developers/documents/aes/aes-export-trader-guide1.pdf",
    "title": "AES Trader Guide – UCC Final Mode",
    "version": "1.0", "date": "2026-08-06", "pages": [54, 55],
    "scope": "Irish AES export guidance: kilogram semantics only; not LT applicability rules",
}
_TARGETS = {
    "net_weight": "IE515.Declaration.GoodsShipment.GoodsItem.netMass",
    "gross_weight": "IE515.Declaration.GoodsShipment.GoodsItem.grossMass",
}
_VALUE = re.compile(r"[0-9]{1,16}(?:\.[0-9]{1,6})?\Z")
_CURRENT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")


def assess_mass_placement(choice, target_spec, current_value, *,
                          reviewed_mass_unit=False, reviewed_correspondence=False):
    """No conversion, rounding, overwrite, totals, or item correspondence inference.

    Even a proposed placement remains ineligible for mapping until the future
    orchestration checks actor/tenant/source/receipt/dataset and target identity.
    """
    result = {"contract_version": 1, "scope": "goods_item_mass_placement_assessment",
              "status": "blocked", "diagnostics": [], "target_path": None,
              "proposed_value": None, "unit": "kg", "unit_source": deepcopy(UNIT_SOURCE),
              "requires_review": True, "eligible_for_mapping": False,
              "ready_for_submission": False, "handoff_available": False}

    def blocked(code):
        result["diagnostics"] = [code]
        return result

    if type(choice) is not dict or type(choice.get("field")) is not str:
        return blocked("mass_choice_invalid")
    path = _TARGETS.get(choice["field"])
    if path is None:
        return blocked("mass_field_unmapped")
    if (type(target_spec) is not dict or target_spec.get("path") != path
            or not _exact_ex_mass_decimal(target_spec)):
        return blocked("mass_target_profile_unbound")
    result["target_path"] = path
    context = choice.get("context")
    if type(context) is not dict or context.get("mass_unit") != "kg":
        return blocked("mass_explicit_kg_required")
    if reviewed_mass_unit is not True or reviewed_correspondence is not True:
        return blocked("mass_unit_and_correspondence_review_required")
    raw, value, notation = (choice.get(key) for key in ("raw_value", "decimal_value", "notation"))
    if (choice.get("cell_kind") != "literal" or type(raw) is not str
            or type(value) is not str or _VALUE.fullmatch(value) is None):
        return blocked("mass_literal_invalid")
    exact = ((notation == "integer_exact" and raw == value and "." not in value)
             or (notation == "decimal_dot" and raw == value and "." in value)
             or (notation == "decimal_comma" and raw.replace(",", ".") == value
                 and raw.count(",") == 1 and "." not in raw))
    if not exact:
        return blocked("mass_notation_mismatch")
    number = Decimal(value)
    # XSD digits count the value, not leading/trailing lexical zeroes. Avoid
    # Decimal.normalize(), which rounds under the active precision context.
    digits = list(number.as_tuple().digits)
    exponent = number.as_tuple().exponent
    if number == 0:
        total, fraction = 1, 0
    else:
        while digits[-1] == 0:
            digits.pop()
            exponent += 1
        total, fraction = len(digits) + max(0, exponent), max(0, -exponent)
    if total > 16 or fraction > 6 or (choice["field"] == "net_weight" and number <= 0):
        return blocked("mass_target_value_out_of_bounds")
    if current_value not in (None, ""):
        if type(current_value) is not str or len(current_value) > 1000:
            return blocked("mass_existing_value_invalid")
        lexical = re.sub(r"[ \t\r\n]+", " ", current_value).strip(" ")
        if _CURRENT.fullmatch(lexical) is None:
            return blocked("mass_existing_value_invalid")
        if Decimal(lexical) != number:
            return blocked("mass_existing_value_conflict")
        result["status"] = "already_present"
    else:
        result["status"] = "proposed"
    result["proposed_value"] = value
    return result
