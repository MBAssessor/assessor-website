from __future__ import annotations

from typing import Any
import xml.etree.ElementTree as ET


def generate_declaration_xml(dataset: dict) -> str:
    root = ET.Element("DeclarationDraft")

    _set_text(root, "DraftId", _stringify(dataset.get("draft_id")))
    _set_text(root, "ClientId", _stringify(dataset.get("client_id")))

    invoice = dataset.get("invoice") if isinstance(dataset.get("invoice"), dict) else {}
    packing = dataset.get("packing") if isinstance(dataset.get("packing"), dict) else {}
    transport = dataset.get("transport") if isinstance(dataset.get("transport"), dict) else {}
    certificates = dataset.get("certificates") if isinstance(dataset.get("certificates"), dict) else {}
    warnings = dataset.get("warnings") if isinstance(dataset.get("warnings"), list) else []

    invoice_el = ET.SubElement(root, "Invoice")
    _set_text(invoice_el, "Number", _stringify(invoice.get("invoice_number")))
    _set_text(invoice_el, "Date", _stringify(invoice.get("invoice_date")))
    _set_text(invoice_el, "Total", _stringify(invoice.get("total_amount")))
    _set_text(invoice_el, "Currency", _stringify(invoice.get("currency")))
    _set_text(invoice_el, "Incoterm", _stringify(invoice.get("incoterm")))

    packing_el = ET.SubElement(root, "Packing")
    _set_text(packing_el, "NetWeight", _stringify(packing.get("net_weight")))
    _set_text(packing_el, "GrossWeight", _stringify(packing.get("gross_weight")))
    _set_text(packing_el, "PackageCount", _stringify(packing.get("package_count")))

    transport_el = ET.SubElement(root, "Transport")
    _set_text(transport_el, "CMR", _stringify(transport.get("cmr_number")))
    _set_text(transport_el, "AWB", _stringify(transport.get("awb_number")))
    _set_text(transport_el, "N760", _stringify(transport.get("n760_number")))

    certificates_el = ET.SubElement(root, "Certificates")
    _set_text(certificates_el, "EUR1", _stringify(certificates.get("eur1_number")))
    _set_text(certificates_el, "CHEDPP", _stringify(certificates.get("chedpp_number")))
    _set_text(certificates_el, "VET", _stringify(certificates.get("veterinary_cert_number")))
    _set_text(
        certificates_el,
        "PHYTO",
        _stringify(certificates.get("phytosanitary_cert_number")),
    )
    _set_text(certificates_el, "EU001", _stringify(certificates.get("eu001_number")))
    _set_text(certificates_el, "X061", _stringify(certificates.get("x061_number")))
    _set_text(
        certificates_el,
        "ARRIVAL_DECL",
        _stringify(certificates.get("arrival_decl_number")),
    )

    warnings_el = ET.SubElement(root, "Warnings")
    for warning in warnings:
        if isinstance(warning, str):
            _set_text(warnings_el, "Warning", warning.strip())

    return ET.tostring(root, encoding="unicode")


def _set_text(parent: ET.Element, tag: str, value: str) -> None:
    child = ET.SubElement(parent, tag)
    child.text = value


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    return str(value)
