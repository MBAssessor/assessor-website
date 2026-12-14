"""Bounded, pure cross-document relationship and field-coverage proposals.

The caller authenticates ownership, CLEAN/current source state and every text
span before passing observations. Structural validation here is not source
authentication. No persistence, OCR, merge, human decision or Apply occurs.
Document-level transport/package facts are never inherited by every goods row.
"""
from copy import deepcopy
from datetime import date
from decimal import Decimal, localcontext
import hashlib
import json
import re
import unicodedata


_SHA = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z", re.ASCII)
_NUMBER = re.compile(r"[0-9]{1,16}(?:\.[0-9]{1,6})?\Z", re.ASCII)
_KINDS = frozenset({"invoice", "packing_list", "cmr", "awb", "quality_certificate",
                    "origin_certificate", "veterinary_certificate", "other"})
_DOC_REFS = frozenset({"invoice", "shipment", "transport"})
_ITEM_REFS = frozenset({"item", "lot", "package"})
_NUMERIC = frozenset({"quantity", "unit_price", "line_amount", "total_amount",
                      "net_weight", "gross_weight", "chargeable_weight", "package_count"})
FIELDS = frozenset({"description", "quantity", "unit", "unit_price", "line_amount",
                    "currency", "origin", "hs_code", "net_weight", "gross_weight",
                    "mass_unit", "package_count", "package_type", "incoterm",
                    "incoterm_place", "incoterm_country", "incoterm_version",
                    "seller", "buyer", "exporter", "consignee", "shipper",
                    "vehicle", "total_amount", "chargeable_weight"})
DEFAULT_REQUIRED_FIELDS = ("description", "hs_code", "origin", "quantity", "unit",
                           "line_amount", "currency", "net_weight", "gross_weight",
                           "package_count", "package_type")


def _fail(code):
    raise ValueError(code)


def _text(value, maximum=300):
    if (type(value) is not str or not 1 <= len(value) <= maximum
            or value != value.strip()
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)):
        _fail("cross_document_text_invalid")
    return unicodedata.normalize("NFC", value)


def _identity(value):
    if type(value) is not str or not _ID.fullmatch(value):
        _fail("cross_document_id_invalid")
    return value


def _json(value):
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > 12:
            _fail("cross_document_input_depth")
        if type(item) is dict:
            if any(type(k) is not str for k in item):
                _fail("cross_document_json_key")
            stack.extend((v, depth + 1) for v in item.values())
        elif type(item) is list:
            stack.extend((v, depth + 1) for v in item)
        elif item is not None and type(item) not in (str, int, bool):
            _fail("cross_document_json_value")
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":"))
    except (UnicodeError, RecursionError):
        _fail("cross_document_json_invalid")


