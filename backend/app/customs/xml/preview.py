from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any


def _txt(parent: ET.Element, tag: str, value: Any) -> None:
    child = ET.SubElement(parent, tag)
    child.text = "" if value is None else str(value)


def generate_xml_preview(record_type: str, dataset: dict[str, Any]) -> str:
    metadata = dataset.get("metadata")
    if isinstance(metadata, dict) and "declaration_template" in metadata:
        return _canonical_ex_preview(record_type, metadata)
    root = ET.Element("DeclarationPreview")
    _txt(root, "SchemaVersion", dataset.get("schema_version"))
    _txt(root, "RecordType", record_type)

    parties = dataset.get("parties") if isinstance(dataset.get("parties"), dict) else {}
    parties_el = ET.SubElement(root, "Parties")
    for role in ("declarant", "consignor", "consignee"):
        role_data = parties.get(role) if isinstance(parties.get(role), dict) else {}
        role_el = ET.SubElement(parties_el, role.capitalize())
        _txt(role_el, "EORI", role_data.get("eori"))
        _txt(role_el, "Name", role_data.get("name"))
        _txt(role_el, "CountryCode", role_data.get("country_code"))

    goods_items = dataset.get("goods_items") if isinstance(dataset.get("goods_items"), list) else []
    goods_el = ET.SubElement(root, "GoodsItems")
    for item in sorted(
        [x for x in goods_items if isinstance(x, dict)],
        key=lambda x: int(x.get("line_no") or 0),
    ):
        item_el = ET.SubElement(goods_el, "GoodsItem")
        _txt(item_el, "LineNo", item.get("line_no"))
        _txt(item_el, "CommodityCode", item.get("commodity_code"))
        _txt(item_el, "Description", item.get("description"))
        _txt(item_el, "GrossMass", item.get("gross_mass"))
        _txt(item_el, "NetMass", item.get("net_mass"))
        _txt(item_el, "PackagesCount", item.get("packages_count"))

    transport = dataset.get("transport") if isinstance(dataset.get("transport"), dict) else {}
    transport_el = ET.SubElement(root, "Transport")
    _txt(transport_el, "ModeCode", transport.get("mode_code"))
    _txt(transport_el, "Identity", transport.get("identity"))
    _txt(transport_el, "NationalityCode", transport.get("nationality_code"))

    offices = dataset.get("offices") if isinstance(dataset.get("offices"), dict) else {}
    offices_el = ET.SubElement(root, "Offices")
    _txt(offices_el, "CustomsOfficeExport", offices.get("customs_office_export"))
    _txt(offices_el, "CustomsOfficeExit", offices.get("customs_office_exit"))
    _txt(offices_el, "CustomsOfficeDestination", offices.get("customs_office_destination"))

    documents = dataset.get("documents") if isinstance(dataset.get("documents"), list) else []
    docs_el = ET.SubElement(root, "Documents")
    for doc in sorted(
        [x for x in documents if isinstance(x, dict)],
        key=lambda x: (str(x.get("type_code") or ""), int(x.get("document_id") or 0)),
    ):
        doc_el = ET.SubElement(docs_el, "Document")
        _txt(doc_el, "DocumentId", doc.get("document_id"))
        _txt(doc_el, "TypeCode", doc.get("type_code"))
        _txt(doc_el, "ReferenceNo", doc.get("reference_no"))

    return ET.tostring(root, encoding="unicode")


def _canonical_ex_preview(record_type: str, metadata: dict[str, Any]) -> str:
    """Render the saved EX tree, never the empty legacy goods_items projection.

    This is deliberately a DeclarationPreview, not an IE515 message. Local
    display settings never become transmission instructions. No LRN, envelope,
    signature or SAR/B/N conversion is invented, and the archive is immutable.
    """
    from fastapi import HTTPException
    from app.services.customs_forms import inspect, profile

    identifier = metadata.get("customs_form_id")
    if record_type != "EX" or identifier != "ex-ie515-3.10":
        raise HTTPException(422, "Šio blanko XML peržiūra dar neparengta. Duomenys nebuvo pakeisti.")
    tree = metadata["declaration_template"]
    # The same structural guard as the form rejects forged tags/system fields.
    # Incomplete draft values remain visible; this is no submission validation.
    inspect(identifier, tree)
    spec = profile(identifier)
    root = ET.Element("DeclarationPreview", {
        "format": "canonical-draft", "profile": identifier,
        "readyForSubmission": "false", "transmissionRulesApplied": "false",
    })
    _txt(root, "Notice", "Juodraščio duomenų peržiūra. Tai nėra muitinei teikiamas IE515 pranešimas.")

    def emit(parent, node, schema):
        value = node.get("text", "")
        # ElementTree escapes markup but does not reject XML 1.0 control chars.
        if any(not (ord(c) in (9, 10, 13) or 0x20 <= ord(c) <= 0xD7FF or
                    0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF)
               for c in value):
            raise HTTPException(422, "Deklaracijoje yra XML neleistinų simbolių. Duomenys nebuvo pakeisti.")
        element = ET.SubElement(parent, node["tag"])
        element.text = value
        # Schema order; retain every repeated row in its original order.
        # Only canonical tag/text/children enter XML. All metadata stays local.
        for child_schema in schema["children"]:
            for child in node.get("children", []):
                if child["tag"] == child_schema["tag"]:
                    emit(element, child, child_schema)

    emit(root, tree, spec["tree"])
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode")
