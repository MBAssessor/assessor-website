"""Conservative labelled and tabular observations from unchanged page text.

Input review is caller-validated source text/pages. This pure parser never
authenticates a source, makes a review decision or inherits document totals into
goods. Missing/ambiguous text is retained as a warning or null observation.
"""
from copy import deepcopy
from datetime import date
import re
from uuid import NAMESPACE_URL, uuid5

from app.domain.document_register.candidates import _validate
from app.domain.document_register.cross_document import _normalized, reconcile_documents
from app.domain.document_register.pdf_lines import _cells, _ALIASES


ANALYZER_VERSION = "document_observations_v3"
_LABELS = {
    "invoice number": "invoice_number", "invoice no": "invoice_number", "invoice no.": "invoice_number",
    "sąskaitos numeris": "invoice_number", "sąskaitos nr.": "invoice_number", "номер инвойса": "invoice_number",
    "invoice date": "invoice_date", "sąskaitos data": "invoice_date", "дата инвойса": "invoice_date",
    "invoice issuer": "invoice_issuer", "sąskaitos išdavėjas": "invoice_issuer",
    "transport reference": "transport_reference", "cmr number": "transport_reference",
    "cmr no": "transport_reference", "cmr no.": "transport_reference",
    "awb number": "transport_reference", "awb no": "transport_reference", "awb no.": "transport_reference",
    "mawb number": "transport_reference", "hawb number": "transport_reference",
    "shipment reference": "shipment_reference", "siuntos nuoroda": "shipment_reference",
    "currency": "currency", "invoice currency": "currency", "valiuta": "currency", "валюта": "currency",
    "invoice goods total": "total_amount", "goods total": "total_amount", "prekių suma": "total_amount",
    "incoterm": "incoterm", "incoterms": "incoterm", "delivery term": "incoterm",
    "incoterm place": "incoterm_place", "delivery place": "incoterm_place",
    "incoterm country": "incoterm_country", "incoterms version": "incoterm_version",
    "net weight": "net_weight", "net weight kg": "net_weight", "net weight (kg)": "net_weight",
    "netto kg": "net_weight", "neto kg": "net_weight", "вес нетто кг": "net_weight",
    "netto weight, kg": "net_weight", "netto weight kg": "net_weight", "total neto": "net_weight",
    "gross weight": "gross_weight", "gross weight kg": "gross_weight", "gross weight (kg)": "gross_weight",
    "gross weight, kg": "gross_weight", "brutto weight, kg": "gross_weight",
    "brutto kg": "gross_weight", "bruto kg": "gross_weight", "вес брутто кг": "gross_weight",
    "chargeable weight": "chargeable_weight", "chargeable weight kg": "chargeable_weight",
    "chargeable weight (kg)": "chargeable_weight",
    "package count": "package_count", "number of packages": "package_count", "pakuočių skaičius": "package_count",
    "package type": "package_type", "pakuotės tipas": "package_type",
    "mass unit": "mass_unit", "svorio vienetas": "mass_unit",
    "seller": "seller", "pardavėjas": "seller", "buyer": "buyer", "pirkėjas": "buyer",
    "shipper": "shipper", "siuntėjas": "shipper", "consignee": "consignee", "gavėjas": "consignee",
    "exporter": "exporter", "eksportuotojas": "exporter", "vehicle": "vehicle",
}
_TABLE = {**_ALIASES,
          "item": "ref_item", "item id": "ref_item", "item code": "ref_item", "sku": "ref_item",
          "article": "ref_item", "article no": "ref_item", "product code": "ref_item", "artikulas": "ref_item",
          "lot": "ref_lot", "lot no": "ref_lot", "batch": "ref_lot", "partija": "ref_lot",
          "package id": "ref_package", "package mark": "ref_package", "pallet id": "ref_package",
          "gross weight kg": "gross_weight", "gross kg": "gross_weight", "brutto kg": "gross_weight",
          "net weight (kg)": "net_weight", "gross weight (kg)": "gross_weight",
          "package count": "package_count", "packages": "package_count", "package type": "package_type",
          "chargeable weight kg": "chargeable_weight", "chargeable kg": "chargeable_weight",
          "mass unit": "mass_unit"}
