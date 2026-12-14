from __future__ import annotations

from typing import Any

from app.schemas.declaration_data import ValidationIssue, ValidationResult


def _get_path(obj: dict[str, Any], path: str) -> Any:
    """
    Minimal json_path getter:
    path like: shipment.delivery_terms.incoterm_code
    supports list index: items[0].commodity_code.cn_code
    """
    cur: Any = obj
    parts = path.split(".")
    for part in parts:
        if "[" in part and part.endswith("]"):
            name, idx_str = part[:-1].split("[", 1)
            cur = cur.get(name) if isinstance(cur, dict) else None
            if not isinstance(cur, list):
                return None
            try:
                idx = int(idx_str)
            except ValueError:
                return None
            if idx < 0 or idx >= len(cur):
                return None
            cur = cur[idx]
        else:
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur is None:
            return None
    return cur


def _missing(obj: dict[str, Any], path: str) -> bool:
    v = _get_path(obj, path)
    if v is None:
        return True
    if isinstance(v, str) and v.strip() == "":
        return True
    return False


def _level_from_order_status(order_status: str) -> str:
    # Phase D3 mapping
    if order_status in ("new",):
        return "draft"
    if order_status in ("in_review", "waiting_client"):
        return "review"
    if order_status in ("prepared", "submitted", "released", "done"):
        return "ready_to_submit"
    return "draft"


