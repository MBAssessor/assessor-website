"""Read-only inspection of a linked, saved EX declaration draft.

This report is a comparison aid. It cannot approve a dataset or authorize a
customs handoff, even when its narrow goods projection happens to match.
"""
from __future__ import annotations

import hashlib
import json
import re

from fastapi import HTTPException
from sqlalchemy import text, select
from sqlalchemy.exc import SQLAlchemyError

from app.customs.dataset.validator import validate_dataset_v1
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import saved_forms
from app.domain.preparation.record_adapter import _bounded_json, _finite_float
from app.domain.preparation.source_freshness import inspect_initial_source_freshness_in_session
from app.domain.preparation.attachment_preflight import inspect_attachment_preflight_in_session
from app.services.customs_forms import inspect, profile
from app.services.record_template import can_edit_template_draft, clean_tree
from app.services.ex_editor_metadata import _identities
from app.models import DraftDocument

PROFILE = "ex-ie515-3.10"
MAX_DATASET_BYTES = 4_000_000
_NUMBER = re.compile(r"[1-9][0-9]*\Z")
_HS6 = re.compile(r"[0-9]{6}\Z")
_KN2 = re.compile(r"[0-9]{2}\Z")


def _invalid(code):
    raise packages.DeclarationAttachmentValidationError([code])


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid("preflight_duplicate_json_key")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("non_finite_json_number")


