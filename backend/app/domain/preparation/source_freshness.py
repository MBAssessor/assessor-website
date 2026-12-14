"""Read-only reproducibility check for a saved form's initial source snapshot.

It says nothing about the values of a later edited declaration or business
approval. Only the original version's linked, SHA-verified proof is trusted.
"""
from __future__ import annotations

import json

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import saved_forms
from app.domain.preparation.declaration_proposal import MAPPINGS
from app.domain.preparation.evidence import inspect_sources_in_session
from app.domain.preparation.invoice_lines import inspect_invoice_lines_in_session
from app.models.draft_document import DraftDocument

PROFILE = "ex-ie515-3.10"


def _invalid_response(lineage_retained: bool, reason: str) -> dict:
    return {"scope": "initial_save_sources_only", "state": "invalid",
            "scalar_matches": None, "goods_matches": None,
            "lineage_retained": lineage_retained, "reasons": [reason],
            "current_evidence_fingerprint": None,
            "current_line_evidence_fingerprint": None}


def _valid_origin(source, draft_id, client_id, record_id):
    if (not isinstance(source, dict) or source.get("contract_version") != "1"
            or source.get("kind") != "preparation_form_source"
            or source.get("snapshot_scope") != "initial_save_only"
            or type(source.get("draft_id")) is not int or source["draft_id"] != draft_id
            or type(source.get("client_id")) is not int or source["client_id"] != client_id
            or type(source.get("origin_record_id")) is not int or source["origin_record_id"] != record_id
            or type(source.get("origin_version_no")) is not int or source["origin_version_no"] != 1
            or source.get("profile_id") != PROFILE
            or any(not saved_forms._valid_hash(source.get(key)) for key in
                   ("evidence_fingerprint", "proposal_fingerprint", "catalog_sha256",
                    "saved_declaration_sha256"))
            or not saved_forms._positive_int(source.get("scope_reviewed_by"))):
        return False
    fields = source.get("applied_fields")
    if not isinstance(fields, list) or len(fields) > len(MAPPINGS):
        return False
    seen_fields = set()
    for item in fields:
        if not isinstance(item, dict):
            return False
        field, choice = item.get("field"), item.get("choice")
        if (not isinstance(field, str) or field not in MAPPINGS or field in seen_fields
                or item.get("path") != "Declaration/" + "/".join(MAPPINGS[field])
                or not isinstance(item.get("value"), str)
                or not isinstance(item.get("state"), str)
                or item["state"] not in {"preserved", "manual_override", "removed"}
                or (item.get("saved_value") is not None
                    and not isinstance(item.get("saved_value"), str))
                or not isinstance(choice, dict)
                or not saved_forms._valid_hash(choice.get("candidate_id"))
                or not saved_forms._valid_hash(choice.get("evidence_fingerprint"))
                or not saved_forms._valid_hash(choice.get("input_context_fingerprint"))
                or not saved_forms._positive_int(choice.get("reviewed_by"))
                or not saved_forms._valid_time(choice.get("reviewed_at"))
                or not isinstance(choice.get("reason"), str) or not choice["reason"].strip()
                or choice.get("value") != item["value"] or not isinstance(choice.get("source"), dict)):
            return False
        seen_fields.add(field)
    has_goods = any(key in source for key in
                    ("applied_goods", "goods_candidate_ids", "line_evidence_fingerprint"))
    if not has_goods:
        return bool(fields)
    ids, applied = source.get("goods_candidate_ids"), source.get("applied_goods")
    if (not saved_forms._valid_hash(source.get("line_evidence_fingerprint"))
            or not isinstance(ids, list) or not isinstance(applied, list)
            or not 1 <= len(ids) <= 100 or len(ids) != len(applied)
            or any(not saved_forms._valid_hash(value) for value in ids)
            or len(set(ids)) != len(ids)):
        return False
    for order, (candidate_id, item) in enumerate(zip(ids, applied), 1):
        proof = item.get("source") if isinstance(item, dict) else None
        if (not isinstance(item, dict) or item.get("candidate_id") != candidate_id
                or type(item.get("order")) is not int or item["order"] != order
                or item.get("goods_item_number") != str(order)
                or not isinstance(item.get("description"), str)
                or not isinstance(proof, dict)
                or not saved_forms._positive_int(item.get("document_id"))
                or proof.get("document_id") != item["document_id"]
                or not saved_forms._positive_int(proof.get("ingest_id"))
                or not saved_forms._valid_hash(proof.get("original_sha256"))
                or not saved_forms._valid_hash(proof.get("artifact_sha256"))
                or not isinstance(item.get("state"), str)
                or item["state"] not in {"preserved", "manual_override", "removed", "unresolved"}):
            return False
    return True


