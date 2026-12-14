"""Bounded, read-only lexical proposals for verified invoice-line cells.

These are review choices, not currency, unit, customs precision, or mapping rules.
No value is selected and no arithmetic is performed here.
"""

import hashlib
import json
import re


FIELDS = frozenset({
    "description", "quantity", "unit", "unit_price", "line_amount",
    "currency", "net_weight", "gross_weight", "mass_unit",
})
NUMERIC_FIELDS = frozenset({"quantity", "line_amount", "net_weight", "gross_weight"})
CONTEXT_FIELDS = ("unit", "currency", "mass_unit")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_INTEGER = re.compile(r"[0-9]{1,16}\Z")
_DOT = re.compile(r"[0-9]{1,16}\.[0-9]{1,6}\Z")
_COMMA = re.compile(r"[0-9]{1,16},[0-9]{1,6}\Z")
_COORDINATE = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}\Z")


def _digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _base(source_issues):
    return {"contract_version": 1, "scope": "invoice_line_numeric_review",
            "raw_observations": [], "numeric_observations": [],
            "context": {field: None for field in CONTEXT_FIELDS},
            "source_issues": source_issues, "diagnostics": [],
            "requires_review": True, "eligible_for_mapping": False,
            "ready": False, "ready_for_submission": False}


def _invalid(result, reason):
    result["raw_observations"] = []
    result["numeric_observations"] = []
    result["context"] = {field: None for field in CONTEXT_FIELDS}
    result["diagnostics"] = [reason]
    return result


def _column_letters(number):
    letters = ""
    while number:
        number, digit = divmod(number - 1, 26)
        letters = chr(65 + digit) + letters
    return letters


def _source_valid(candidate):
    source = candidate.get("source")
    location = candidate.get("location")
    if type(source) is not dict or type(location) is not dict:
        return False
    if set(source) != {"document_id", "ingest_id", "original_sha256", "artifact_sha256"}:
        return False
    if (type(candidate.get("document_id")) is not int or not 1 <= candidate["document_id"] <= 2**63 - 1 or
            type(source["ingest_id"]) is not int or not 1 <= source["ingest_id"] <= 2**63 - 1):
        return False
    if not all(type(source.get(key)) is str and _SHA.fullmatch(source[key])
               for key in ("original_sha256", "artifact_sha256")):
        return False
    if type(source.get("document_id")) is not int or source["document_id"] != candidate["document_id"]:
        return False
    if type(location.get("row")) is not int or not 1 <= location["row"] <= 1_048_576:
        return False
    kind = location.get("kind")
    if kind in ("xlsx", "xls"):
        if set(location) != {"kind", "sheet", "row"}:
            return False
        return type(location.get("sheet")) is str and 0 < len(location["sheet"]) <= 255
    if kind == "docx":
        if set(location) != {"kind", "part", "table", "row"}:
            return False
        return (type(location.get("part")) is str and 0 < len(location["part"]) <= 256
                and type(location.get("table")) is int and 1 <= location["table"] <= 20_000)
    return False


def _observation_valid(cell, kind):
    if type(cell) is not dict or type(cell.get("field")) is not str or cell["field"] not in FIELDS:
        return False
    if set(cell) != ({"field", "value", "column", "cell_kind", "coordinate"}
                     if kind == "xlsx" else {"field", "value", "column", "cell_kind"}):
        return False
    if type(cell.get("column")) is not int or not 1 <= cell["column"] <= 40:
        return False
    if cell.get("cell_kind") not in ("literal", "formula_unresolved", "cached_or_literal"):
        return False
    if kind == "xlsx" and cell["cell_kind"] not in ("literal", "formula_unresolved"):
        return False
    if kind == "xls" and cell["cell_kind"] != "cached_or_literal":
        return False
    if kind == "docx" and cell["cell_kind"] != "literal":
        return False
    value = cell.get("value")
    if value is not None and (type(value) is not str or len(value) > 1_000):
        return False
    if cell["cell_kind"] == "formula_unresolved" and value is not None:
        return False
    coordinate = cell.get("coordinate")
    if kind == "xlsx":
        return type(coordinate) is str and bool(_COORDINATE.fullmatch(coordinate))
    return coordinate is None and "coordinate" not in cell


