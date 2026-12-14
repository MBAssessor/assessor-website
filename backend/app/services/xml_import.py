from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional
import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class ImportedDeclaration:
    message_type: str
    data_json: dict[str, Any]


def _local(tag: str) -> str:
    # "{ns}IE513" -> "IE513"
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _find_text(node: ET.Element, path: list[str]) -> Optional[str]:
    """
    Finds text by a localname path ignoring namespaces.
    Example path: ["Declaration","mrn"] starting from root element.
    Returns stripped text or None.
    """
    cur = node
    for p in path:
        found = None
        for ch in list(cur):
            if _local(ch.tag) == p:
                found = ch
                break
        if found is None:
            return None
        cur = found
    if cur.text is None:
        return None
    val = cur.text.strip()
    return val if val != "" else None


def _find_text_deep(node: ET.Element, path: list[str]) -> Optional[str]:
    """
    Like _find_text, but if the target element has nested nodes and .text is empty,
    returns concatenated itertext().
    """
    cur = node
    for p in path:
        found = None
        for ch in list(cur):
            if _local(ch.tag) == p:
                found = ch
                break
        if found is None:
            return None
        cur = found

    # first try .text
    if cur.text and cur.text.strip():
        return cur.text.strip()

    # fallback: deep text
    deep = "".join([t.strip() for t in cur.itertext() if t and t.strip()])
    return deep if deep else None


def _find_all(node: ET.Element, child_name: str) -> list[ET.Element]:
    return [ch for ch in list(node) if _local(ch.tag) == child_name]