_LABEL = re.compile(r"^[ \t]*(?P<label>[^:\r\n]{1,80}?)(?:[ \t]*:[ \t]*|[ \t]{2,})(?P<value>[^\r\n]+?)[ \t]*$")
_TOTAL = re.compile(r"^(?:total|subtotal|grand total|iš viso|итого|всего)(?:\s|:|$)", re.IGNORECASE)
_REF_NAMES = {"transport_reference": "transport", "shipment_reference": "shipment"}
_AMBIGUOUS_TOTALS = frozenset({"total", "subtotal", "grand total", "invoice total",
                              "amount payable", "total amount", "mokėtina suma", "итого"})
_FLAT_HEADER = re.compile(r"^Item[ \t]+Item name[ \t]+BarCode[ \t]+Custom code[ \t]+Sales[ \t]+Package[ \t]+Qty\.?[ \t]+Price[ \t]+Amount$", re.IGNORECASE)
# Three explicit decimal endings delimit the three commercial columns. A bare
# run of integers cannot be safely segmented after OCR has removed geometry.
_LOCALE_NUMBER = r"(?:[0-9]{1,3}(?:[ \u00a0][0-9]{3})+|[0-9]+)[.,][0-9]{1,6}"
_FLAT_ROW = re.compile(
    r"^(?P<item>[A-Za-z0-9][A-Za-z0-9./_-]{0,127})[ \t]+(?P<middle>.+?)[ \t]+"
    r"(?P<hs_code>[0-9]{8}(?:[0-9]{2})?)[ \t]+(?:=[ \t]+)?"
    r"(?P<unit>[A-Za-z][A-Za-z0-9.]{0,15})[ \t]+"
    rf"(?P<quantity>{_LOCALE_NUMBER})[ \t]+(?:[^ \t]{{1,100}})[ \t]+(?P<line_amount>{_LOCALE_NUMBER})$")
_KG_LABEL = re.compile(r"^[ \t]*(?P<label>(?:Netto|Net|Gross|Brutto|Chargeable)[ \t]+Weight,?[ \t]+kg)[ \t]+(?P<value>[^\r\n]+?)[ \t]*$", re.IGNORECASE)
_DELIVERY_CODE = re.compile(r"^[ \t]*Delivery conditions[ \t]+(?P<code>[A-Z]{3})(?:[ \t]+[^\r\n]+)?[ \t]*$")


def _locale_decimal(raw):
    if not re.fullmatch(_LOCALE_NUMBER, raw):
        raise ValueError("locale_decimal_uncertain")
    if "," in raw and "." in raw:
        raise ValueError("locale_decimal_uncertain")
    return raw.replace(" ", "").replace("\u00a0", "").replace(",", ".")


def _label(text):
    return re.sub(r"\s+", " ", text.strip().casefold())