def _dataset(raw, expected_sha):
    raw_bytes = None
    if isinstance(raw, str):
        try:
            raw_bytes = raw.encode("utf-8", errors="strict")
        except UnicodeError as exc:
            raise packages.DeclarationAttachmentValidationError(["preflight_dataset_invalid_json"]) from exc
        if len(raw_bytes) > MAX_DATASET_BYTES:
            _invalid("preflight_dataset_too_large")
        try:
            data = json.loads(raw, object_pairs_hook=_object_without_duplicates,
                              parse_constant=_reject_constant, parse_float=_finite_float)
        except packages.DeclarationAttachmentValidationError:
            raise
        except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
            raise packages.DeclarationAttachmentValidationError(["preflight_dataset_invalid_json"]) from exc
    elif isinstance(raw, dict):
        data = raw
    else:
        _invalid("preflight_dataset_invalid_json")
    if not isinstance(data, dict):
        _invalid("preflight_dataset_invalid_json")
    try:
        _bounded_json(data)
        canonical = json.dumps(data, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise packages.DeclarationAttachmentValidationError(["preflight_dataset_invalid_json"]) from exc
    if len(canonical) > MAX_DATASET_BYTES:
        _invalid("preflight_dataset_too_large")
    if (not saved_forms._valid_hash(expected_sha)
            or (hashlib.sha256(canonical).hexdigest() != expected_sha
                and (raw_bytes is None or hashlib.sha256(raw_bytes).hexdigest() != expected_sha))):
        _invalid("preflight_dataset_sha_mismatch")
    return data


def _children(node, tag, path):
    if not isinstance(node, dict) or not isinstance(node.get("children"), list):
        _invalid("preflight_canonical_tree_invalid")
    children = node["children"]
    if any(not isinstance(child, dict) or not isinstance(child.get("tag"), str) for child in children):
        _invalid("preflight_canonical_tree_invalid")
    matches = [child for child in children if child["tag"] == tag]
    if len(matches) > 1 and tag not in {"GoodsItem"}:
        _invalid("preflight_duplicate_path:" + path + "/" + tag)
    return matches


def _leaf(node, tags, path):
    for tag in tags:
        matches = _children(node, tag, path)
        path += "/" + tag
        if not matches:
            return ""
        node = matches[0]
    if node.get("children") or not isinstance(node.get("text", ""), str):
        _invalid("preflight_canonical_tree_invalid")
    return node.get("text", "")


def _project_goods(tree):
    shipment = _children(tree, "GoodsShipment", "Declaration")
    if len(shipment) != 1:
        _invalid("preflight_goods_shipment_invalid")
    goods = _children(shipment[0], "GoodsItem", "Declaration/GoodsShipment[1]")
    items, projection = [], []
    for index, node in enumerate(goods, 1):
        path = f"Declaration/GoodsShipment[1]/GoodsItem[{index}]"
        number = _leaf(node, ("goodsItemNumber",), path)
        description = _leaf(node, ("descriptionOfGoods",), path)
        commodity = _children(node, "CommodityCode", path)
        hs = _leaf(commodity[0], ("harmonisedSystemSubheadingCode",), path + "/CommodityCode[1]") if commodity else ""
        kn = _leaf(commodity[0], ("combinedNomenclatureCode",), path + "/CommodityCode[1]") if commodity else ""
        notes = []
        line_no = int(number) if len(number) <= 18 and _NUMBER.fullmatch(number) else None
        if line_no is None:
            notes.append("goods_item_number_missing" if not number else "goods_item_number_invalid")
        if not description.strip():
            notes.append("description_missing")
        if not _HS6.fullmatch(hs):
            notes.append("hs6_missing" if not hs else "hs6_invalid")
        if not _KN2.fullmatch(kn):
            notes.append("kn2_missing" if not kn else "kn2_invalid")
        code = hs + kn if _HS6.fullmatch(hs) and _KN2.fullmatch(kn) else ""
        items.append({"path": path, "goods_item_number": number, "line_no": line_no,
                      "description": description, "commodity_code": code, "issues": notes})
        projection.append({"line_no": line_no, "commodity_code": code, "description": description})
    return items, projection


def _actual_goods(data):
    goods = data.get("goods_items")
    if not isinstance(goods, list):
        _invalid("preflight_dataset_goods_invalid")
    if len(goods) > 1000 or any(not isinstance(item, dict) for item in goods):
        _invalid("preflight_dataset_goods_invalid")
    return [{"line_no": item.get("line_no") if type(item.get("line_no")) is int else None,
             "commodity_code": item.get("commodity_code") if isinstance(item.get("commodity_code"), str) else "",
             "description": item.get("description") if isinstance(item.get("description"), str) else ""}
            for item in goods]


def _marker_history_source(db, record_id, marker):
    """Return the verified historical source, or None if the chain is broken."""
    source_version = marker.get("source_version_no")
    if (not saved_forms._positive_int(source_version) or source_version >= 2**63 - 1
            or not saved_forms._positive_int(marker.get("source_dataset_id"))
            or not saved_forms._valid_hash(marker.get("source_dataset_sha256"))):
        return None
    try:
        rows = db.execute(text("SELECT id,record_id,version_no,dataset_json,dataset_sha256 "
                               "FROM record_datasets WHERE record_id=:rid "
                               "AND version_no IN (:source_version,:result_version)"),
                          {"rid": record_id, "source_version": source_version,
                           "result_version": source_version + 1}).mappings().all()
        if len(rows) != 2:
            return None
        by_version = {row["version_no"]: row for row in rows}
        source_row, result_row = by_version[source_version], by_version[source_version + 1]
        if (source_row["id"] != marker["source_dataset_id"]
                or source_row["dataset_sha256"] != marker["source_dataset_sha256"]):
            return None
        source = _dataset(source_row["dataset_json"], source_row["dataset_sha256"])
        result = _dataset(result_row["dataset_json"], result_row["dataset_sha256"])
        source_meta, result_meta = source.get("metadata"), result.get("metadata")
        if (source.get("record_type") != "EX" or result.get("record_type") != "EX"
                or not isinstance(source_meta, dict) or not isinstance(result_meta, dict)
                or source_meta.get("customs_form_id") != PROFILE
                or result_meta.get("customs_form_id") != PROFILE):
            return None
        if marker.get("action") == "refresh":
            previous = source_meta.get("preparation_goods_projection_v1")
            if (not isinstance(previous, dict)
                    or packages._digest(previous) != marker.get("previous_marker_sha256")):
                return None
        source_tree = source_meta.get("declaration_template")
        if (not isinstance(source_tree, dict) or clean_tree(source_tree) != source_tree
                or packages._digest(source_tree) != marker.get("source_tree_sha256")):
            return None
        _, projected = _project_goods(source_tree)
        expected_result = json.loads(json.dumps(source, ensure_ascii=False, allow_nan=False))
        expected_result["goods_items"] = projected
        expected_result["metadata"]["preparation_goods_projection_v1"] = marker
        expected_result["metadata"]["template_review_required"] = True
        if (packages._digest(projected) != marker.get("projected_goods_sha256")
                or result != expected_result):
            return None
        return {"source_data": source,
                "descriptor": {"source_dataset_id": source_row["id"],
                               "source_version_no": source_row["version_no"],
                               "source_dataset_sha256": source_row["dataset_sha256"],
                               "result_dataset_id": result_row["id"],
                               "result_version_no": result_row["version_no"],
                               "result_dataset_sha256": result_row["dataset_sha256"]}}
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError, SQLAlchemyError,
            packages.DeclarationAttachmentValidationError):
        return None