def _as_float(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    try:
        return float(s.replace(",", "."))
    except Exception:
        return None


def _infer_message_type(root: ET.Element) -> str:
    return _local(root.tag)


def import_customs_xml(xml_bytes: bytes, *, override_message_type: str | None = None) -> ImportedDeclaration:
    root = ET.fromstring(xml_bytes)
    message_type = (override_message_type or _infer_message_type(root)).strip()

    if message_type not in ("IE513", "IE515", "IE413", "CC013C"):
        raise ValueError(f"Unsupported message_type: {message_type}")

    if message_type in ("IE513", "IE515", "IE413"):
        return _import_mdas(root, message_type)

    return _import_tr_ncts(root)


def _import_mdas(root: ET.Element, message_type: str) -> ImportedDeclaration:
    # root is IE513/IE515/IE413
    data: dict[str, Any] = {
        "meta": {
            "message_type": message_type,
            "message_identification": _find_text(root, ["messageIdentification"]) or "",
            "message_sender": _find_text_deep(root, ["messageSender"]) or (_find_text(root, ["messageSender"]) or ""),
            "preparation_datetime": _find_text(root, ["preparationDateAndTime"]) or "",
        },
        "declaration": {
            "mrn": _find_text(root, ["Declaration", "mrn"]) or "",
            "lrn": _find_text(root, ["Declaration", "lrn"]) or "",
            "declaration_type": _find_text(root, ["Declaration", "declarationType"]) or "",
            "additional_declaration_type": _find_text(root, ["Declaration", "additionalDeclarationType"]) or "",
            "security": _find_text(root, ["Declaration", "security"]) or "",
            "invoice_currency": _find_text(root, ["Declaration", "invoiceCurrency"]) or "",
            "exchange_rate": _as_float(_find_text(root, ["Declaration", "exchangeRate"])),
            "total_amount_invoiced": _as_float(_find_text(root, ["Declaration", "totalAmountInvoiced"])),
        },
        "customs_offices": {
            "export": {"reference_number": _find_text(root, ["Declaration", "CustomsOfficeOfExport", "referenceNumber"]) or ""},
            "exit": {"reference_number": _find_text(root, ["Declaration", "CustomsOfficeOfExit", "referenceNumber"]) or ""},
            "presentation": {"reference_number": _find_text(root, ["Declaration", "CustomsOfficeOfPresentation", "referenceNumber"]) or ""},
            "import": {"reference_number": _find_text(root, ["Declaration", "CustomsOfficeOfImport", "referenceNumber"]) or ""},
            "supervising": {"reference_number": _find_text(root, ["Declaration", "SupervisingCustomsOffice", "referenceNumber"]) or ""},
        },
        "parties": {
            "declarant": {"identification_number": _find_text(root, ["Declaration", "Declarant", "identificationNumber"]) or ""},
            "exporter": {"identification_number": _find_text(root, ["Declaration", "Exporter", "identificationNumber"]) or ""},
            "importer": {"identification_number": _find_text(root, ["Declaration", "Importer", "identificationNumber"]) or ""},
            "representative": {
                "identification_number": _find_text(root, ["Declaration", "Representative", "identificationNumber"]) or "",
                "status": _find_text(root, ["Declaration", "Representative", "status"]) or "",
            },
        },
        "shipment": {
            "country_of_export": _find_text(root, ["Declaration", "GoodsShipment", "countryOfExport"]) or "",
            "country_of_dispatch": _find_text(root, ["Declaration", "GoodsShipment", "countryOfDispatch"]) or "",
            "country_of_destination": _find_text(root, ["Declaration", "GoodsShipment", "countryOfDestination"]) or "",
            "nature_of_transaction": _find_text(root, ["Declaration", "GoodsShipment", "natureOfTransaction"]) or "",
            "delivery_terms": {
                "incoterm_code": _find_text(root, ["Declaration", "GoodsShipment", "DeliveryTerms", "incotermCode"]) or "",
                "location": _find_text(root, ["Declaration", "GoodsShipment", "DeliveryTerms", "location"]) or "",
                "country": _find_text(root, ["Declaration", "GoodsShipment", "DeliveryTerms", "country"]) or "",
            },
            "gross_mass": _as_float(_find_text(root, ["Declaration", "GoodsShipment", "Consignment", "grossMass"])),
            "consignment": {
                "container_indicator": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "containerIndicator"]),
                "inland_mode_of_transport": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "inlandModeOfTransport"]) or "",
                "mode_of_transport_at_border": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "modeOfTransportAtBorder"]) or "",
                "location_of_goods": {
                    "type_of_location": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "LocationOfGoods", "typeOfLocation"]) or "",
                    "qualifier_of_identification": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "LocationOfGoods", "qualifierOfIdentification"]) or "",
                    "authorisation_number": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "LocationOfGoods", "authorisationNumber"]) or "",
                },
                "departure_transport_means": {
                    "type_of_identification": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "DepartureTransportMeans", "typeOfIdentification"]) or "",
                    "identification_number": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "DepartureTransportMeans", "identificationNumber"]) or "",
                    "nationality": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "DepartureTransportMeans", "nationality"]) or "",
                },
                "active_border_transport_means": {
                    "type_of_identification": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "ActiveBorderTransportMeans", "typeOfIdentification"]) or "",
                    "identification_number": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "ActiveBorderTransportMeans", "identificationNumber"]) or "",
                    "nationality": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "ActiveBorderTransportMeans", "nationality"]) or "",
                },
                "transport_charges": {"method_of_payment": _find_text(root, ["Declaration", "GoodsShipment", "Consignment", "TransportCharges", "methodOfPayment"]) or ""},
                "transport_documents": [],
                "country_of_routing": [],
            },
            "previous_documents": [],
            "supporting_documents": [],
        },
        "items": [],
        "attachments": [],
    }

    # MDAS: messageSender often has nested structure, use Representative.identificationNumber as fallback
    if not data["meta"].get("message_sender") or data["meta"]["message_sender"].startswith("/"):
        rep_id = _find_text(root, ["Declaration", "Representative", "identificationNumber"])
        if rep_id:
            data["meta"]["message_sender"] = rep_id

    # IE413: financial fields are under GoodsShipment in many cases
    if message_type == "IE413":
        if not data["declaration"].get("invoice_currency"):
            data["declaration"]["invoice_currency"] = _find_text(root, ["Declaration", "GoodsShipment", "invoiceCurrency"]) or ""
        if data["declaration"].get("exchange_rate") is None:
            data["declaration"]["exchange_rate"] = _as_float(_find_text(root, ["Declaration", "GoodsShipment", "exchangeRate"]))
        if data["declaration"].get("total_amount_invoiced") is None:
            data["declaration"]["total_amount_invoiced"] = _as_float(
                _find_text(root, ["Declaration", "GoodsShipment", "totalAmountInvoiced"])
            )

    # Items: GoodsShipment/GoodsItem (MDAS)
    goods_items = []
    decl = None
    for ch in list(root):
        if _local(ch.tag) == "Declaration":
            decl = ch
            break
    if decl is not None:
        gs = None
        for ch in list(decl):
            if _local(ch.tag) == "GoodsShipment":
                gs = ch
                break
        if gs is not None:
            goods_items = _find_all(gs, "GoodsItem")

    items_out: list[dict[str, Any]] = []
    for gi in goods_items:
        item = {
            "goods_item_number": _find_text(gi, ["goodsItemNumber"]) or "",
            "description": _find_text(gi, ["descriptionOfGoods"]) or "",
            "country_of_origin": _find_text(gi, ["countryOfOrigin"]) or "",
            "commodity_code": {
                "cn_code": _find_text(gi, ["CommodityCode", "combinedNomenclatureCode"]) or "",
                "hs_subheading": _find_text(gi, ["CommodityCode", "harmonisedSystemSubheadingCode"]) or "",
                "taric_code": _find_text(gi, ["CommodityCode", "taricCode"]) or "",
            },
            "procedure": {
                "requested": _find_text(gi, ["Procedure", "requestedProcedure"]) or "",
                "previous": _find_text(gi, ["Procedure", "previousProcedure"]) or "",
            },
            "masses": {
                "gross": _as_float(_find_text(gi, ["grossMass"])),
                "net": _as_float(_find_text(gi, ["netMass"])),
            },
            "packaging": [],
            "supporting_documents": [],
            "previous_documents": [],
            "additional_references": [],
            "transport_documents": [],
            "duties_and_taxes": {
                "method_of_payment": _find_text(gi, ["DutiesAndTaxes", "methodOfPayment"]) or "",
                "total_duties_and_taxes_amount": _as_float(_find_text(gi, ["totalDutiesAndTaxesAmount"])),
                "lines": [],
            },
            "valuation": {
                "valuation_method": _find_text(gi, ["valuationMethod"]) or "",
                "valuation_indicators": _find_text(gi, ["valuationIndicators"]) or "",
            },
        }

        # Packaging
        for p in _find_all(gi, "Packaging"):
            item["packaging"].append(
                {
                    "sequence_number": int(_find_text(p, ["sequenceNumber"]) or "1"),
                    "type_of_packages": _find_text(p, ["typeOfPackages"]) or "",
                    "number_of_packages": int(_find_text(p, ["numberOfPackages"]) or "0") or None,
                    "shipping_marks": _find_text(p, ["shippingMarks"]) or "",
                }
            )

        # SupportingDocument (line-level)
        for sd in _find_all(gi, "SupportingDocument"):
            item["supporting_documents"].append(
                {
                    "sequence_number": int(_find_text(sd, ["sequenceNumber"]) or "1"),
                    "type": _find_text(sd, ["type"]) or "",
                    "reference_number": _find_text(sd, ["referenceNumber"]) or "",
                    "date_of_validity": _find_text(sd, ["dateOfValidity"]) or "",
                    "document_line_item_number": _find_text(sd, ["documentLineItemNumber"]) or "",
                }
            )

        # PreviousDocument (line-level)
        for pd in _find_all(gi, "PreviousDocument"):
            item["previous_documents"].append(
                {
                    "sequence_number": int(_find_text(pd, ["sequenceNumber"]) or "1"),
                    "type": _find_text(pd, ["type"]) or "",
                    "reference_number": _find_text(pd, ["referenceNumber"]) or "",
                }
            )

        # AdditionalReference (line-level)
        for ar in _find_all(gi, "AdditionalReference"):
            item["additional_references"].append(
                {
                    "sequence_number": int(_find_text(ar, ["sequenceNumber"]) or "1"),
                    "type": _find_text(ar, ["type"]) or "",
                    "reference_number": _find_text(ar, ["referenceNumber"]) or "",
                }
            )

        items_out.append(item)

    data["items"] = items_out

    # Attachment block from IE413 sample: IE413/DOK.pdf/*
    if message_type == "IE413":
        # any child under root that is not Declaration/meta fields is treated as attachment container
        for ch in list(root):
            if _local(ch.tag) in ("Declaration", "messageIdentification", "messageSender", "preparationDateAndTime"):
                continue
            # e.g. tag "DOK.pdf"
            name = _local(ch.tag)
            mime = _find_text(ch, ["mimeType"]) or ""
            desc = _find_text(ch, ["description"]) or ""
            content = _find_text(ch, ["content"])
            data["attachments"].append(
                {"name": name, "mime_type": mime, "description": desc, "content_present": bool(content)}
            )

    return ImportedDeclaration(message_type=message_type, data_json=data)


