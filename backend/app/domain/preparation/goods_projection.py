"""Explicit, initial canonical-goods projection into a linked Records draft.

This creates one new dataset version. It never approves a declaration or starts
customs transport. The original version and its source proof remain historical.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight
from app.domain.preparation.contracts import GoodsProjectionIn, GoodsProjectionRefreshIn
from app.services.record_xml_artifacts import persist_for_save


def synchronize_initial_goods(draft_id: int, actor_id: int, record_id: int, **payload) -> dict:
    request = GoodsProjectionIn.model_validate(payload)
    if type(record_id) is not int or record_id <= 0:
        raise packages.DeclarationAttachmentValidationError(["preflight_record_id_invalid"])

    with packages.SessionLocal() as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        report = form_preflight.inspect_saved_form_preflight_in_session(
            db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        if (report["dataset_id"] != request.expected_dataset_id
                or report["dataset_sha256"] != request.expected_dataset_sha256
                or report["fingerprint"] != request.expected_preflight_fingerprint):
            raise packages.DeclarationAttachmentConflictError("preparation_goods_projection_stale")
        if not report["can_synchronize_goods"]:
            raise packages.DeclarationAttachmentConflictError("preparation_goods_projection_unavailable")

        # The same session still holds draft, Records and latest dataset locks.
        row = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256,status "
                              "FROM record_datasets WHERE id=:id AND record_id=:rid"),
                         {"id": report["dataset_id"], "rid": record_id}).mappings().one()
        source = form_preflight._dataset(row["dataset_json"], row["dataset_sha256"])
        if source.get("goods_items") != []:
            raise packages.DeclarationAttachmentConflictError("preparation_goods_projection_unavailable")

        data = deepcopy(source)
        projected = deepcopy(report["projected_goods"])
        now = datetime.now(timezone.utc)
        marker = {
            "contract_version": "1",
            "kind": "initial_goods_projection",
            "source_record_id": record_id,
            "source_dataset_id": row["id"],
            "source_version_no": row["version_no"],
            "source_dataset_sha256": row["dataset_sha256"],
            "source_tree_sha256": packages._digest(source["metadata"]["declaration_template"]),
            "projected_goods_sha256": packages._digest(projected),
            "catalog_sha256": report["catalog_sha256"],
            "reviewed_by_user_id": actor_id,
            "reviewed_at": now.isoformat(),
            "reason": request.reason,
        }
        data["goods_items"] = projected
        data["metadata"]["preparation_goods_projection_v1"] = marker
        data["metadata"]["template_review_required"] = True
        encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
        if len(encoded.encode("utf-8")) > 2_000_000:
            raise packages.DeclarationAttachmentValidationError(["preparation_goods_dataset_too_large"])
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        version = row["version_no"] + 1
        dataset_id = db.execute(text(
            "INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,"
            "status,created_at,created_by_user_id) "
            "VALUES(:rid,:version,:data,:sha,'draft',:now,:actor) RETURNING id"),
            {"rid": record_id, "version": version, "data": encoded,
             "sha": digest, "now": now, "actor": actor_id}).scalar_one()
        db.execute(text("UPDATE records SET updated_at=:now WHERE id=:rid"),
                   {"now": now, "rid": record_id})
        result = {"record_id": record_id, "dataset_id": dataset_id,
                  "version_no": version, "changed": True,
                  "template_review_required": True, "ready_for_submission": False,
                  "handoff": False, "handoff_available": False}
        # Store the XML outcome for this exact new version before the same audit/commit.
        # An incomplete draft remains saved with the normal explicit XML failure state.
        result['xml_artifact'] = persist_for_save(db, record_id, actor_id,
            dataset_id=dataset_id, expected_dataset_sha256=digest, require_current=True)
        # Audit is the only commit. A failure rolls back the dataset and timestamp.
        packages.log_event_system(db, "preparation_goods_projection_created",
                                  client_id=client_id, user_id=actor_id,
                                  meta_dict={"draft_id": draft_id, "record_id": record_id,
                                             "source_dataset_id": row["id"],
                                             "dataset_id": dataset_id, "dataset_sha256": digest,
                                             "source_tree_sha256": marker["source_tree_sha256"],
                                             "projected_goods_sha256": marker["projected_goods_sha256"],
                                             "goods_count": len(projected),
                                             "xml_artifact": result['xml_artifact']})
        return result


def refresh_goods_projection(draft_id: int, actor_id: int, record_id: int, **payload) -> dict:
    """Refresh the same reviewed rows after a canonical edit, preserving history."""
    request = GoodsProjectionRefreshIn.model_validate(payload)
    if type(record_id) is not int or record_id <= 0:
        raise packages.DeclarationAttachmentValidationError(["preflight_record_id_invalid"])

    with packages.SessionLocal() as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        report = form_preflight.inspect_saved_form_preflight_in_session(
            db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        if (report["dataset_id"] != request.expected_dataset_id
                or report["dataset_sha256"] != request.expected_dataset_sha256
                or report["fingerprint"] != request.expected_preflight_fingerprint):
            raise packages.DeclarationAttachmentConflictError("preparation_goods_projection_stale")
        if not report["can_refresh_goods"]:
            raise packages.DeclarationAttachmentConflictError("preparation_goods_projection_refresh_unavailable")

        # Preflight has verified the historical source/result and holds current
        # draft, Records and latest-dataset locks in this transaction.
        row = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256,status "
                              "FROM record_datasets WHERE id=:id AND record_id=:rid"),
                         {"id": report["dataset_id"], "rid": record_id}).mappings().one()
        source = form_preflight._dataset(row["dataset_json"], row["dataset_sha256"])
        previous = source["metadata"]["preparation_goods_projection_v1"]
        if packages._digest(source["goods_items"]) != previous["projected_goods_sha256"]:
            raise packages.DeclarationAttachmentConflictError("preparation_goods_projection_refresh_unavailable")

        data = deepcopy(source)
        projected = deepcopy(report["projected_goods"])
        now = datetime.now(timezone.utc)
        marker = {
            "contract_version": "1",
            "kind": "initial_goods_projection",
            "action": "refresh",
            "reviewed_correspondence": True,
            "previous_marker_sha256": packages._digest(previous),
            "source_record_id": record_id,
            "source_dataset_id": row["id"],
            "source_version_no": row["version_no"],
            "source_dataset_sha256": row["dataset_sha256"],
            "source_tree_sha256": packages._digest(source["metadata"]["declaration_template"]),
            "projected_goods_sha256": packages._digest(projected),
            "catalog_sha256": report["catalog_sha256"],
            "reviewed_by_user_id": actor_id,
            "reviewed_at": now.isoformat(),
            "reason": request.reason,
        }
        data["goods_items"] = projected
        data["metadata"]["preparation_goods_projection_v1"] = marker
        data["metadata"]["template_review_required"] = True
        encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
        if len(encoded.encode("utf-8")) > 2_000_000:
            raise packages.DeclarationAttachmentValidationError(["preparation_goods_dataset_too_large"])
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        version = row["version_no"] + 1
        dataset_id = db.execute(text(
            "INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,"
            "status,created_at,created_by_user_id) "
            "VALUES(:rid,:version,:data,:sha,'draft',:now,:actor) RETURNING id"),
            {"rid": record_id, "version": version, "data": encoded,
             "sha": digest, "now": now, "actor": actor_id}).scalar_one()
        db.execute(text("UPDATE records SET updated_at=:now WHERE id=:rid"),
                   {"now": now, "rid": record_id})
        result = {"record_id": record_id, "dataset_id": dataset_id,
                  "version_no": version, "changed": True,
                  "template_review_required": True, "ready_for_submission": False,
                  "handoff": False, "handoff_available": False}
        result['xml_artifact'] = persist_for_save(db, record_id, actor_id,
            dataset_id=dataset_id, expected_dataset_sha256=digest, require_current=True)
        packages.log_event_system(db, "preparation_goods_projection_refreshed",
                                  client_id=client_id, user_id=actor_id,
                                  meta_dict={"draft_id": draft_id, "record_id": record_id,
                                             "source_dataset_id": row["id"],
                                             "dataset_id": dataset_id,
                                             "source_dataset_sha256": row["dataset_sha256"],
                                             "dataset_sha256": digest,
                                             "source_tree_sha256": marker["source_tree_sha256"],
                                             "projected_goods_sha256": marker["projected_goods_sha256"],
                                             "goods_count": len(projected),
                                             "xml_artifact": result['xml_artifact']})
        return result
