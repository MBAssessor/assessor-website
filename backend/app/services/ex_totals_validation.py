"""Two local IE515 v3.10 equalities: R620LT (III p431), R756LT (p458).

These compare supplied values only. They neither calculate customs liabilities nor
fill absent fields, alter the draft, or establish declaration readiness.
"""
import hashlib
import json
import re

from app.services.ex_goods_validation import FieldChecks, rows


PAGES = {"R620LT": [431], "R756LT": [458]}
_PROFILE_SHA256 = "cf34693ecb68f27aa426f0316aa4a8ac1da2b3c03b865181c6c1caecaa8f9677"
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")
_WS = re.compile(r"[ \t\r\n]+")


def _scaled_decimal(raw, *, places: int, positive: bool, invalid: bool):
    """Parse pinned xs:decimal value space into an exact scaled integer.

    XML Schema collapses only its four whitespace characters. Facets count
    value-space digits, so leading integer zeros and trailing fractional zeros
    do not turn an otherwise representable value into a different amount.
    """
    if invalid or type(raw) is not str or len(raw) > 20_000:
        return None
    value = _WS.sub(" ", raw).strip(" ")
    if not _DECIMAL.fullmatch(value):
        return None
    negative = value.startswith("-")
    unsigned = value.lstrip("+-")
    integer, _, fraction = unsigned.partition(".")
    effective_fraction = fraction.rstrip("0")
    if len(effective_fraction) > places:
        return None
    significant_integer = integer.lstrip("0")
    digits = ((len(significant_integer) + len(effective_fraction)) if significant_integer
              else (len(effective_fraction.lstrip("0")) or 1))
    if digits > 16:
        return None
    # Strip harmless leading zeros before int(): no ambient Decimal context or
    # large-integer conversion limit can silently round or reinterpret them.
    whole = int(significant_integer or "0")
    fractional = int(effective_fraction or "0") * (10 ** (places - len(effective_fraction)))
    scaled = whole * (10 ** places) + fractional
    if negative:
        scaled = -scaled
    if scaled < 0 or positive and scaled == 0:
        return None
    return scaled


def _one_number(checks, node, parent, tag, *, places, positive=False):
    found = rows(node, tag)
    if len(found) != 1 or type(found[0].get("text")) is not str:
        return None
    path = parent + "/" + tag
    return _scaled_decimal(found[0]["text"], places=places, positive=positive,
                           invalid=path in checks.invalid or path + "[1]" in checks.invalid)


def _declared(found):
    # XML Schema whitespace is only space, tab, CR and LF. Python str.strip()
    # also removes NBSP, which would silently hide an invalid declared amount.
    return any(type(row.get("text")) is not str or
               bool(_WS.sub(" ", row["text"]).strip(" ")) for row in found)


def _profile_bound(spec):
    """Bind the hard-coded decimal facets and source pages to the exact local profile."""
    try:
        canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, OverflowError, RecursionError):
        return False
    return hashlib.sha256(canonical).hexdigest() == _PROFILE_SHA256


def _unbound_profile():
    # No FieldChecks or official-page attribution may be derived from an altered
    # schema. These generic field paths describe unresolved checks, not observed
    # values or a claim that the altered profile still represents the source.
    reason = "IE515 profilio struktūra, skaitiniai apribojimai arba šaltinio kilmė nepatvirtinti; lygybės netikrinamos."
    conditions = [
        {"path": "Declaration/GoodsShipment/GoodsItem/totalDutiesAndTaxesAmount",
         "label": "Prekės bendra muitų ir mokesčių suma", "de": None,
         "rules": ["R620LT"], "status": "pending", "reason": reason, "source_pages": []},
        {"path": "Declaration/GoodsShipment/Consignment/grossMass",
         "label": "Krovinio bruto masė", "de": None,
         "rules": ["R756LT"], "status": "pending", "reason": reason, "source_pages": []},
    ]
    return [], conditions, {"rules": list(PAGES), "complete": False,
                            "pending_fields": 2, "notes": [reason]}