def extract_observations(review, document, *, layout=None):
    """Return {document, lines, warnings, analyzer_version}, without mutations.

    review has text/pages as candidates._validate; document has the authenticated
    cross_document core (logical_document_id,document_kind,document_id,
    source_sha256,page_start,page_end). Only ':' or 2+ spaces separate labels.
    Tables require 2+ recognized columns and description or an explicit item,
    lot/package column. At most 200 rows: overflow rejects the whole extraction.
    """
    if type(review) is not dict or "text" not in review or "pages" not in review:
        raise ValueError("document_observations_review_invalid")
    text, pages = review["text"], review["pages"]
    _validate(text, pages)
    # Validate caller metadata without asserting its authenticity.
    reconcile_documents(scope_id="observation-validation", source_fingerprint="0" * 64,
                        documents=[document], lines=[], required_fields=[])
    if document["page_end"] > len(pages):
        raise ValueError("document_observations_segment_invalid")
    if review.get("source_sha256", document["source_sha256"]) != document["source_sha256"]:
        raise ValueError("document_observations_source_mismatch")
    result_doc, rows, warnings, observed = deepcopy(document), [], [], {}
    result_doc.setdefault("references", [])
    result_doc.setdefault("fields", {})
    for name, obs in result_doc["fields"].items():
        observed.setdefault(name, []).append(deepcopy(obs))
    special = {}

    def warn(code, page, **details):
        warnings.append({"code": code, "page": page, **details})

    def evidence(page, start, end):
        raw = text[start:end]
        if not 1 <= len(raw) <= 300:
            raise ValueError("document_observations_span_limit")
        return {"document_id": document["document_id"], "source_sha256": document["source_sha256"],
                "page": page, "start": start, "end": end, "raw_value": raw}

    def observation(name, raw, source, page):
        try:
            if raw in {"-", "?", "N/A"}:
                raise ValueError("explicit_unknown")
            value = _normalized(name, raw)
            if name == "package_count" and "." in value:
                raise ValueError("fractional_packages")
            if name == "incoterm" and not re.fullmatch(r"[A-Z]{3}", value, re.ASCII):
                raise ValueError("incoterm_context")
            if name == "incoterm_version" and not re.fullmatch(r"[0-9]{4}", value, re.ASCII):
                raise ValueError("incoterm_version")
            if name == "mass_unit" and value != "kg":
                raise ValueError("unsupported_mass_unit")
        except ValueError:
            value = None
            warn("field_normalization_uncertain", page, field=name, evidence=deepcopy(source))
        return {"value": value, "evidence": source}

    def add_ref(kind, value, source):
        ref = {"kind": kind, "value": value, "evidence": source}
        if not any(other["kind"] == kind and other["value"] == value for other in result_doc["references"]):
            result_doc["references"].append(ref)

    for page in pages[document["page_start"] - 1:document["page_end"]]:
        number, header, header_units, flat_header, offset = page["page"], None, {}, False, page["start"]
        if page["uncertain"]:
            warn("page_ocr_uncertain", number)
        if not page["text_available"]:
            warn("page_text_unavailable", number)
        for physical in text[page["start"]:page["end"]].splitlines(keepends=True):
            body = physical.rstrip("\r\n")
            start, offset = offset, offset + len(physical)
            if not body.strip():
                header = None
                flat_header = False
                continue
            if document["document_kind"] == "invoice" and _FLAT_HEADER.fullmatch(body.strip()):
                flat_header, header = True, None
                continue
            if flat_header and body.strip() in {"Qty.", "Qty"}:
                continue
            if flat_header:
                matched = _FLAT_ROW.fullmatch(body.strip())
                if matched:
                    # The strip may remove indentation; all emitted coordinates
                    # still point into the original, unchanged full text.
                    row_offset = start + len(body) - len(body.lstrip())
                    fields, refs = {}, []
                    number_tokens = [matched[name] for name in ("quantity", "line_amount")]
                    comma = ["," in token for token in number_tokens]
                    if len(set(comma)) != 1:
                        warn("flattened_table_mixed_number_formats", number, start=start, end=start + len(body))
                        flat_header = False
                        continue
                    for name in ("hs_code", "unit", "quantity", "line_amount"):
                        source = evidence(number, row_offset + matched.start(name), row_offset + matched.end(name))
                        raw = _locale_decimal(matched[name]) if name in {"quantity", "line_amount"} else matched[name]
                        fields[name] = observation(name, raw, source, number)
                    item_source = evidence(number, row_offset + matched.start("item"), row_offset + matched.end("item"))
                    refs.append({"kind": "item", "value": matched["item"], "evidence": item_source})
                    middle = matched["middle"]
                    barcode_boundary = re.fullmatch(r"(?P<description>.+?)[ \t]+[0-9]{8}(?:[0-9]{4,6})?", middle)
                    if barcode_boundary:
                        a = row_offset + matched.start("middle") + barcode_boundary.start("description")
                        b = row_offset + matched.start("middle") + barcode_boundary.end("description")
                        fields["description"] = observation("description", text[a:b], evidence(number, a, b), number)
                    else:
                        a, b = row_offset + matched.start("middle"), row_offset + matched.end("middle")
                        if b - a <= 300:
                            fields["description"] = {"value": None, "evidence": evidence(number, a, b)}
                        warn("flattened_description_barcode_boundary_uncertain", number, start=a, end=b)
                    identity = str(uuid5(NAMESPACE_URL, f"{document['source_sha256']}:{document['logical_document_id']}:{number}:{start}"))
                    rows.append({"line_id": identity, "logical_document_id": document["logical_document_id"],
                                 "references": refs, "fields": fields})
                    if len(rows) > 200:
                        raise ValueError("document_observations_row_limit")
                    continue
                warn("flattened_table_row_structure_uncertain", number, start=start, end=start + len(body))
                flat_header = False
            labelled = _LABEL.fullmatch(body)
            if labelled is None:
                labelled = _KG_LABEL.fullmatch(body)
            delivery = _DELIVERY_CODE.fullmatch(body) if document["document_kind"] == "invoice" else None
            if delivery:
                a, b = start + delivery.start("code"), start + delivery.end("code")
                observed.setdefault("incoterm", []).append(observation("incoterm", text[a:b], evidence(number, a, b), number))
                continue
            name = _LABELS.get(_label(labelled["label"])) if labelled else None
            if labelled and _label(labelled["label"]) in _AMBIGUOUS_TOTALS and header is None:
                warn("non_goods_total_not_used", number,
                     label=labelled["label"], start=start, end=start + len(body))
                continue
            if name and (header is None or ":" in body[:labelled.start("value")]):
                header = None
                a, b = start + labelled.start("value"), start + labelled.end("value")
                raw = text[a:b]
                if len(raw) > 300:
                    warn("label_value_too_long", number, field=name)
                    continue
                source = evidence(number, a, b)
                if name in {"invoice_number", "invoice_date", "invoice_issuer"}:
                    special.setdefault(name, []).append({"value": raw, "evidence": source})
                elif name in _REF_NAMES:
                    add_ref(_REF_NAMES[name], raw, source)
                else:
                    label_text = _label(labelled["label"])
                    if name in {"net_weight", "gross_weight", "chargeable_weight"}:
                        explicit_kg = (label_text.endswith(" kg") or label_text.endswith("(kg)")
                                       or label_text.endswith(" кг"))
                        suffix = re.fullmatch(r"(?P<number>[0-9][0-9., \u00a0]{0,40})[ \t]+kg", raw)
                        if suffix:
                            explicit_kg, raw = True, suffix["number"]
                        # Spaces unambiguously identify thousands groups. A
                        # lone comma such as 1,000 remains unknown outside the
                        # mutually consistent, header-bound numeric table.
                        if re.fullmatch(r"[0-9]{1,3}(?:[ \u00a0][0-9]{3})+[.,][0-9]{1,6}", raw):
                            raw = _locale_decimal(raw)
                        mass_units = observed.get("mass_unit", [])
                        known_kg = bool(mass_units) and all(choice["value"] == "kg" for choice in mass_units)
                        if not explicit_kg and not known_kg:
                            observed.setdefault(name, []).append({"value": None, "evidence": source})
                            warn("mass_unit_unknown", number, field=name, evidence=deepcopy(source))
                            continue
                        if suffix:
                            unit_source = evidence(number, b - 2, b)
                        elif explicit_kg:
                            token = list(re.finditer(r"kg|кг", body[:labelled.start("value")], re.IGNORECASE))[-1]
                            unit_source = evidence(number, start + token.start(), start + token.end())
                        else:
                            unit_source = deepcopy(mass_units[0]["evidence"])
                        observed.setdefault("mass_unit", []).append({"value": "kg", "evidence": unit_source})
                        # Mixed grouping/decimal spellings are accepted only
                        # through the existing strict commercial-number parser,
                        # with explicit kg and exactly one interpretation.
                        # The source citation is never replaced by this value.
                        if ',' in raw and '.' in raw:
                            from app.domain.document_register.invoice_layout import number_candidates
                            choices=number_candidates(raw)
                            if len(choices)!=1:
                                observed.setdefault(name, []).append({'value':None,'evidence':source})
                                warn('field_normalization_uncertain',number,field=name,evidence=deepcopy(source))
                                continue
                            raw=choices[0]
                    observed.setdefault(name, []).append(observation(name, raw, source, number))
                continue
            cells = _cells(body, start)
            mapping = [_TABLE.get(_label(cell["raw_value"]).rstrip(":")) for cell in cells]
            known = [field for field in mapping if field is not None]
            if len(known) >= 2 and any(field in known for field in ("description", "ref_item", "ref_lot", "ref_package")):
                if len(known) != len(set(known)):
                    warn("table_duplicate_headers", number)
                    header = None
                else:
                    header = mapping
                    header_units = {}
                    for field, cell in zip(mapping, cells):
                        if field in {"net_weight", "gross_weight", "chargeable_weight"}:
                            tokens = list(re.finditer(r"kg", cell["raw_value"], re.IGNORECASE))
                            if tokens:
                                token = tokens[-1]
                                header_units[field] = evidence(number, cell["start"] + token.start(), cell["start"] + token.end())
                continue
            if header is None:
                continue
            if cells and _TOTAL.match(cells[0]["raw_value"]):
                warn("table_total_not_goods", number)
                header = None
                continue
            if len(cells) != len(header):
                warn("table_row_structure_uncertain", number, start=start, end=start + len(body))
                header = None
                continue
            fields, references = {}, []
            for field, cell in zip(header, cells):
                if field is None:
                    continue
                if len(cell["raw_value"]) > 300:
                    warn("table_cell_too_long", number, field=field)
                    continue
                source = evidence(number, cell["start"], cell["end"])
                raw = cell["raw_value"]
                if field.startswith("ref_"):
                    if raw not in {"-", "?", "N/A"}:
                        references.append({"kind": field[4:], "value": raw, "evidence": source})
                else:
                    fields[field] = observation(field, raw, source, number)
            if not fields and not references:
                warn("table_row_unusable", number, start=start, end=start + len(body))
                continue
            for mass in ("net_weight", "gross_weight", "chargeable_weight"):
                if mass in fields and "mass_unit" not in fields and mass in header_units:
                    # Every supported mass header names kg explicitly. No
                    # document-level mass/total is inherited by the goods row.
                    fields["mass_unit"] = {"value": "kg", "evidence": deepcopy(header_units[mass])}
            identity = str(uuid5(NAMESPACE_URL, f"{document['source_sha256']}:{document['logical_document_id']}:{number}:{start}"))
            rows.append({"line_id": identity, "logical_document_id": document["logical_document_id"],
                         "references": references, "fields": fields})
            if len(rows) > 200:
                raise ValueError("document_observations_row_limit")

    for name, choices in sorted(observed.items()):
        values = {choice["value"] for choice in choices if choice["value"] is not None}
        if len(values) > 1:
            result_doc["fields"].pop(name, None)
            warn("document_field_conflict", choices[0]["evidence"]["page"], field=name,
                 candidates=deepcopy(choices))
        elif values:
            result_doc["fields"][name] = next(deepcopy(choice) for choice in choices if choice["value"] is not None)
        elif choices:
            result_doc["fields"][name] = deepcopy(choices[0])
    invoice_parts = {}
    for name, choices in special.items():
        values = {choice["value"] for choice in choices}
        if len(values) == 1:
            invoice_parts[name] = choices[0]
        else:
            warn("invoice_identity_conflict", choices[0]["evidence"]["page"], field=name,
                 candidates=deepcopy(choices))
    if set(invoice_parts) == {"invoice_number", "invoice_date", "invoice_issuer"}:
        parts = list(invoice_parts.values())
        date_value = invoice_parts["invoice_date"]["value"]
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date_value, re.ASCII):
                raise ValueError()
            date.fromisoformat(date_value)
            a = min(part["evidence"]["start"] for part in parts)
            b = max(part["evidence"]["end"] for part in parts)
            if len({part["evidence"]["page"] for part in parts}) != 1 or b - a > 300:
                raise ValueError()
            add_ref("invoice", {"number": invoice_parts["invoice_number"]["value"], "date": date_value,
                                "issuer": invoice_parts["invoice_issuer"]["value"]},
                    evidence(parts[0]["evidence"]["page"], a, b))
        except ValueError:
            warn("invoice_identity_unusable", parts[0]["evidence"]["page"], candidates=deepcopy(parts))
    elif special:
        warn("invoice_identity_incomplete", document["page_start"], fields=sorted(special))
    if not rows:
        warn("structured_goods_table_unavailable", document["page_start"])
        selected_text = text[pages[document["page_start"] - 1]["start"]:pages[document["page_end"] - 1]["end"]].casefold()
        if document["document_kind"] == "packing_list" and all(token in selected_text for token in ("вес", "брутто", "нетто")):
            warn("packing_multiline_layout_required", document["page_start"])
    if document["document_kind"] == "invoice" and result_doc["fields"].get("currency", {}).get("value") is not None:
        for row in rows:
            if "currency" not in row["fields"]:
                row["fields"]["currency"] = deepcopy(result_doc["fields"]["currency"])
    if layout is not None and document['document_kind'] in ('cmr','veterinary_certificate'):
        from app.domain.document_register.document_layout_facts import extract_document_layout_facts
        facts=extract_document_layout_facts(review,document,layout)
        warnings.extend(deepcopy(facts['warnings']))
        for field,observation in facts['fields'].items():
            existing=result_doc['fields'].get(field)
            if existing is not None and existing['value']!=observation['value']:
                warn('document_layout_fact_conflict',document['page_start'],field=field)
                continue
            result_doc['fields'].setdefault(field,deepcopy(observation))
        for proposal in facts['proposals']:
            warn('document_layout_fact_requires_review',proposal['evidence']['page'],proposal=deepcopy(proposal))
    # Validate the exact shape which will be handed to cross-document matching.
    reconcile_documents(scope_id="observation-validation", source_fingerprint="0" * 64,
                        documents=[result_doc], lines=rows, required_fields=[])
    return {"document": result_doc, "lines": rows, "warnings": warnings,
            "analyzer_version": ANALYZER_VERSION, "provenance_verified": False,
            "requires_review": True, "can_apply": False, "can_send": False}