def _shipment_groups_match(ledger, goods_revision, selected):
    """Compare only grouping decisions touching initially selected source rows."""
    def groups(entry):
        return [group for group in entry["request"]["groups"]
                if selected.intersection(group["line_ids"])]
    return groups(ledger["entries"][goods_revision - 1]) == groups(ledger["entries"][-1])


def _inspect_shipment_origin(db, draft, client_id, record_id, origin_data, origin,
                             lineage_retained):
    """Verify immutable initial attribution, then compare its selected source scope.

    A newer ledger receipt is not permission to rewrite the original proof. The
    report concerns only the original shipment selection, never declaration
    approval, later overrides, optional augmentation or submission readiness.
    """
    from app.domain.document_register import shipment
    from app.domain.preparation.form_source import _saved_leaf, _at_saved_path, _value_state
    from app.services.customs_forms import profile
    from app.services.record_template import clean_tree

    invalid = lambda: _invalid_response(lineage_retained, "initial_source_proof_invalid")
    result = {"scope": "initial_save_sources_only", "state": "unavailable",
              "source_kind": "document_register_shipment",
              "scalar_matches": None, "goods_matches": None,
              "lineage_retained": lineage_retained, "reasons": [],
              "current_evidence_fingerprint": None,
              "current_line_evidence_fingerprint": None,
              "historical_binding_verified": False,
              "unresolved_scopes": ["later_declaration_values", "optional_augmentations",
                                    "business_approval", "submission_readiness"]}
    try:
        if (origin.get("contract_version") != "1"
                or origin.get("kind") != "preparation_form_source"
                or origin.get("snapshot_scope") != "initial_save_only"
                or origin.get("profile_id") != PROFILE
                or any(type(origin.get(k)) is not int or origin[k] != v for k, v in
                       (("draft_id", draft.id), ("client_id", client_id),
                        ("origin_record_id", record_id), ("origin_version_no", 1)))
                or not saved_forms._positive_int(origin.get("scope_reviewed_by"))
                or any(not saved_forms._valid_hash(origin.get(k)) for k in
                       ("evidence_fingerprint", "proposal_fingerprint", "catalog_sha256",
                        "saved_declaration_sha256"))):
            return invalid()
        pointer = next((p for p in saved_forms._ledger(draft)["items"]
                        if p["record_id"] == record_id), None)
        if (pointer is None or saved_forms._verified_row(db, pointer, draft.id, client_id) is None
                or any(pointer[k] != origin[k] for k in
                       ("proposal_fingerprint", "evidence_fingerprint", "saved_declaration_sha256"))):
            return invalid()
        # _verified_row has checked the stored dataset SHA; compare the actual
        # supplied object too, rather than trusting matching header hashes alone.
        stored = db.execute(text("SELECT dataset_json FROM record_datasets "
                                 "WHERE record_id=:id AND version_no=1"),
                            {"id": record_id}).scalar_one()
        if isinstance(stored, str):
            stored = json.loads(stored)
        if stored != origin_data:
            return invalid()
        tree = origin_data["metadata"]["declaration_template"]
        if clean_tree(tree) != tree or packages._digest(tree) != origin["saved_declaration_sha256"]:
            return invalid()
        proof = origin.get("document_register_shipment")
        binding = proof.get("binding") if isinstance(proof, dict) else None
        ledger = shipment._ledger(draft, client_id)
        entries = [e for e in ledger["entries"] if shipment._binding(e) == binding]
        if (len(entries) != 1 or binding["source_fingerprint"] != origin["evidence_fingerprint"]
                or entries[0]["actor_id"] != origin["scope_reviewed_by"]):
            return invalid()
        historical = entries[0]["projection"]
        fields = origin.get("applied_fields")
        if not isinstance(fields, list) or not fields or len(fields) > len(MAPPINGS):
            return invalid()
        seen = set()
        for item in fields:
            if not isinstance(item, dict):
                return invalid()
            name = item.get("field")
            if (not isinstance(name, str) or name not in MAPPINGS or name in seen
                    or item.get("path") != "Declaration/" + "/".join(MAPPINGS[name])
                    or not isinstance(item.get("value"), str)
                    or item.get("choice") != historical["fields"].get(name)
                    or item["value"] != (item.get("choice") or {}).get("value")):
                return invalid()
            actual = _saved_leaf(tree, MAPPINGS[name])
            if item.get("saved_value") != actual or item.get("state") != _value_state(item["value"], actual):
                return invalid()
            seen.add(name)
        if not isinstance(proof.get("register_goods"), list) or not proof["register_goods"]:
            return invalid()
        identities = origin_data["metadata"].get("goods_identity_v1")
        if not isinstance(identities, list) or proof.get("editor_metadata_checked") is not True:
            return invalid()
        identity_paths = {row["goods_id"]: row["path"] for row in identities}
        if len(identity_paths) != len(identities):
            return invalid()
        seen_goods = set()
        for item in proof["register_goods"]:
            if (not isinstance(item, dict) or not isinstance(item.get("goods_id"), str)
                    or item["goods_id"] in seen_goods
                    or item.get("identity_state") != "preserved"
                    or identity_paths.get(item["goods_id"]) != item.get("saved_path")
                    or not isinstance(item.get("saved_fields"), list)):
                return invalid()
            seen_goods.add(item["goods_id"])
            for field in item["saved_fields"]:
                if (not isinstance(field, dict) or not isinstance(field.get("value"), str)
                        or not isinstance(field.get("saved_path"), str)
                        or not field["saved_path"].startswith(item["saved_path"] + "/")):
                    return invalid()
                actual = _at_saved_path(tree, field["saved_path"])
                if (field.get("saved_value") != actual
                        or field.get("state") != _value_state(field["value"], actual)):
                    return invalid()
        result["historical_binding_verified"] = True
        result["historical_shipment_revision"] = binding["shipment_revision"]
        if not lineage_retained:
            return _invalid_response(False, "initial_source_lineage_changed")
        db.expire_all()
        source, registry, goods, goods_ledger = shipment._states(
            db, draft, origin["scope_reviewed_by"], client_id)
        latest = ledger["entries"][-1]
        result["current_evidence_fingerprint"] = source["source_fingerprint"]
        result["current_shipment_revision"] = latest["revision"]
        if not shipment._current(draft, latest, source, registry, goods):
            result["state"] = "stale"
            result["reasons"].append("initial_shipment_projection_stale")
            return result
        docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft.id)
                               .order_by(DraftDocument.id)))
        current = shipment._projection(db, draft, docs, client_id, source, registry,
                                       goods, goods_ledger, latest["request"])
        if current != latest["projection"]:
            result["state"] = "stale"
            result["reasons"].append("initial_shipment_projection_changed")
            return result
        result["scalar_matches"] = all(current["fields"].get(name) == historical["fields"][name]
                                        for name in seen)
        selected = {line["line_id"] for line in historical["lines"]}
        result["goods_grouping_matches"] = _shipment_groups_match(
            goods_ledger, binding["goods_revision"], selected)
        result["goods_matches"] = (current["lines"] == historical["lines"]
                                   and result["goods_grouping_matches"])
        if source["source_fingerprint"] != binding["source_fingerprint"]:
            result["reasons"].append("initial_shipment_evidence_changed")
        if not result["scalar_matches"]:
            result["reasons"].append("initial_scalar_evidence_changed")
        if not result["goods_matches"]:
            result["reasons"].append("initial_goods_evidence_changed")
        if packages._digest(profile(PROFILE)) != origin["catalog_sha256"]:
            result["reasons"].append("initial_source_catalog_changed")
        result["state"] = "stale" if result["reasons"] else "current"
    except (packages.DeclarationAttachmentError, OSError, ValueError, TypeError,
            AttributeError, KeyError, IndexError, RecursionError, SQLAlchemyError):
        result["state"] = "unavailable"
        result["reasons"].append("initial_source_evidence_unavailable")
    return result


