from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.core.config import settings
from app.models.order import Order
from app.services.declaration_dataset_preview import build_dataset_from_order
from app.services.imdas_ie513_validate import validate_ie513_ex
from app.services.xml_validation_hardening import normalize_validation_results
from app.services.xml_generate import generate_xml_from_data_json


def generated_at_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def map_dataset_to_ie513_data_json(dataset: dict[str, Any]) -> dict[str, Any]:
    invoice = dataset.get("invoice") if isinstance(dataset.get("invoice"), dict) else {}
    shipment = dataset.get("shipment") if isinstance(dataset.get("shipment"), dict) else {}
    transport = dataset.get("transport") if isinstance(dataset.get("transport"), dict) else {}

    invoice_currency = invoice.get("currency") or settings.IMDAS_DEFAULT_CURRENCY
    transport_doc_no = transport.get("document_no")
    gross_weight_kg = shipment.get("gross_weight_kg")
    net_weight_kg = shipment.get("net_weight_kg")

    return {
        "meta": {
            "message_type": "IE513",
            "message_sender": settings.IMDAS_MESSAGE_SENDER,
        },
        "declaration": {
            "declaration_type": "EX",
            "additional_declaration_type": "A",
            "security": "2",
            "invoice_currency": invoice_currency,
            "exchange_rate": 1.0,
            "total_amount_invoiced": invoice.get("total_amount"),
            "mrn": "",
        },
        "customs_offices": {
            "export": {"reference_number": ""},
            "exit": {"reference_number": ""},
            "presentation": {"reference_number": ""},
        },
        "parties": {
            "declarant": {"identification_number": ""},
            "exporter": {"identification_number": ""},
            "representative": {"identification_number": "", "status": ""},
        },
        "shipment": {
            "country_of_export": "LT",
            "country_of_destination": "",
            "nature_of_transaction": "",
            "gross_mass": gross_weight_kg,
            "delivery_terms": {"incoterm_code": "", "location": "", "country": ""},
            "consignment": {
                "container_indicator": 0,
                "inland_mode_of_transport": "",
                "mode_of_transport_at_border": "",
                "location_of_goods": {
                    "type_of_location": "",
                    "qualifier_of_identification": "",
                    "authorisation_number": "",
                },
                "departure_transport_means": {
                    "type_of_identification": "41",
                    "identification_number": transport_doc_no,
                    "nationality": "LT",
                },
                "active_border_transport_means": {
                    "type_of_identification": "41",
                    "identification_number": transport_doc_no,
                    "nationality": "LT",
                },
            },
        },
        "items": [
            {
                "goods_item_number": "1",
                "description": invoice.get("number") or "MVP preview item",
                "commodity_code": {"cn_code": "00000000", "hs_subheading": "0000"},
                "masses": {
                    "gross": gross_weight_kg if gross_weight_kg not in (None, "") else 0,
                    "net": net_weight_kg if net_weight_kg not in (None, "") else 0,
                },
                "country_of_origin": "LT",
                "procedure": {"requested": "", "previous": ""},
                "packaging": [
                    {
                        "sequence_number": 1,
                        "type_of_packages": "PK",
                        "number_of_packages": shipment.get("packages_count") or 1,
                        "shipping_marks": "MVP",
                    }
                ],
            }
        ],
    }


def _non_blocking_validation(xml_text: str) -> dict[str, Any]:
    try:
        report = validate_ie513_ex(xml_text)
        if isinstance(report, dict):
            return normalize_validation_results(report)
    except Exception as exc:
        return normalize_validation_results(
            {
                "ok": True,
                "errors": [
                    {
                        "path": "/",
                        "message": f"validation_unavailable:{type(exc).__name__}",
                        "severity": "warning",
                        "code": "IE513.VALIDATION.UNAVAILABLE",
                    }
                ],
            }
        )
    return normalize_validation_results({"ok": True, "errors": []})


def build_declaration_xml_preview(
    order: Order,
    draft_data: dict[str, Any] | None,
) -> dict[str, Any]:
    dataset, dataset_missing_fields = build_dataset_from_order(order, draft_data or {})
    data_json = map_dataset_to_ie513_data_json(dataset)
    generated = generate_xml_from_data_json(message_type="IE513", data_json=data_json)
    validation = _non_blocking_validation(generated.xml_text)

    return {
        "order_id": int(order.id),
        "message_type": generated.message_type,
        "xml_text": generated.xml_text,
        "dataset_missing_fields": dataset_missing_fields,
        "validation": validation,
        "source": "draft_fields",
        "generated_at": generated_at_iso(),
    }
