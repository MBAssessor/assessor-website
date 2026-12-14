"""Pure shipment arithmetic; no persistence, provenance verification or legal approval.

calculate_shipment(rows, invoice_totals, groups=None) accepts strict dictionaries.
Required row keys: line_id, invoice_id, description, line_amount, currency, source.
Optional keys: quantity, unit, unit_price, net_weight, gross_weight, packages,
origin, hs_code, conditions. Mass values reaching this pure calculator must be
in kg (the persistence adapter enforces the explicit mass unit).
Decimals are unsigned ASCII strings (16 integral / 6 fractional digits). Missing
optional values are null. source is an opaque nonempty JSON dictionary retained
verbatim; it is NOT authenticated by this calculator. conditions is a JSON dict.
Totals have exactly invoice_id, currency, goods_total. Group requests have exactly
group_id, line_ids, reviewed_conditions (true), reason (3..1000 characters).
Invalid input raises ValueError; no partial result is returned. Bounds: 200 rows,
200 totals, 200 groups, 1 MB JSON input. Invoice amounts mean goods totals only;
tax, freight and discounts are never inferred. No implicit grouping occurs.
"""
from copy import deepcopy
from decimal import Decimal, localcontext
import json
import re

_DECIMAL = re.compile(r"[0-9]{1,16}(?:\.[0-9]{1,6})?\Z", re.ASCII)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z", re.ASCII)
_CURRENCY = re.compile(r"[A-Z]{3}\Z", re.ASCII)
_REQUIRED = {"line_id", "invoice_id", "description", "line_amount", "currency", "source"}
_OPTIONAL = {"quantity", "unit", "unit_price", "net_weight", "gross_weight", "packages", "origin", "hs_code", "conditions"}


def _fail(code):
    raise ValueError(code)


def _text(value, limit=128):
    return (type(value) is str and 0 < len(value) <= limit and value == value.strip()
            and all(ord(c) >= 32 and not 127 <= ord(c) <= 159 for c in value))


def _id(value):
    return type(value) is str and bool(_ID.fullmatch(value))


def _number(value):
    if type(value) is not str or not _DECIMAL.fullmatch(value):
        _fail("decimal_invalid")
    return Decimal(value)


def _json(value):
    # Reject non-JSON objects and non-string keys, rather than allowing json.dumps
    # to coerce e.g. integer keys or tuples into a different business contract.
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > 12:
            _fail("json_depth")
        if type(item) is dict:
            if any(type(k) is not str for k in item):
                _fail("json_key_invalid")
            stack.extend((v, depth + 1) for v in item.values())
        elif type(item) is list:
            stack.extend((v, depth + 1) for v in item)
        elif item is not None and type(item) not in (str, int, bool):
            _fail("json_value_invalid")
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _render(value):
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _mass_summary(rows):
    result = {"unit": "kg"}
    for field in ("net_weight", "gross_weight"):
        known = [r for r in rows if r.get(field) is not None]
        missing = [r['line_id'] for r in rows if r.get(field) is None]
        subtotal = (_render(sum((_number(r[field]) for r in known), Decimal(0)))
                    if known else None)
        result[field + '_kg'] = subtotal if rows and not missing else None
        result['known_' + field + '_kg'] = subtotal
        result[field + '_missing_line_ids'] = missing
    return result