def validate_totals_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    """Return (issues, conditions, incomplete coverage) without modifying tree."""
    if type(spec) is dict and type(spec.get("id")) is str and spec["id"] != "ex-ie515-3.10":
        return [], [], {"rules": [], "complete": False, "pending_fields": 0, "notes": []}
    if not _profile_bound(spec):
        return _unbound_profile()
    checks = FieldChecks(spec, existing_issues, unavailable_lists, PAGES)
    for shipment_index, shipment in enumerate(rows(tree, "GoodsShipment"), 1):
        shipment_path = f"Declaration/GoodsShipment[{shipment_index}]"
        goods = rows(shipment, "GoodsItem")
        for item_index, item in enumerate(goods, 1):
            item_path = shipment_path + f"/GoodsItem[{item_index}]"
            taxes = rows(item, "DutiesAndTaxes")
            totals = rows(item, "totalDutiesAndTaxesAmount")
            if not taxes and not _declared(totals):
                continue  # R916LT governs the absent/present pair separately.
            total = _one_number(checks, item, item_path, "totalDutiesAndTaxesAmount", places=2)
            payable = []
            for tax_index, tax in enumerate(taxes, 1):
                tax_path = item_path + f"/DutiesAndTaxes[{tax_index}]"
                amount = _one_number(checks, tax, tax_path, "payableTaxAmount", places=2)
                payable.append(amount)
                if amount is None:
                    checks.condition(tax_path + "/payableTaxAmount[1]", "R620LT", "pending",
                        "Šios prekės mokėtina mokesčio suma neįrašyta arba netaisyklinga; jos negalima laikyti nuliu.")
            if total is None or not taxes or any(amount is None for amount in payable):
                checks.condition(item_path + "/totalDutiesAndTaxesAmount[1]", "R620LT", "pending",
                    "Palyginimui reikia tinkamos bendros sumos ir visų tos pačios prekės mokėtinų mokesčių sumų; trūkstamos reikšmės nėra nuliai.")
                continue
            condition = checks.condition(item_path + "/totalDutiesAndTaxesAmount[1]", "R620LT", "constraint",
                "Šios prekės bendra muitų ir mokesčių suma turi tiksliai sutapti su tos pačios prekės mokėtinų mokesčių sumų suma.")
            if total != sum(payable):
                checks.issue(condition, "Bendra šios prekės muitų ir mokesčių suma nesutampa su jos mokėtinų mokesčių sumų suma.")

        # R756LT is conditional on an actually declared consignment gross mass.
        # Undeclared item mass is skipped, not asserted to equal zero.
        for consignment_index, consignment in enumerate(rows(shipment, "Consignment"), 1):
            consignment_path = shipment_path + f"/Consignment[{consignment_index}]"
            gross_rows = rows(consignment, "grossMass")
            if not _declared(gross_rows):
                continue
            gross = _one_number(checks, consignment, consignment_path, "grossMass", places=6, positive=True)
            item_masses = []
            unresolved = False
            for item_index, item in enumerate(goods, 1):
                item_path = shipment_path + f"/GoodsItem[{item_index}]"
                declared = rows(item, "grossMass")
                if not _declared(declared):
                    continue
                amount = _one_number(checks, item, item_path, "grossMass", places=6)
                if amount is None:
                    unresolved = True
                    checks.condition(item_path + "/grossMass[1]", "R756LT", "pending",
                        "Deklaruota prekės bruto masė netaisyklinga; jos negalima laikyti nuliu.")
                else:
                    item_masses.append(amount)
            if gross is None or unresolved or not item_masses or len(rows(shipment, "Consignment")) != 1:
                checks.condition(consignment_path + "/grossMass[1]", "R756LT", "pending",
                    "Reikia tinkamos krovinio bruto masės ir bent vienos tinkamos deklaruotos prekės bruto masės; neįrašytos masės nelaikomos nuliais.")
                continue
            condition = checks.condition(consignment_path + "/grossMass[1]", "R756LT", "constraint",
                "Deklaruota krovinio bruto masė turi tiksliai sutapti su visų deklaruotų šio krovinio prekių bruto masių suma.")
            if gross != sum(item_masses):
                checks.issue(condition, "Krovinio bruto masė nesutampa su deklaruotų šio krovinio prekių bruto masių suma.")

    return checks.issues, checks.conditions, {
        "rules": list(PAGES), "complete": False,
        "pending_fields": len({item["path"] for item in checks.conditions if item["status"] == "pending"}),
        "notes": ["Tik R620LT ir R756LT pateiktų skaičių lygybės; mokesčiai neskaičiuojami, trūkstamos reikšmės nekuriamos."],
    }