def _numeric(cell, provenance):
    raw = cell["value"]
    item = {"id": _digest({"contract_version": 1, "provenance": provenance,
                           "cell": cell}),
            "field": cell["field"], "raw_value": raw,
            "column": cell["column"], "cell_kind": cell["cell_kind"],
            "source": provenance, "status": "unavailable", "options": [],
            "diagnostics": []}
    if "coordinate" in cell:
        item["coordinate"] = cell["coordinate"]
    if cell["cell_kind"] == "formula_unresolved":
        item["diagnostics"].append("formula_value_unresolved")
    elif cell["cell_kind"] == "cached_or_literal":
        item["diagnostics"].append("legacy_cached_value")
    elif raw is None or raw == "":
        item["diagnostics"].append("numeric_value_missing")
    elif _INTEGER.fullmatch(raw):
        item["status"] = "integer_review_required"
        item["options"] = [{"notation": "integer_exact", "decimal_value": raw}]
    elif _DOT.fullmatch(raw):
        item["status"] = "notation_review_required"
        item["options"] = [{"notation": "decimal_dot", "decimal_value": raw}]
    elif _COMMA.fullmatch(raw):
        item["status"] = "notation_review_required"
        item["options"] = [{"notation": "decimal_comma", "decimal_value": raw.replace(",", ".")}]
    elif re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", raw, flags=re.ASCII):
        item["diagnostics"].append("numeric_literal_out_of_bounds")
    else:
        item["diagnostics"].append("numeric_literal_invalid")
    return item


def propose_line_values(candidate):
    """Describe exact per-cell alternatives without selecting or applying them.

    The 16 integral / 6 fractional digit limits bound this preview only; they
    do not assert legal, currency, quantity, or customs precision.
    """
    if type(candidate) is not dict:
        return _invalid(_base([]), "candidate_invalid")
    issues = candidate.get("issues")
    if (type(issues) is not list or len(issues) > 32 or
            any(type(issue) is not str or len(issue) > 100 for issue in issues)):
        return _invalid(_base([]), "candidate_issues_invalid")
    result = _base(list(issues))
    cells = candidate.get("observations")
    if type(cells) is not list or len(cells) > len(FIELDS):
        return _invalid(result, "observation_limit_or_type")
    # Historical source cells remain in the immutable artifact, but new views
    # neither expose nor interpret a unit-price observation.
    cells = [cell for cell in cells if not (type(cell) is dict and cell.get('field') == 'unit_price')]
    if not _source_valid(candidate):
        return _invalid(result, "source_provenance_invalid")
    kind = candidate["location"]["kind"]
    fields = set()
    columns = set()
    for cell in cells:
        if not _observation_valid(cell, kind):
            return _invalid(result, "observation_invalid")
        if kind == "xlsx" and cell["coordinate"] != f"{_column_letters(cell['column'])}{candidate['location']['row']}":
            return _invalid(result, "observation_invalid")
        if cell["field"] in fields or cell["column"] in columns:
            return _invalid(result, "observation_duplicate")
        fields.add(cell["field"])
        columns.add(cell["column"])
    provenance = {"document_id": candidate["document_id"],
                  "original_sha256": candidate["source"]["original_sha256"],
                  "artifact_sha256": candidate["source"]["artifact_sha256"],
                  "location": dict(candidate["location"])}
    result["raw_observations"] = [dict(cell) for cell in cells]
    result["context"] = {field: next((cell["value"] for cell in cells
                                     if cell["field"] == field), None)
                         for field in CONTEXT_FIELDS}
    result["numeric_observations"] = [_numeric(cell, provenance) for cell in cells
                                      if cell["field"] in NUMERIC_FIELDS]
    result["diagnostics"] = sorted({diagnostic
                                    for item in result["numeric_observations"]
                                    for diagnostic in item["diagnostics"]})
    return result