def _package_graph(rows):
    definitions, owners = {}, {}
    for row in rows:
        values = row.get('packages')
        if values is None:
            continue
        if type(values) is not list or not 1 <= len(values) <= 200:
            _fail('packages_list_invalid')
        seen = set()
        for item in values:
            if (type(item) is not dict or not {'package_id', 'type_code', 'count'} <= item.keys()
                    or item.keys() - {'package_id', 'type_code', 'count', 'marks', 'parent_package_id'}):
                _fail('package_schema_invalid')
            identity = item['package_id']
            parent = item.get('parent_package_id')
            if (not _id(identity) or identity in seen or parent == identity
                    or (parent is not None and not _id(parent))):
                _fail('package_identity_invalid')
            if (not _text(item['type_code'], 35) or type(item['count']) is not int
                    or not 1 <= item['count'] <= 1_000_000_000
                    or (item.get('marks') is not None and not _text(item['marks'], 512))):
                _fail('package_value_invalid')
            normalized = {key: deepcopy(item.get(key)) for key in
                          ('package_id', 'type_code', 'count', 'marks', 'parent_package_id')}
            if identity in definitions and definitions[identity] != normalized:
                _fail('shared_package_definition_conflict')
            definitions[identity] = normalized
            owners.setdefault(identity, set()).add(row['line_id'])
            seen.add(identity)
    if len(definitions) > 200:
        _fail('package_count_bound')
    for identity in definitions:
        path, current = set(), identity
        while current is not None:
            if current not in definitions:
                _fail('package_parent_missing')
            if current in path:
                _fail('package_hierarchy_cycle')
            path.add(current)
            current = definitions[current]['parent_package_id']
    return definitions, owners


def _package_summary(rows, definitions, owners):
    selected = {r['line_id'] for r in rows}
    selected_ids = {p['package_id'] for r in rows for p in (r.get('packages') or [])}
    missing = [r['line_id'] for r in rows if r.get('packages') is None]
    root_counts, nested_counts = {}, {}
    outside, absent_parents = [], set()
    for identity in sorted(selected_ids):
        item = definitions[identity]
        if owners[identity] - selected:
            outside.append(identity)
        parent = item['parent_package_id']
        if parent is not None and parent not in selected_ids:
            absent_parents.add(parent)
        counts = root_counts if item['parent_package_id'] is None else nested_counts
        counts[item['type_code']] = counts.get(item['type_code'], 0) + item['count']
    complete = bool(rows) and not missing and not outside and not absent_parents
    return {'package_ids': sorted(selected_ids),
            'shared_package_ids': sorted(i for i in selected_ids if len(owners[i]) > 1),
            'shared_outside_selection_ids': outside, 'missing_line_ids': missing,
            'parent_outside_selection_ids': sorted(absent_parents),
            'known_root_counts_by_type': dict(sorted(root_counts.items())),
            'known_nested_counts_by_type': dict(sorted(nested_counts.items())),
            'root_counts_by_type': dict(sorted(root_counts.items())) if complete else None,
            'total_root_count': sum(root_counts.values()) if complete else None,
            'complete': complete, 'allocation_inferred': False}