_MARKER_KEYS = frozenset({"contract_version", "kind", "source_record_id", "source_dataset_id",
                          "source_version_no", "source_dataset_sha256", "source_tree_sha256",
                          "projected_goods_sha256", "catalog_sha256", "reviewed_by_user_id",
                          "reviewed_at", "reason"})


def _marker_shape_valid(marker, record_id):
    if not isinstance(marker, dict):
        return False
    refresh = marker.get("action") == "refresh"
    expected = (_MARKER_KEYS | {"action", "previous_marker_sha256",
                                "reviewed_correspondence"}) if refresh else _MARKER_KEYS
    reason = marker.get("reason")
    return (set(marker) == expected
            and marker.get("contract_version") == "1"
            and marker.get("kind") == "initial_goods_projection"
            and marker.get("source_record_id") == record_id
            and saved_forms._positive_int(marker.get("source_dataset_id"))
            and saved_forms._positive_int(marker.get("source_version_no"))
            and all(saved_forms._valid_hash(marker.get(key)) for key in
                    ("source_dataset_sha256", "source_tree_sha256", "projected_goods_sha256", "catalog_sha256"))
            and (not refresh or saved_forms._valid_hash(marker.get("previous_marker_sha256")))
            and (not refresh or marker.get("reviewed_correspondence") is True)
            and saved_forms._positive_int(marker.get("reviewed_by_user_id"))
            and saved_forms._valid_time(marker.get("reviewed_at"))
            and isinstance(reason, str) and 3 <= len(reason) <= 500 and reason == reason.strip())


def _identity_correspondence(source, current):
    old_meta, new_meta = source.get("metadata", {}), current.get("metadata", {})
    if ("goods_identity_v1" in old_meta) != ("goods_identity_v1" in new_meta):
        return False
    if "goods_identity_v1" not in old_meta:
        return True
    old_rows, new_rows = old_meta.get("goods_identity_v1"), new_meta.get("goods_identity_v1")
    if old_rows is None or new_rows is None:
        return False
    try:
        old_ids = _identities(old_meta["declaration_template"], old_rows)
        new_ids = _identities(new_meta["declaration_template"], new_rows)
    except (HTTPException, KeyError, TypeError, ValueError):
        return False
    return ({row["goods_id"]: row["path"] for row in old_ids}
            == {row["goods_id"]: row["path"] for row in new_ids})


def inspect_saved_form_preflight(draft_id: int, actor_id: int, record_id: int) -> dict:
    if type(record_id) is not int or record_id <= 0:
        _invalid("preflight_record_id_invalid")
    with packages.SessionLocal() as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        return inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)


