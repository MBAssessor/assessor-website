from __future__ import annotations

import re
from typing import Any

_COMMODITY_RE = re.compile(r"^[0-9]{4,10}$")


def validate_dataset_v1(dataset_json: dict[str, Any]) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    if not isinstance(dataset_json, dict):
        return {"ok": False, "errors": [{"path": "$", "message": "dataset_must_be_object"}]}

    if (dataset_json.get("metadata") or {}).get("template_review_required"):
        errors.append({"path":"metadata.template_review_required", "message":"Nukopijuotus duomenis būtina peržiūrėti ir parengti deklaravimui."})

    schema_version = dataset_json.get("schema_version")
    if schema_version != "v1":
        errors.append({"path": "schema_version", "message": "schema_version_required_v1"})

    goods_items = dataset_json.get("goods_items")
    if not isinstance(goods_items, list) or len(goods_items) == 0:
        errors.append({"path": "goods_items", "message": "at_least_one_goods_item_required"})
        goods_items = []

    seen_line_no: set[int] = set()
    for idx, item in enumerate(goods_items):
        path_base = f"goods_items[{idx}]"
        if not isinstance(item, dict):
            errors.append({"path": path_base, "message": "goods_item_must_be_object"})
            continue

        line_no = item.get("line_no")
        if not isinstance(line_no, int) or line_no <= 0:
            errors.append({"path": f"{path_base}.line_no", "message": "line_no_must_be_positive_int"})
        elif line_no in seen_line_no:
            errors.append({"path": f"{path_base}.line_no", "message": "line_no_must_be_unique"})
        else:
            seen_line_no.add(line_no)

        commodity_code = item.get("commodity_code")
        if not isinstance(commodity_code, str) or not _COMMODITY_RE.fullmatch(commodity_code.strip()):
            errors.append({"path": f"{path_base}.commodity_code", "message": "invalid_commodity_code_format"})

    return {"ok": len(errors) == 0, "errors": errors}