def _digest(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _evidence(value, doc):
    expected = {"document_id", "source_sha256", "page", "start", "end", "raw_value"}
    if type(value) is not dict or set(value) != expected:
        _fail("cross_document_evidence_shape")
    if (type(value["document_id"]) is not int or value["document_id"] != doc["document_id"]
            or value["source_sha256"] != doc["source_sha256"]
            or type(value["page"]) is not int
            or not doc["page_start"] <= value["page"] <= doc["page_end"]
            or type(value["start"]) is not int or type(value["end"]) is not int
            or not 0 <= value["start"] < value["end"] <= 100_000
            or type(value["raw_value"]) is not str
            or len(value["raw_value"]) != value["end"] - value["start"]
            or not 1 <= len(value["raw_value"]) <= 300):
        _fail("cross_document_evidence_invalid")
    if any(unicodedata.category(c) in {"Cf", "Cs"}
           or (unicodedata.category(c) == "Cc" and c not in "\r\n\t")
           for c in value["raw_value"]):
        _fail("cross_document_evidence_text")


def _references(values, doc, kinds):
    if type(values) is not list or len(values) > 30:
        _fail("cross_document_references_invalid")
    result, seen = [], set()
    for ref in values:
        if (type(ref) is not dict or set(ref) != {"kind", "value", "evidence"}
                or type(ref["kind"]) is not str or ref["kind"] not in kinds):
            _fail("cross_document_reference_invalid")
        _evidence(ref["evidence"], doc)
        if ref["kind"] == "invoice":
            value = ref["value"]
            if type(value) is not dict or set(value) != {"number", "date", "issuer"}:
                _fail("cross_document_invoice_identity_invalid")
            clean = {k: _text(v) for k, v in value.items()}
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", clean["date"], re.ASCII):
                    raise ValueError()
                date.fromisoformat(clean["date"])
            except ValueError:
                _fail("cross_document_invoice_date_invalid")
        else:
            clean = _text(ref["value"])
        key = (ref["kind"], _json(clean))
        if key in seen:
            _fail("cross_document_duplicate_reference")
        seen.add(key)
        result.append({"kind": ref["kind"], "value": clean,
                       "evidence": deepcopy(ref["evidence"])})
    return sorted(result, key=lambda r: (r["kind"], _json(r["value"])))


def _normalized(name, value):
    if value is None:
        return None
    text = _text(value, 2000 if name == "description" else 300)
    if name in _NUMERIC:
        if not _NUMBER.fullmatch(text):
            _fail("cross_document_decimal_invalid")
        with localcontext() as context:
            context.prec = 80
            rendered = format(Decimal(text), "f")
        return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered
    if name == "currency" and not re.fullmatch(r"[A-Z]{3}", text, re.ASCII):
        _fail("cross_document_currency_invalid")
    if name in {"origin", "incoterm_country"} and not re.fullmatch(r"[A-Z]{2}", text, re.ASCII):
        _fail("cross_document_country_invalid")
    if name == "hs_code" and not re.fullmatch(r"(?:[0-9]{6}|[0-9]{8}|[0-9]{10})", text, re.ASCII):
        _fail("cross_document_code_invalid")
    return text


def _fields(values, doc):
    if type(values) is not dict or set(values) - FIELDS:
        _fail("cross_document_fields_invalid")
    result = {}
    for name, observation in values.items():
        # Accept legacy input shapes without reviving retired price proposals.
        if name == 'unit_price':
            continue
        if type(observation) is not dict or set(observation) != {"value", "evidence"}:
            _fail("cross_document_field_invalid")
        _evidence(observation["evidence"], doc)
        result[name] = {"value": _normalized(name, observation["value"]),
                        "raw_value": observation["value"],
                        "evidence": deepcopy(observation["evidence"])}
    return result


def _keys(references, kinds):
    return {(ref["kind"], _json(ref["value"])) for ref in references if ref["kind"] in kinds}


def reconcile_documents(*, scope_id, source_fingerprint, documents, lines,
                        required_fields=None, operator_links=None):
    """Return deterministic proposals, coverage and deduplicated operator tasks.

    Document keys: logical_document_id, document_kind, document_id, source_sha256,
    page_start, page_end; optional references and fields. Line keys: line_id,
    logical_document_id; optional references and fields. Observations are
    {value,evidence}; references {kind,value,evidence}. Invoice reference value
    is {number,date,issuer}; other references are exact, case-sensitive text.
    No line is linked by description, a unique remaining row or document totals.
    """
    _identity(scope_id)
    if type(source_fingerprint) is not str or not _SHA.fullmatch(source_fingerprint):
        _fail("cross_document_source_fingerprint_invalid")
    if (type(documents) is not list or type(lines) is not list
            or len(documents) > 200 or len(lines) > 600):
        _fail("cross_document_input_list_invalid")
    if len(_json([documents, lines]).encode("utf-8")) > 1_000_000:
        _fail("cross_document_input_size")
    required = list(DEFAULT_REQUIRED_FIELDS) if required_fields is None else required_fields
    if (type(required) is not list or len(required) > len(FIELDS)
            or any(type(field) is not str or field not in FIELDS for field in required)
            or len(set(required)) != len(required)):
        _fail("cross_document_required_fields_invalid")
    required = [field for field in required if field != 'unit_price']
    doc_by_id, clean_lines = {}, {}
    for doc in documents:
        core = {"logical_document_id", "document_kind", "document_id", "source_sha256", "page_start", "page_end"}
        if type(doc) is not dict or not core <= doc.keys() or doc.keys() - core - {"references", "fields"}:
            _fail("cross_document_document_shape")
        identity = _identity(doc["logical_document_id"])
        if (identity in doc_by_id or type(doc["document_kind"]) is not str
                or doc["document_kind"] not in _KINDS
                or type(doc["document_id"]) is not int or doc["document_id"] <= 0
                or type(doc["source_sha256"]) is not str or not _SHA.fullmatch(doc["source_sha256"])
                or type(doc["page_start"]) is not int or type(doc["page_end"]) is not int
                or not 1 <= doc["page_start"] <= doc["page_end"] <= 20):
            _fail("cross_document_document_invalid")
        clean = {key: deepcopy(doc[key]) for key in core}
        clean["references"] = _references(doc.get("references", []), doc, _DOC_REFS)
        clean["fields"] = _fields(doc.get("fields", {}), doc)
        doc_by_id[identity] = clean
    for row in lines:
        core = {"line_id", "logical_document_id"}
        if type(row) is not dict or not core <= row.keys() or row.keys() - core - {"references", "fields"}:
            _fail("cross_document_line_shape")
        identity = _identity(row["line_id"])
        doc = doc_by_id.get(_identity(row["logical_document_id"]))
        if identity in clean_lines or doc is None:
            _fail("cross_document_line_invalid")
        clean_lines[identity] = {"line_id": identity, "logical_document_id": doc["logical_document_id"],
                                "references": _references(row.get("references", []), doc, _ITEM_REFS),
                                "fields": _fields(row.get("fields", {}), doc)}

    invoice_docs = {identity: doc for identity, doc in doc_by_id.items() if doc["document_kind"] == "invoice"}
    invoice_lines = {identity: row for identity, row in clean_lines.items()
                     if row["logical_document_id"] in invoice_docs}
    # The adapter supplies only current, integrity-checked ledger receipts.
    # Structural validation cannot authenticate a receipt on its own.
    manual = {}
    if operator_links is not None:
        if type(operator_links) is not list or len(operator_links) > 100:
            _fail('cross_document_operator_links_invalid')
        for link in operator_links:
            if (type(link) is not dict or set(link) != {'packing_logical_id', 'invoice_logical_id', 'receipt_sha256'}
                    or type(link['receipt_sha256']) is not str or not _SHA.fullmatch(link['receipt_sha256'])):
                _fail('cross_document_operator_links_invalid')
            packing, invoice = _identity(link['packing_logical_id']), _identity(link['invoice_logical_id'])
            if (packing in manual or packing not in doc_by_id
                    or doc_by_id[packing]['document_kind'] not in {'packing_list', 'cmr', 'quality_certificate',
                        'origin_certificate', 'veterinary_certificate'} or invoice not in invoice_docs):
                _fail('cross_document_operator_links_invalid')
            manual[packing] = deepcopy(link)
    tasks = {}

    def task(subject, code, fields=(), candidates=()):
        payload = {"scope_id": scope_id, "source_fingerprint": source_fingerprint,
                   "subject_id": subject, "code": code, "fields": sorted(fields),
                   "candidate_ids": sorted(candidates)}
        key = _digest(payload)
        tasks[key] = {"task_id": key, **payload, "status": "needs_review", "can_send": False}

    links, linked_invoice_ids = [], {}
    for identity, doc in sorted(doc_by_id.items()):
        own = identity in invoice_docs
        explicit = _keys(doc["references"], {"invoice"})
        relation = "invoice_identity" if explicit else "shared_shipment_reference"
        keys = explicit or _keys(doc["references"], {"shipment", "transport"})
        candidates = [other_id for other_id, other in invoice_docs.items()
                      if keys & _keys(other["references"], {"invoice"} if explicit else {"shipment", "transport"})]
        candidates = [identity] if own else sorted(candidates)
        # Duplicate invoice identities are a conflict even though neither source
        # is removed: a supporting document must not silently pick one invoice.
        duplicated = (not own and bool(explicit) and any(
            len([other for other in invoice_docs.values() if key in _keys(other["references"], {"invoice"})]) > 1
            for key in explicit))
        unresolved = (not own and bool(explicit) and any(
            not any(key in _keys(other["references"], {"invoice"}) for other in invoice_docs.values())
            for key in explicit))
        state = "self" if own else "conflict" if duplicated or unresolved else "proposed" if candidates else "unassigned"
        receipt = None
        if identity in manual:
            selected = manual[identity]['invoice_logical_id']
            # Human document association cannot erase contradictory OCR facts.
            compatible = (not duplicated and not unresolved
                and (not explicit or explicit <= _keys(invoice_docs[selected]['references'], {'invoice'}))
                and (not candidates or candidates == [selected]))
            if compatible:
                candidates, state, relation = [selected], 'proposed', 'operator_confirmed'
                receipt = manual[identity]['receipt_sha256']
            else:
                state = 'conflict'
        linked_invoice_ids[identity] = set(candidates) if state != "conflict" else set()
        links.append({"logical_document_id": identity, "invoice_document_ids": candidates,
                      "state": state, "basis": "invoice_document" if own else relation,
                      "references": deepcopy(doc["references"]),
                      **({'operator_receipt_sha256': receipt} if receipt else {})})
        if state in {"unassigned", "conflict"}:
            task(identity, "document_relationship_" + state, candidates=candidates)

    line_links, accepted = [], {identity: [row] for identity, row in invoice_lines.items()}
    for identity, row in sorted(clean_lines.items()):
        if identity in invoice_lines:
            continue
        keys = _keys(row["references"], _ITEM_REFS)
        allowed = linked_invoice_ids[row["logical_document_id"]]
        possible, conflicting, fully_matching = [], [], []
        for target_id, target in invoice_lines.items():
            if target["logical_document_id"] not in allowed:
                continue
            other_keys = _keys(target["references"], _ITEM_REFS)
            if not keys & other_keys:
                continue
            contradiction = any(
                own_values and other_values and not own_values & other_values
                for kind in _ITEM_REFS
                for own_values in [{v for k, v in keys if k == kind}]
                for other_values in [{v for k, v in other_keys if k == kind}])
            (conflicting if contradiction else possible).append(target_id)
            if not contradiction and keys <= other_keys:
                fully_matching.append(target_id)
        # A different lot must not poison one exact item/lot/package match.
        # Missing identifiers do not establish this stronger match: a partial
        # candidate beside a contradictory one stays unresolved.
        if len(possible) == 1 and fully_matching == possible:
            conflicting = []
        state = "conflict" if conflicting else "proposed" if len(possible) == 1 else "ambiguous" if possible else "unassigned"
        candidates = sorted(set(possible + conflicting))
        line_links.append({"line_id": identity, "invoice_line_ids": candidates, "state": state,
                           "references": deepcopy(row["references"])})
        if state == "proposed":
            accepted[possible[0]].append(row)
        else:
            task(identity, "line_relationship_" + state, candidates=candidates)

    reconciled, conflicts = [], []
    for identity, members in sorted(accepted.items()):
        resolved, missing, conflict_fields = {}, [], []
        names = set(required) | {name for member in members for name in member["fields"]}
        for field in sorted(names):
            observations = [{"line_id": member["line_id"], "logical_document_id": member["logical_document_id"],
                             **deepcopy(member["fields"][field])}
                            for member in sorted(members, key=lambda item: item["line_id"])
                            if field in member["fields"] and member["fields"][field]["value"] is not None]
            values = {_json(obs["value"]) for obs in observations}
            state = "conflict" if len(values) > 1 else "proposed" if values else "not_found"
            value = observations[0]["value"] if len(values) == 1 else None
            resolved[field] = {"state": state, "value": value, "observations": observations}
            if state == "conflict":
                conflict_fields.append(field)
                conflicts.append({"invoice_line_id": identity, "field": field, "observations": observations})
            elif state == "not_found" and field in required:
                missing.append(field)
        if missing or conflict_fields:
            task(identity, "goods_fields_need_review", fields=missing + conflict_fields,
                 candidates=[member["line_id"] for member in members])
        reconciled.append({"invoice_line_id": identity, "logical_document_id": invoice_lines[identity]["logical_document_id"],
                           "source_line_ids": sorted(member["line_id"] for member in members),
                           "fields": resolved, "missing_fields": missing, "conflict_fields": conflict_fields})
    result = {"contract_version": 1, "scope_id": scope_id, "source_fingerprint": source_fingerprint,
              "scope": "cross_document_proposal", "document_links": links, "line_links": line_links,
              "goods": reconciled, "conflicts": conflicts,
              "tasks": [tasks[key] for key in sorted(tasks)],
              "document_fields": [{"logical_document_id": key, "fields": deepcopy(doc["fields"])}
                                  for key, doc in sorted(doc_by_id.items())],
              "original_documents": deepcopy(sorted(documents, key=lambda item: item["logical_document_id"])),
              "original_lines": deepcopy(sorted(lines, key=lambda item: item["line_id"])),
              "provenance_verified": False, "requires_review": True,
              "complete": False, "can_apply": False, "ready_for_submission": False, "can_send": False}
    result["proposal_fingerprint"] = _digest(result)
    return result