def inspect_initial_source_freshness_in_session(db, draft, client_id, record_id,
                                                 origin_data, latest_data) -> dict:
    origin_meta = origin_data.get("metadata") if isinstance(origin_data, dict) else None
    latest_meta = latest_data.get("metadata") if isinstance(latest_data, dict) else None
    origin = origin_meta.get("preparation_source_v1") if isinstance(origin_meta, dict) else None
    latest = latest_meta.get("preparation_source_v1") if isinstance(latest_meta, dict) else None
    lineage_retained = isinstance(origin, dict) and latest == origin
    if isinstance(origin, dict) and origin.get("source_kind") == "document_register_shipment":
        return _inspect_shipment_origin(db, draft, client_id, record_id, origin_data,
                                        origin, lineage_retained)
    if not _valid_origin(origin, draft.id, client_id, record_id):
        return _invalid_response(lineage_retained, "initial_source_proof_invalid")
    if not lineage_retained:
        return _invalid_response(False, "initial_source_lineage_changed")

    result = {"scope": "initial_save_sources_only", "state": "unavailable",
              "scalar_matches": None, "goods_matches": None,
              "lineage_retained": True, "reasons": [],
              "current_evidence_fingerprint": None,
              "current_line_evidence_fingerprint": None}
    try:
        # The caller already owns the draft lock. Refresh ORM snapshots before
        # reading current extraction rows, as the proposal/save path does.
        db.expire_all()
        docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft.id)
                               .order_by(DraftDocument.id)))
        evidence = inspect_sources_in_session(db, draft, docs, client_id)
        result["current_evidence_fingerprint"] = evidence["evidence_fingerprint"]
        result["scalar_matches"] = (evidence["evidence_fingerprint"] == origin["evidence_fingerprint"])
        if not result["scalar_matches"]:
            result["reasons"].append("initial_scalar_evidence_changed")
        if "applied_goods" in origin:
            lines = inspect_invoice_lines_in_session(db, draft, docs, client_id)
            result["current_line_evidence_fingerprint"] = lines["line_evidence_fingerprint"]
            selected_documents = {item["document_id"] for item in origin["applied_goods"]}
            unavailable_documents = {item.get("document_id") for item in lines["documents"]
                                     if not item.get("available") or item.get("issue") in
                                     {"structured_rows_invalid", "structured_rows_unavailable",
                                      "structured_rows_limited"}}
            if selected_documents & unavailable_documents:
                result["state"] = "unavailable"
                result["reasons"].append("initial_goods_artifact_unavailable")
                return result
            candidates = {item["candidate_id"] for item in lines["candidates"]
                          if isinstance(item, dict) and isinstance(item.get("candidate_id"), str)}
            selected_present = all(value in candidates for value in origin["goods_candidate_ids"])
            result["goods_matches"] = (lines["line_evidence_fingerprint"] ==
                                        origin["line_evidence_fingerprint"] and selected_present)
            if not result["goods_matches"]:
                result["reasons"].append("initial_goods_evidence_changed")
        result["state"] = "current" if not result["reasons"] else "stale"
    except (packages.DeclarationAttachmentError, OSError, ValueError, TypeError, KeyError,
            SQLAlchemyError):
        result["state"] = "unavailable"
        result["reasons"].append("initial_source_evidence_unavailable")
    return result
