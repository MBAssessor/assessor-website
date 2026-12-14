from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
import uuid
from typing import Any

import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class GeneratedXml:
    message_type: str
    xml_text: str


def _t(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val).strip()
    return s if s != "" else None


def _set(parent: ET.Element, tag: str, value: Any) -> None:
    v = _t(value)
    if v is None:
        return
    ch = ET.SubElement(parent, tag)
    ch.text = v


def _dt_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _norm_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _norm_upper(val: Any) -> str | None:
    s = _norm_str(val)
    return s.upper() if s else None


def _norm_digits(val: Any) -> str | None:
    s = _norm_str(val)
    if not s:
        return None
    return re.sub(r"\D+", "", s)


def generate_xml_from_data_json(*, message_type: str, data_json: dict[str, Any]) -> GeneratedXml:
    """
    MVP generator:
    - supports IE513 only for Phase E1.2
    - deterministic build from normalized data_json
    """
    if message_type != "IE513":
        raise ValueError("Only IE513 is supported in Phase E1.2")

    xml_text = _generate_ie513(data_json)
    return GeneratedXml(message_type="IE513", xml_text=xml_text)


def _generate_ie513(data: dict[str, Any]) -> str:
    from app.core.config import settings
    ns = "http://lrmuitine.lt/mdas/IE513.xsd"
    ET.register_namespace("", ns)

    root = ET.Element(f"{{{ns}}}IE513")

    meta = data.get("meta") or {}
    decl = data.get("declaration") or {}
    offices = data.get("customs_offices") or {}
    parties = data.get("parties") or {}
    shipment = data.get("shipment") or {}
    cons = (shipment.get("consignment") or {}) if isinstance(shipment, dict) else {}
    delivery = shipment.get("delivery_terms") or {}
    items = data.get("items") or []

    # Header (POC defaults if missing)
    msg_id = _norm_str(meta.get("message_identification")) or f"POC-{uuid.uuid4().hex}"
    msg_sender = _norm_str(meta.get("message_sender")) or settings.IMDAS_MESSAGE_SENDER
    prep_dt = _norm_str(meta.get("preparation_datetime")) or _dt_now_iso()
    _set(root, "messageIdentification", msg_id)
    _set(root, "messageSender", msg_sender)
    _set(root, "preparationDateAndTime", prep_dt)

    d_el = ET.SubElement(root, "Declaration")

    # Declaration core
    _set(d_el, "mrn", decl.get("mrn") or "")
    _set(d_el, "declarationType", decl.get("declaration_type") or "EX")
    _set(d_el, "additionalDeclarationType", decl.get("additional_declaration_type") or "A")
    _set(d_el, "security", decl.get("security") or "")

    _set(d_el, "invoiceCurrency", _norm_upper(decl.get("invoice_currency")) or settings.IMDAS_DEFAULT_CURRENCY)
    _set(d_el, "exchangeRate", decl.get("exchange_rate") or 1.0)
    _set(d_el, "totalAmountInvoiced", decl.get("total_amount_invoiced") or 0)

    # Offices
    def _office(parent: ET.Element, tag: str, ref: str | None):
        off = ET.SubElement(parent, tag)
        _set(off, "referenceNumber", ref)

    _office(d_el, "CustomsOfficeOfExport", (offices.get("export") or {}).get("reference_number"))
    _office(d_el, "CustomsOfficeOfExit", (offices.get("exit") or {}).get("reference_number"))
    _office(d_el, "CustomsOfficeOfPresentation", (offices.get("presentation") or {}).get("reference_number"))

    # Parties (minimal)
    declarant = ET.SubElement(d_el, "Declarant")
    _set(declarant, "identificationNumber", ((parties.get("declarant") or {}).get("identification_number")))

    exporter = ET.SubElement(d_el, "Exporter")
    _set(exporter, "identificationNumber", ((parties.get("exporter") or {}).get("identification_number")))

    representative = ET.SubElement(d_el, "Representative")
    _set(representative, "identificationNumber", ((parties.get("representative") or {}).get("identification_number")))
    _set(representative, "status", ((parties.get("representative") or {}).get("status")))

    # GoodsShipment
    gs = ET.SubElement(d_el, "GoodsShipment")
    _set(gs, "countryOfExport", _norm_upper(shipment.get("country_of_export")))
    _set(gs, "countryOfDestination", _norm_upper(shipment.get("country_of_destination")))
    _set(gs, "natureOfTransaction", shipment.get("nature_of_transaction"))

    dt = ET.SubElement(gs, "DeliveryTerms")
    _set(dt, "incotermCode", (delivery.get("incoterm_code")))
    _set(dt, "location", (delivery.get("location")))
    _set(dt, "country", (delivery.get("country")))

    # Consignment
    con = ET.SubElement(gs, "Consignment")
    _set(con, "containerIndicator", cons.get("container_indicator"))
    _set(con, "inlandModeOfTransport", cons.get("inland_mode_of_transport"))
    _set(con, "modeOfTransportAtBorder", cons.get("mode_of_transport_at_border"))
    _set(con, "grossMass", shipment.get("gross_mass"))

    # LocationOfGoods
    loc = ET.SubElement(con, "LocationOfGoods")
    loc_data = cons.get("location_of_goods") or {}
    _set(loc, "typeOfLocation", loc_data.get("type_of_location"))
    _set(loc, "qualifierOfIdentification", loc_data.get("qualifier_of_identification"))
    _set(loc, "authorisationNumber", loc_data.get("authorisation_number"))

    # DepartureTransportMeans
    dep = ET.SubElement(con, "DepartureTransportMeans")
    dep_data = cons.get("departure_transport_means") or {}
    _set(dep, "typeOfIdentification", dep_data.get("type_of_identification"))
    _set(dep, "identificationNumber", dep_data.get("identification_number"))
    _set(dep, "nationality", dep_data.get("nationality"))

    # ActiveBorderTransportMeans
    ab = ET.SubElement(con, "ActiveBorderTransportMeans")
    ab_data = cons.get("active_border_transport_means") or {}
    _set(ab, "typeOfIdentification", ab_data.get("type_of_identification"))
    _set(ab, "identificationNumber", ab_data.get("identification_number"))
    _set(ab, "nationality", ab_data.get("nationality"))

    # TransportCharges
    tc = ET.SubElement(con, "TransportCharges")
    _set(tc, "methodOfPayment", ((cons.get("transport_charges") or {}).get("method_of_payment")))

    # Items (POC: ensure at least one stub item)
    if not isinstance(items, list):
        items = []
    if len(items) == 0:
        items = [
            {
                "goods_item_number": "1",
                "description": "TODO STUB: add goods",
                "commodity_code": {"cn_code": "00000000", "hs_subheading": "0000"},
                "masses": {"gross": 0, "net": 0},
                "country_of_origin": "LT",
                "procedure": {"requested": "", "previous": ""},
                "packaging": [
                    {
                        "sequence_number": 1,
                        "type_of_packages": "PK",
                        "number_of_packages": 1,
                        "shipping_marks": "POC",
                    }
                ],
            }
        ]

    for it in items:
        gi = ET.SubElement(gs, "GoodsItem")
        _set(gi, "goodsItemNumber", it.get("goods_item_number") or "")

        _set(gi, "descriptionOfGoods", _norm_str(it.get("description")) or "")
        _set(gi, "countryOfOrigin", _norm_upper(it.get("country_of_origin")) or "")

        cc = ET.SubElement(gi, "CommodityCode")
        ccd = it.get("commodity_code") or {}
        cn = _norm_digits(ccd.get("cn_code"))
        hs_sub = _norm_digits(ccd.get("hs_subheading"))
        _set(cc, "combinedNomenclatureCode", cn)
        _set(cc, "harmonisedSystemSubheadingCode", hs_sub)

        _set(gi, "grossMass", (it.get("masses") or {}).get("gross"))
        _set(gi, "netMass", (it.get("masses") or {}).get("net"))

        proc = ET.SubElement(gi, "Procedure")
        pr = it.get("procedure") or {}
        _set(proc, "requestedProcedure", pr.get("requested"))
        _set(proc, "previousProcedure", pr.get("previous"))

        # Packaging list
        for p in it.get("packaging") or []:
            pk = ET.SubElement(gi, "Packaging")
            _set(pk, "sequenceNumber", p.get("sequence_number"))
            _set(pk, "typeOfPackages", p.get("type_of_packages"))
            _set(pk, "numberOfPackages", p.get("number_of_packages"))
            _set(pk, "shippingMarks", p.get("shipping_marks"))

        # Supporting documents (line-level)
        for sd in it.get("supporting_documents") or []:
            sde = ET.SubElement(gi, "SupportingDocument")
            _set(sde, "sequenceNumber", sd.get("sequence_number"))
            _set(sde, "type", sd.get("type"))
            _set(sde, "referenceNumber", sd.get("reference_number"))
            _set(sde, "dateOfValidity", sd.get("date_of_validity"))

    # Produce XML
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")