def inspect_saved_form_preflight_in_session(db, draft, client_id: int,
                                              draft_id: int, record_id: int, *, mass_apply_witness=None, actor_user_id=None) -> dict:
        """Inspect under caller-owned locks/session; the caller controls commit."""
        if type(record_id) is not int or record_id <= 0:
            _invalid("preflight_record_id_invalid")
        ledger = saved_forms._ledger(draft)
        pointer = next((item for item in ledger["items"] if item["record_id"] == record_id), None)
        if pointer is None:
            _invalid("preparation_saved_form_unavailable")
        try:
            lock = " FOR UPDATE" if db.get_bind().dialect.name == "postgresql" else ""
            record = db.execute(text("SELECT id,client_id,record_type,status,lrn,mrn,is_archived FROM records WHERE id=:id" + lock),
                                {"id": record_id}).mappings().first()
            if (not record or record["client_id"] != client_id
                    or record["record_type"] != "EX"):
                _invalid("preparation_saved_form_unavailable")
            if saved_forms._verified_row(db, pointer, draft_id, client_id) is None:
                _invalid("preparation_saved_form_unavailable")
            row = db.execute(text("SELECT id,record_id,version_no,dataset_json,dataset_sha256,status "
                                  "FROM record_datasets WHERE record_id=:id "
                                  "ORDER BY version_no DESC LIMIT 1" + lock), {"id": record_id}).mappings().first()
        except SQLAlchemyError as exc:
            raise packages.DeclarationAttachmentValidationError(["preflight_dataset_unavailable"]) from exc
        if (not row or row["record_id"] != record_id or not saved_forms._positive_int(row["id"])
                or not saved_forms._positive_int(row["version_no"])
                or not isinstance(row["status"], str) or not row["status"]):
            _invalid("preflight_dataset_unavailable")
        data = _dataset(row["dataset_json"], row["dataset_sha256"])
        origin_row = db.execute(text("SELECT id,dataset_json,dataset_sha256 FROM record_datasets "
                                     "WHERE record_id=:rid AND version_no=1"),
                                {"rid": record_id}).mappings().one()
        origin_data = _dataset(origin_row["dataset_json"], origin_row["dataset_sha256"])
        if data.get("record_type") != "EX":
            _invalid("preflight_dataset_profile_mismatch")
        metadata = data.get("metadata")
        if not isinstance(metadata, dict):
            _invalid("preflight_metadata_invalid")
        if metadata.get("customs_form_id") != PROFILE:
            _invalid("preflight_dataset_profile_mismatch")
        tree = metadata.get("declaration_template")
        try:
            if clean_tree(tree) != tree:
                _invalid("preflight_canonical_tree_invalid")
            catalog = profile(PROFILE)
            catalog_sha = packages._digest(catalog)
            form = inspect(PROFILE, tree)
        except (HTTPException, TypeError, ValueError, KeyError, RecursionError) as exc:
            raise packages.DeclarationAttachmentValidationError(["preflight_canonical_tree_invalid"]) from exc
        items, projected = _project_goods(tree)
        actual = _actual_goods(data)
        validation = validate_dataset_v1(data)
        matches = projected == actual
        tree_sha = packages._digest(tree)
        projection_sha = packages._digest(projected)
        marker = metadata.get("preparation_goods_projection_v1")
        marker_shape = _marker_shape_valid(marker, record_id)
        marker_history = _marker_history_source(db, record_id, marker) if marker_shape else None
        marker_proven = marker_history is not None
        projection_state = ("missing" if marker is None else "current" if
                            marker_proven
                            and marker["source_dataset_id"] < row["id"]
                            and marker["source_version_no"] < row["version_no"]
                            and marker.get("source_tree_sha256") == tree_sha
                            and marker.get("projected_goods_sha256") == projection_sha
                            and marker.get("projected_goods_sha256") == packages._digest(data["goods_items"])
                            and marker.get("catalog_sha256") == catalog_sha
                            and projected == data["goods_items"] else "stale")
        numbers = [entry["line_no"] for entry in projected]
        projection_complete = bool(projected) and all(
            not item["issues"] and type(entry["line_no"]) is int
            and 1 <= entry["line_no"] <= 99999
            and 0 < len(entry["description"]) <= 512
            for item, entry in zip(items, projected)) and len(set(numbers)) == len(numbers)
        can_edit = can_edit_template_draft(record, row, tree, True)
        can_synchronize_goods = bool(can_edit and projection_state == "missing"
                                     and not data["goods_items"] and projection_complete)
        old_goods = data["goods_items"]
        ordered_numbers_match = (len(old_goods) == len(projected)
                                 and all(old.get("line_no") == new["line_no"]
                                         for old, new in zip(old_goods, projected)))
        current_goods_intact = bool(marker_proven and
                                    packages._digest(old_goods) == marker["projected_goods_sha256"])
        can_refresh_goods = bool(can_edit and projection_state == "stale" and marker_proven
                                 and current_goods_intact and projection_complete
                                 and ordered_numbers_match
                                 and _identity_correspondence(marker_history["source_data"], data))
        projection_refresh_changes = ([
            {"line_no": old["line_no"],
             "before": {"description": old["description"], "commodity_code": old["commodity_code"]},
             "after": {"description": new["description"], "commodity_code": new["commodity_code"]}}
            for old, new in zip(old_goods, projected)] if can_refresh_goods else [])
        blockers = ["business_rule_coverage_incomplete", "full_declaration_review_required"]
        conditional = form.get("conditional_checks") or {}
        classifiers = form.get("classifier_checks") or {}
        if conditional.get("complete") is not True:
            blockers.append("conditional_rule_coverage_incomplete")
        if conditional.get("pending_fields", 0) or any(
                item.get("status") == "pending" for item in form.get("field_conditions", [])):
            blockers.append("conditional_rules_pending")
        if classifiers.get("unavailable_lists"):
            blockers.append("classifier_lists_unavailable")
        if form["issue_count"]:
            blockers.append("canonical_form_issues")
        if not validation["ok"]:
            blockers.append("dataset_validation_failed")
        if not matches:
            blockers.append("goods_projection_mismatch")
        initial_source_freshness = inspect_initial_source_freshness_in_session(
            db, draft, client_id, record_id, origin_data, data)
        current_shipment_source_freshness = {
            "scope": "technical_selected_values_only", "state": "not_applicable",
            "issues": [], "changed": False, "complete": False,
            "approved": False, "new_human_review": False,
            "ready_for_submission": False, "can_send": False}
        current_source = metadata.get("preparation_source_v1")
        if isinstance(current_source, dict) and current_source.get("source_kind") == "document_register_shipment":
            if type(actor_user_id) is int and actor_user_id > 0:
                from app.domain.preparation.current_shipment_source_freshness import inspect_current_shipment_sources_in_session
                current_shipment_source_freshness = inspect_current_shipment_sources_in_session(
                    db, draft_id, actor_user_id, record_id)
            else:
                current_shipment_source_freshness.update(
                    state="unavailable", issues=["current_actor_required"])
        from app.domain.preparation.mass_freshness import inspect_mass_freshness
        mass_source_freshness = inspect_mass_freshness(db,draft,
            list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id==draft_id).order_by(DraftDocument.id))),
            client_id,record_id,row,data,catalog_sha,witness=mass_apply_witness)
        if mass_source_freshness["state"] not in {"current","not_applicable"}:
            blockers.append("mass_sources_require_review")
        attachment_preflight = inspect_attachment_preflight_in_session(
            db, draft, client_id, record, tree, actor_user_id=actor_user_id)
        if attachment_preflight["state"] != "matched":
            blockers.append("attachment_presence_requires_review")
        if (attachment_preflight["package"] or {}).get("state") != "approved":
            blockers.append("attachment_package_approval_required")
        if initial_source_freshness["state"] != "current":
            blockers.append("initial_sources_require_review")
        if projection_state == "stale":
            blockers.append("goods_projection_source_changed")
        source = metadata.get("preparation_source_v1")
        if row["version_no"] == 1 and isinstance(source, dict) and source.get("catalog_sha256") != catalog_sha:
            blockers.append("form_catalog_changed_since_initial_save")
        comparison = {"canonical_count": len(projected), "dataset_count": len(actual),
                      "matches": matches, "items": items}
        fingerprint = packages._digest({"draft_id": draft_id, "record_id": record_id,
                                        "dataset_id": row["id"], "version_no": row["version_no"],
                                        "dataset_sha256": row["dataset_sha256"], "dataset_status": row["status"],
                                        "catalog_sha256": catalog_sha,
                                        "form_inspection": form, "dataset_validation": validation,
                                        "goods_comparison": comparison, "blockers": blockers,
                                        "projection_state": projection_state,
                                        "can_synchronize_goods": can_synchronize_goods,
                                        "can_refresh_goods": can_refresh_goods,
                                        "projection_history": marker_history["descriptor"] if marker_history else None,
                                        "projection_refresh_changes": projection_refresh_changes,
                                        "initial_source_freshness": initial_source_freshness,
                                        "current_shipment_source_freshness": current_shipment_source_freshness,
                                        "mass_source_freshness": mass_source_freshness,
                                        "attachment_preflight": attachment_preflight})
        return {"source_draft_id": draft_id, "record_id": record_id, "dataset_id": row["id"],
                "version_no": row["version_no"], "dataset_sha256": row["dataset_sha256"],
                "dataset_status": row["status"], "catalog_sha256": catalog_sha,
                "form_inspection": form, "dataset_validation": validation,
                "goods_comparison": comparison, "projected_goods": projected,
                "projection_state": projection_state,
                "can_synchronize_goods": can_synchronize_goods,
                "can_refresh_goods": can_refresh_goods,
                "projection_history": marker_history["descriptor"] if marker_history else None,
                "projection_refresh_changes": projection_refresh_changes,
                "initial_source_freshness": initial_source_freshness,
                "current_shipment_source_freshness": current_shipment_source_freshness,
                "mass_source_freshness": mass_source_freshness,
                "attachment_preflight": attachment_preflight,
                "blockers": blockers, "fingerprint": fingerprint, "changed": False,
                "complete": False, "business_rule_coverage": False,
                "business_rules_checked": False, "ready_for_submission": False,
                "handoff": False, "handoff_available": False}