def calculate_shipment(rows: list, invoice_totals: list, groups: list | None = None) -> dict:
    """Calculate exact goods sums and explicitly reviewed homogeneous groups.

    All original rows survive unchanged. A successful result still has complete,
    ready and ready_for_submission false: arithmetic is not business acceptance.
    """
    groups = [] if groups is None else groups
    if any(type(items) is not list or len(items) > 200 for items in (rows, invoice_totals, groups)):
        _fail("input_list_invalid")
    try:
        if len(_json([rows, invoice_totals, groups]).encode("utf-8")) > 1_000_000:
            _fail("input_size")
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("input_json_invalid") from exc
    by_id, sums, totals, warnings = {}, {}, {}, []
    # 16+6 digits per operand, 200 operands, multiplication up to 44 digits.
    # Precision is independent of the caller's ambient Decimal context.
    with localcontext() as context:
        context.prec = 80
        for row in rows:
            if type(row) is not dict or not _REQUIRED <= row.keys() or row.keys() - (_REQUIRED | _OPTIONAL):
                _fail("row_schema_invalid")
            if not _id(row["line_id"]) or row["line_id"] in by_id or not _id(row["invoice_id"]):
                _fail("row_identity_invalid")
            if not _text(row["description"], 2000) or type(row["source"]) is not dict or not row["source"]:
                _fail("row_description_or_source_invalid")
            if type(row["currency"]) is not str or not _CURRENCY.fullmatch(row["currency"]):
                _fail("currency_invalid")
            amount = _number(row["line_amount"])
            for field in ("quantity", "net_weight", "gross_weight"):
                if row.get(field) is not None:
                    _number(row[field])
            for field in ("unit", "origin", "hs_code"):
                if row.get(field) is not None and not _text(row[field]):
                    _fail("row_context_invalid")
            if row.get("conditions") is not None and type(row["conditions"]) is not dict:
                _fail("conditions_invalid")
            if (row.get('net_weight') is not None and row.get('gross_weight') is not None
                    and _number(row['net_weight']) > _number(row['gross_weight'])):
                _fail('gross_less_than_net')
            by_id[row["line_id"]] = row
            key = (row["invoice_id"], row["currency"])
            sums[key] = sums.get(key, Decimal(0)) + amount
        for total in invoice_totals:
            if type(total) is not dict or set(total) != {"invoice_id", "currency", "goods_total"}:
                _fail("invoice_total_schema_invalid")
            if not _id(total["invoice_id"]) or type(total["currency"]) is not str or not _CURRENCY.fullmatch(total["currency"]):
                _fail("invoice_total_identity_invalid")
            key = (total["invoice_id"], total["currency"])
            if key in totals:
                _fail("invoice_total_duplicate")
            totals[key] = _number(total["goods_total"])
        reconciliations = []
        for key in sorted(sums.keys() | totals.keys()):
            actual, expected = sums.get(key), totals.get(key)
            status = ("missing_lines" if actual is None else "missing_goods_total" if expected is None
                      else "exact" if actual == expected else "mismatch")
            reconciliations.append({"invoice_id": key[0], "currency": key[1], "status": status,
                                    "line_amount_sum": None if actual is None else _render(actual),
                                    "goods_total": None if expected is None else _render(expected),
                                    "difference": None if actual is None or expected is None else _render(actual - expected)})
            if status != "exact":
                warnings.append({"code": "invoice_" + status, "invoice_id": key[0], "currency": key[1]})
        package_definitions, package_owners = _package_graph(rows)
        mass_summary = _mass_summary(rows)
        package_summary = _package_summary(rows, package_definitions, package_owners)
        calculated, used, group_ids = [], set(), set()
        for group in groups:
            if type(group) is not dict or set(group) != {"group_id", "line_ids", "reviewed_conditions", "reason"}:
                _fail("group_schema_invalid")
            if not _id(group["group_id"]) or group["group_id"] in group_ids:
                _fail("group_identity_invalid")
            ids = group["line_ids"]
            if (type(ids) is not list or not 1 <= len(ids) <= 200 or any(not _id(i) for i in ids)
                    or len(set(ids)) != len(ids) or any(i not in by_id or i in used for i in ids)):
                _fail("group_members_invalid")
            if group["reviewed_conditions"] is not True or not _text(group["reason"], 1000) or len(group["reason"]) < 3:
                _fail("group_review_required")
            members = [by_id[i] for i in ids]
            first = members[0]
            for field in ("currency", "unit", "origin", "hs_code", "conditions"):
                if first.get(field) is None or any(_json(row.get(field)) != _json(first[field]) for row in members):
                    _fail("group_context_mismatch:" + field)
            group_ids.add(group["group_id"])
            used.update(ids)
            calculated.append({"group_id": group["group_id"], "line_ids": list(ids), "reason": group["reason"],
                **{field: deepcopy(first[field]) for field in ("currency", "unit", "origin", "hs_code", "conditions")},
                "line_amount_sum": _render(sum((_number(r["line_amount"]) for r in members), Decimal(0))),
                "quantity_sum": (_render(sum((_number(r["quantity"]) for r in members), Decimal(0)))
                                 if all(r.get("quantity") is not None for r in members) else None),
                "mass_summary": _mass_summary(members),
                "package_summary": _package_summary(members, package_definitions, package_owners),
                "legal_validity_confirmed": False})
    return {"contract_version": 1, "scope": "shipment_math_review", "original_lines": deepcopy(rows),
            "invoice_reconciliation": reconciliations, "groups": calculated,
            "mass_summary": mass_summary, "package_summary": package_summary,
            "ungrouped_line_ids": [r["line_id"] for r in rows if r["line_id"] not in used],
            "warnings": warnings, "provenance_verified": False, "requires_review": True,
            "complete": False, "ready": False, "ready_for_submission": False}