def _import_tr_ncts(root: ET.Element) -> ImportedDeclaration:
    # root is CC013C
    message_type = _local(root.tag)

    data: dict[str, Any] = {
        "meta": {
            "message_type": message_type,
            "message_identification": _find_text(root, ["messageIdentification"]) or "",
            "message_sender": _find_text(root, ["messageSender"]) or "",
            "message_recipient": _find_text(root, ["messageRecipient"]) or "",
            "message_type": _find_text(root, ["messageType"]) or "",
            "preparation_datetime": _find_text(root, ["preparationDateAndTime"]) or "",
        },
        "customs_offices": {
            "departure": {"reference_number": _find_text(root, ["CustomsOfficeOfDeparture", "referenceNumber"]) or ""},
            "destination_declared": {"reference_number": _find_text(root, ["CustomsOfficeOfDestinationDeclared", "referenceNumber"]) or ""},
        },
        "parties": {
            "holder_of_transit": {"identification_number": _find_text(root, ["HolderOfTheTransitProcedure", "identificationNumber"]) or ""},
            "representative": {
                "identification_number": _find_text(root, ["Representative", "identificationNumber"]) or "",
                "status": _find_text(root, ["Representative", "status"]) or "",
            },
            "consignor": {"identification_number": _find_text(root, ["Consignment", "Consignor", "identificationNumber"]) or ""},
            "carrier": {"identification_number": _find_text(root, ["Consignment", "Carrier", "identificationNumber"]) or ""},
        },
        "shipment": {
            "gross_mass": _as_float(_find_text(root, ["Consignment", "grossMass"])),
            "consignment": {
                "container_indicator": _find_text(root, ["Consignment", "containerIndicator"]),
                "inland_mode_of_transport": _find_text(root, ["Consignment", "inlandModeOfTransport"]) or "",
                "mode_of_transport_at_the_border": _find_text(root, ["Consignment", "modeOfTransportAtTheBorder"]) or "",
                "location_of_goods": {
                    "type_of_location": _find_text(root, ["Consignment", "LocationOfGoods", "typeOfLocation"]) or "",
                    "qualifier_of_identification": _find_text(root, ["Consignment", "LocationOfGoods", "qualifierOfIdentification"]) or "",
                    "authorisation_number": _find_text(root, ["Consignment", "LocationOfGoods", "authorisationNumber"]) or "",
                },
                "departure_transport_means": {
                    "type_of_identification": _find_text(root, ["Consignment", "DepartureTransportMeans", "typeOfIdentification"]) or "",
                    "identification_number": _find_text(root, ["Consignment", "DepartureTransportMeans", "identificationNumber"]) or "",
                    "nationality": _find_text(root, ["Consignment", "DepartureTransportMeans", "nationality"]) or "",
                },
                "active_border_transport_means": {
                    "type_of_identification": _find_text(root, ["Consignment", "ActiveBorderTransportMeans", "typeOfIdentification"]) or "",
                    "identification_number": _find_text(root, ["Consignment", "ActiveBorderTransportMeans", "identificationNumber"]) or "",
                    "nationality": _find_text(root, ["Consignment", "ActiveBorderTransportMeans", "nationality"]) or "",
                    "customs_office_at_border_reference_number": _find_text(root, ["Consignment", "ActiveBorderTransportMeans", "customsOfficeAtBorderReferenceNumber"]) or "",
                },
            },
        },
        "transit": {
            "transit_operation": {
                "mrn": _find_text(root, ["TransitOperation", "MRN"]) or "",
                "declaration_type": _find_text(root, ["TransitOperation", "declarationType"]) or "",
                "additional_declaration_type": _find_text(root, ["TransitOperation", "additionalDeclarationType"]) or "",
                "security": _find_text(root, ["TransitOperation", "security"]) or "",
                "limit_date": _find_text(root, ["TransitOperation", "limitDate"]) or "",
                "reduced_dataset_indicator": _find_text(root, ["TransitOperation", "reducedDatasetIndicator"]) or "",
                "amendment_type_flag": _find_text(root, ["TransitOperation", "amendmentTypeFlag"]) or "",
                "binding_itinerary": _find_text(root, ["TransitOperation", "bindingItinerary"]) or "",
            },
            "guarantee": {
                "guarantee_type": _find_text(root, ["Guarantee", "guaranteeType"]) or "",
                "references": [
                    {
                        "sequence_number": int(_find_text(root, ["Guarantee", "GuaranteeReference", "sequenceNumber"]) or "1"),
                        "grn": _find_text(root, ["Guarantee", "GuaranteeReference", "GRN"]) or "",
                        "amount_to_be_covered": _as_float(_find_text(root, ["Guarantee", "GuaranteeReference", "amountToBeCovered"])),
                        "currency": _find_text(root, ["Guarantee", "GuaranteeReference", "currency"]) or "",
                        "access_code": _find_text(root, ["Guarantee", "GuaranteeReference", "accessCode"]) or "",
                    }
                ],
            },
        },
        "items": [],
    }

    # Items in TR are nested in Consignment/HouseConsignment/ConsignmentItem
    # We'll flatten to items[]
    cons = None
    for ch in list(root):
        if _local(ch.tag) == "Consignment":
            cons = ch
            break
    if cons is not None:
        for hc in _find_all(cons, "HouseConsignment"):
            for ci in _find_all(hc, "ConsignmentItem"):
                commodity = None
                for ch2 in list(ci):
                    if _local(ch2.tag) == "Commodity":
                        commodity = ch2
                        break
                desc = _find_text(commodity, ["descriptionOfGoods"]) if commodity is not None else ""
                cn = _find_text(commodity, ["CommodityCode", "combinedNomenclatureCode"]) if commodity is not None else ""
                hs = _find_text(commodity, ["CommodityCode", "harmonizedSystemSubHeadingCode"]) if commodity is not None else ""
                gross = _as_float(_find_text(commodity, ["GoodsMeasure", "grossMass"])) if commodity is not None else None
                net = _as_float(_find_text(commodity, ["GoodsMeasure", "netMass"])) if commodity is not None else None

                item = {
                    "goods_item_number": _find_text(ci, ["goodsItemNumber"]) or _find_text(ci, ["declarationGoodsItemNumber"]) or "",
                    "description": desc or "",
                    "commodity_code": {"cn_code": cn or "", "hs_subheading": hs or ""},
                    "masses": {"gross": gross, "net": net},
                    "packaging": [],
                    "supporting_documents": [],
                    "previous_documents": [],
                }

                for p in _find_all(ci, "Packaging"):
                    item["packaging"].append(
                        {
                            "sequence_number": int(_find_text(p, ["sequenceNumber"]) or "1"),
                            "type_of_packages": _find_text(p, ["typeOfPackages"]) or "",
                            "number_of_packages": int(_find_text(p, ["numberOfPackages"]) or "0") or None,
                            "shipping_marks": _find_text(p, ["shippingMarks"]) or "",
                        }
                    )

                for sd in _find_all(ci, "SupportingDocument"):
                    item["supporting_documents"].append(
                        {
                            "sequence_number": int(_find_text(sd, ["sequenceNumber"]) or "1"),
                            "type": _find_text(sd, ["type"]) or "",
                            "reference_number": _find_text(sd, ["referenceNumber"]) or "",
                        }
                    )

                for pd in _find_all(ci, "PreviousDocument"):
                    item["previous_documents"].append(
                        {
                            "sequence_number": int(_find_text(pd, ["sequenceNumber"]) or "1"),
                            "type": _find_text(pd, ["type"]) or "",
                            "reference_number": _find_text(pd, ["referenceNumber"]) or "",
                        }
                    )

                data["items"].append(item)

    return ImportedDeclaration(message_type=message_type, data_json=data)