def validate_declaration(*, message_type: str, data_json: dict[str, Any], order_status: str) -> ValidationResult:
    level = _level_from_order_status(order_status)
    issues: list[ValidationIssue] = []

    # Level 1: draft (very light)
    if level == "draft":
        if message_type not in ("IE513", "IE515", "IE413", "CC013C"):
            issues.append(
                ValidationIssue(
                    code="UNKNOWN_MESSAGE_TYPE",
                    json_path="meta.message_type",
                    severity="error",
                    message_lt="Neatpažintas message_type (leidžiami: IE513, IE515, IE413, CC013C).",
                )
            )
        # minimal content check
        items = data_json.get("items")
        shipment = data_json.get("shipment")
        if not items and not shipment:
            issues.append(
                ValidationIssue(
                    code="EMPTY_DATA",
                    json_path="data_json",
                    severity="warn",
                    message_lt="Duomenys tušti: nėra nei shipment, nei items.",
                )
            )
        status = "invalid" if any(i.severity == "error" for i in issues) else "valid"
        return ValidationResult(level=level, status=status, issues=issues)

    # Level 2/3: review / ready_to_submit
    # Core required sets (draft based on D3)
    def req(path: str, msg: str):
        if _missing(data_json, path):
            issues.append(
                ValidationIssue(code="REQUIRED_MISSING", json_path=path, severity="error", message_lt=msg)
            )

    def warn_if(path: str, msg: str):
        if _missing(data_json, path):
            issues.append(
                ValidationIssue(code="RECOMMENDED_MISSING", json_path=path, severity="warn", message_lt=msg)
            )

    # Shared: at least one item
    items = data_json.get("items")
    if not isinstance(items, list) or len(items) == 0:
        issues.append(
            ValidationIssue(
                code="NO_ITEMS",
                json_path="items",
                severity="error" if level == "ready_to_submit" else "warn",
                message_lt="Nėra prekių eilučių (items).",
            )
        )

    if message_type in ("IE513", "IE515"):
        # Offices
        req("customs_offices.export.reference_number", "Trūksta eksporto įstaigos kodo (CustomsOfficeOfExport).")
        req("customs_offices.exit.reference_number", "Trūksta išvykimo įstaigos kodo (CustomsOfficeOfExit).")
        req(
            "customs_offices.presentation.reference_number",
            "Trūksta pateikimo įstaigos kodo (CustomsOfficeOfPresentation).",
        )
        # Parties
        req("parties.declarant.identification_number", "Trūksta deklaranto identifikacijos (EORI/ID).")
        req("parties.exporter.identification_number", "Trūksta eksportuotojo identifikacijos (EORI/ID).")
        # Countries / Incoterms
        req("shipment.country_of_export", "Trūksta country_of_export.")
        req("shipment.country_of_destination", "Trūksta country_of_destination.")
        req("shipment.delivery_terms.incoterm_code", "Trūksta Incoterm kodo.")
        req("shipment.delivery_terms.location", "Trūksta Incoterm vietos (location).")

        # Financials
        if level == "ready_to_submit":
            req("declaration.invoice_currency", "Trūksta invoice_currency.")
            req("declaration.total_amount_invoiced", "Trūksta total_amount_invoiced.")

        # Conditional: exchange rate if currency != EUR
        cur = _get_path(data_json, "declaration.invoice_currency")
        if isinstance(cur, str) and cur.strip().upper() != "" and cur.strip().upper() != "EUR":
            if _missing(data_json, "declaration.exchange_rate"):
                issues.append(
                    ValidationIssue(
                        code="REQUIRED_CONDITIONAL",
                        json_path="declaration.exchange_rate",
                        severity="error" if level == "ready_to_submit" else "warn",
                        message_lt="Kai invoice_currency ≠ EUR, reikia exchange_rate.",
                    )
                )

        # Item minimum (first item checks)
        if isinstance(items, list) and len(items) > 0:
            req("items[0].description", "Trūksta pirmos prekės aprašymo (description).")
            req("items[0].commodity_code.cn_code", "Trūksta pirmos prekės CN kodo (cn_code).")
            req("items[0].procedure.requested", "Trūksta pirmos prekės requested procedure.")
            req("items[0].masses.gross", "Trūksta pirmos prekės gross mass.")
            req("items[0].masses.net", "Trūksta pirmos prekės net mass.")
            req("items[0].packaging[0].type_of_packages", "Trūksta pirmos prekės pakuotės tipo.")
            req("items[0].packaging[0].number_of_packages", "Trūksta pirmos prekės pakuočių skaičiaus.")

        if message_type == "IE515":
            # LRN appears in sample; make it required only in ready_to_submit
            if level == "ready_to_submit":
                req("declaration.lrn", "IE515 atveju trūksta LRN (declaration.lrn).")
            else:
                warn_if("declaration.lrn", "Rekomenduojama nurodyti LRN (declaration.lrn).")

    elif message_type == "IE413":
        req("customs_offices.import.reference_number", "Trūksta importo įstaigos kodo (CustomsOfficeOfImport).")
        req(
            "customs_offices.presentation.reference_number",
            "Trūksta pateikimo įstaigos kodo (CustomsOfficeOfPresentation).",
        )
        req(
            "customs_offices.supervising.reference_number",
            "Trūksta prižiūrinčios įstaigos kodo (SupervisingCustomsOffice).",
        )
        req("parties.declarant.identification_number", "Trūksta deklaranto identifikacijos (EORI/ID).")
        req("parties.importer.identification_number", "Trūksta importuotojo identifikacijos (EORI/ID).")
        req("shipment.country_of_dispatch", "Trūksta country_of_dispatch.")
        req("shipment.country_of_destination", "Trūksta country_of_destination.")
        req("shipment.delivery_terms.incoterm_code", "Trūksta Incoterm kodo.")

        if level == "ready_to_submit":
            req("declaration.invoice_currency", "Trūksta invoice_currency.")
            req("declaration.total_amount_invoiced", "Trūksta total_amount_invoiced.")

        if isinstance(items, list) and len(items) > 0:
            req("items[0].commodity_code.cn_code", "Trūksta pirmos prekės CN kodo (cn_code).")
            req("items[0].duties_and_taxes.method_of_payment", "Trūksta mokesčių apmokėjimo metodo.")
            req("items[0].valuation.valuation_method", "Trūksta valuation_method.")

    elif message_type == "CC013C":
        # TR/NCTS: meta must include recipient + type
        req("meta.message_identification", "Trūksta messageIdentification.")
        req("meta.message_sender", "Trūksta messageSender.")
        req("meta.message_recipient", "Trūksta messageRecipient.")
        req("meta.message_type", "Trūksta messageType.")

        req("customs_offices.departure.reference_number", "Trūksta išvykimo įstaigos (departure) kodo.")
        req("customs_offices.destination_declared.reference_number", "Trūksta paskirties (destination declared) kodo.")
        req("transit.transit_operation.mrn", "Trūksta transit MRN.")
        req("transit.guarantee.guarantee_type", "Trūksta guarantee_type.")
        req("transit.guarantee.references[0].grn", "Trūksta guarantee GRN.")
        req("transit.guarantee.references[0].amount_to_be_covered", "Trūksta guarantee amount_to_be_covered.")
        req("transit.guarantee.references[0].currency", "Trūksta guarantee currency.")
        req("transit.guarantee.references[0].access_code", "Trūksta guarantee access_code.")
        req("parties.holder_of_transit.identification_number", "Trūksta HolderOfTheTransitProcedure identifikacijos.")

        if isinstance(items, list) and len(items) > 0:
            req("items[0].description", "Trūksta pirmos prekės aprašymo (description).")
            req("items[0].commodity_code.cn_code", "Trūksta pirmos prekės CN kodo (cn_code).")
            req("items[0].masses.gross", "Trūksta pirmos prekės gross mass.")
            req("items[0].masses.net", "Trūksta pirmos prekės net mass.")
            req("items[0].packaging[0].type_of_packages", "Trūksta pirmos prekės pakuotės tipo.")
            req("items[0].packaging[0].number_of_packages", "Trūksta pirmos prekės pakuočių skaičiaus.")
    else:
        issues.append(
            ValidationIssue(
                code="UNKNOWN_MESSAGE_TYPE",
                json_path="meta.message_type",
                severity="error",
                message_lt="Neatpažintas message_type (leidžiami: IE513, IE515, IE413, CC013C).",
            )
        )

    status = "invalid" if any(i.severity == "error" for i in issues) else "valid"
    return ValidationResult(level=level, status=status, issues=issues)
