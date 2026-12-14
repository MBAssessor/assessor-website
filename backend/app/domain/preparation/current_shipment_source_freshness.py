"""Read-only technical comparison of current reviewed shipment values, not approval.

The initial source snapshot is immutable and may remain legitimately historical.
This separate report cannot attest unknown/unmapped values or create human review.
"""
from __future__ import annotations
from copy import deepcopy

import hashlib
import json

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import shipment, reviews
from app.domain.preparation import saved_forms
from app.domain.preparation.form_source import validate_form_source
from app.services.customs_forms import profile

PROFILE = "ex-ie515-3.10"


def _latest(db, record_id, client_id):
    lock = " FOR UPDATE" if db.get_bind().dialect.name == "postgresql" else ""
    record = db.execute(text("SELECT id,client_id,record_type FROM records WHERE id=:id" + lock),
                        {"id": record_id}).mappings().first()
    if not record or record["client_id"] != client_id or record["record_type"] != "EX":
        raise packages.DeclarationAttachmentAccessError("current_shipment_record_unavailable")
    row = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256 FROM record_datasets "
                          "WHERE record_id=:id ORDER BY version_no DESC LIMIT 1" + lock),
                     {"id": record_id}).mappings().first()
    if not row or not isinstance(row["dataset_json"], (str,dict)):
        raise ValueError("current_shipment_dataset_unavailable")
    from app.domain.document_register.shipment_context import _decode_dataset
    data = _decode_dataset(row['dataset_json'],row['dataset_sha256'])
    meta = data.get("metadata") if isinstance(data, dict) else None
    if (data.get("record_type") != "EX" or not isinstance(meta, dict)
            or meta.get("customs_form_id") != PROFILE
            or not isinstance(meta.get("declaration_template"), dict)):
        raise ValueError("current_shipment_profile_invalid")
    return row, meta


def _comparisons(proof, identities):
    """Only fields produced and validated by the existing form-source adapter."""
    checks, unavailable = [], []
    details = proof["document_register_shipment"]
    def leaves(items, scope):
        if not isinstance(items, list):
            unavailable.append(scope)
            return
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("value"), str):
                unavailable.append(scope)
                continue
            checks.append({"scope": scope, "path": item.get("saved_path") or item.get("path"),
                           "expected": item["value"], "actual": item.get("saved_value"),
                           "matches": item.get("state") == "preserved"
                                      and item.get("saved_value") == item["value"]})
    leaves(proof.get("applied_fields"), "shipment_fields")
    goods = details.get("register_goods")
    if not isinstance(goods, list) or not goods or details.get("editor_metadata_checked") is not True:
        unavailable.append("goods_attribution")
        goods = []
    actual_ids = {r["goods_id"]: r["path"] for r in identities}
    expected_ids = {g["goods_id"]: g["path"] for g in goods}
    checks.append({"scope": "goods_identity", "matches": actual_ids == expected_ids
                   and len(actual_ids) == len(identities) and len(expected_ids) == len(goods)})
    for item in goods:
        checks.append({"scope": "goods_identity", "path": item["path"],
                       "matches": item.get("identity_state") == "preserved"
                                  and item.get("saved_path") == item["path"]})
        if not item.get("saved_fields"):
            unavailable.append("goods_fields")
        leaves(item.get("saved_fields"), "goods_fields")
    invoices = details.get("mif_item_invoice")
    if not isinstance(invoices, list) or len(invoices) != len(goods) or not invoices:
        unavailable.append("mif_invoice_attribution")
    leaves(invoices, "mif_invoice")
    for scope in ("customs_locations", "transport_modes", "transport_vehicle", "shipment_countries",
                  "document_references", "security_policy", "invoice_parties", "production_region", "staff_defaults"):
        if scope in details:
            leaves(details[scope].get("fields"), scope)
            if scope=='document_references':
                for item in details[scope].get('local_dates',[]):
                    checks.append({'scope':'document_reference_local_date','path':item['path'],
                                   'matches':item.get('state')=='preserved' and item.get('saved_value')==item.get('value')})
            if scope=='invoice_parties' and 'exporter_snapshot_state' in details[scope]:
                checks.append({'scope':'invoice_parties_registry_snapshot',
                               'matches':details[scope]['exporter_snapshot_state']=='preserved'})
    if 'reviewed_conditions' in details:
        leaves(details['reviewed_conditions'].get('scope_fields'),'reviewed_conditions')
    if details.get('collection_rules',{}).get('current_target_transfer'):
        transfer=details['collection_rules']['current_target_transfer']
        leaves(transfer.get('fields'),'current_target_transfer')
        # Unprojected groups remain visible in collection_transfer. They are
        # unresolved proposals, not evidence that a saved selected value differs.
    return checks, sorted(set(unavailable))


def inspect_current_shipment_sources_in_session(db, draft_id, actor_user_id, record_id):
    """Authenticate current actor; read under caller's transaction; never commit.

    reviewed_scope below reconstructs the *existing* authoritative ledger scope;
    it never creates or substitutes a new operator confirmation.
    """
    draft, _, client_id = packages._context(db, draft_id, actor_user_id)
    result = {"scope": "technical_selected_values_only", "state": "unavailable",
              "binding": None, "checks": [], "issues": [], "changed": False,
              "complete": False, "approved": False, "new_human_review": False,
              "ready_for_submission": False, "can_send": False,
              "unresolved_scopes": ["unknown_and_unmapped_values", "business_rule_coverage",
                                    "document_code_and_date_legality", "final_human_approval",
                                    "submission_readiness"]}
    try:
        row, meta = _latest(db, record_id, client_id)
        pointer = next((p for p in saved_forms._ledger(draft)["items"]
                        if p["record_id"] == record_id), None)
        if pointer is None or saved_forms._verified_row(db, pointer, draft_id, client_id) is None:
            raise packages.DeclarationAttachmentAccessError("current_shipment_record_unlinked")
        ids, invoices = meta.get("goods_identity_v1"), meta.get("mif_item_invoice_v1")
        if not isinstance(ids, list) or not ids or not isinstance(invoices, list):
            raise ValueError("current_shipment_editor_metadata_unavailable")
        ledger = shipment._ledger(draft, client_id)
        entry = ledger["entries"][-1]
        if entry["request"].get("reviewed") is not True:
            raise ValueError("current_shipment_review_scope_unavailable")
        proposal = shipment.build_proposal_in_session(db, draft_id, actor_user_id,
                                                      expected_revision=entry["revision"])
        binding = proposal["binding"]
        if binding != shipment._binding(entry) or proposal["scope_reviewed_by"] != entry["actor_id"]:
            raise ValueError("current_shipment_binding_changed")
        source, registry, goods, goods_ledger = shipment._states(db, draft, actor_user_id, client_id)
        registry_ledger = reviews._ledger(draft, client_id)
        if (not shipment._current(draft, entry, source, registry, goods)
                or proposal["catalog_sha256"] != packages._digest(profile(PROFILE))):
            raise ValueError("current_shipment_sources_changed")
        reference = {"source_kind": "document_register_shipment", "draft_id": draft_id,
                     "expected_shipment_revision": entry["revision"],
                     "expected_shipment_receipt_sha256": binding["shipment_receipt_sha256"],
                     "expected_source_fingerprint": binding["source_fingerprint"],
                     "expected_proposal_fingerprint": proposal["proposal_fingerprint"],
                     "reviewed_scope": True}
        proof = validate_form_source(db, actor_user_id, client_id, PROFILE,
            meta["declaration_template"], reference,
            editor_metadata={"goods_identity_v1": ids, "mif_item_invoice_v1": invoices})
        checks, unavailable = _comparisons(proof, ids)
        after, _ = _latest(db, record_id, client_id)
        if (after["id"], after["dataset_sha256"]) != (row["id"], row["dataset_sha256"]):
            raise ValueError("current_shipment_dataset_changed")
        result["binding"] = {"draft_id": draft_id, "client_id": client_id,
            "record_id": record_id, "dataset_id": row["id"], "version_no": row["version_no"],
            "dataset_sha256": row["dataset_sha256"], "tree_sha256": packages._digest(meta["declaration_template"]),
            "editor_metadata_sha256": packages._digest({"goods_identity_v1": ids, "mif_item_invoice_v1": invoices}),
            "initial_source_sha256": packages._digest(meta.get("preparation_source_v1")),
            "catalog_sha256": proposal["catalog_sha256"], "proposal_fingerprint": proposal["proposal_fingerprint"],
            **binding, "registry_receipt_sha256": registry_ledger["entries"][-1]["receipt_sha256"],
            "goods_receipt_sha256": goods_ledger["entries"][-1]["receipt_sha256"],
            "existing_scope_reviewed_by": entry["actor_id"], "inspected_by": actor_user_id}
        result["checks"] = checks
        if proof['document_register_shipment'].get('collection_rules',{}).get('current_target_transfer'):
            result['collection_transfer']=deepcopy(proof['document_register_shipment']['collection_rules']['current_target_transfer'])
        result["issues"] = unavailable
        result["unmapped_fields"] = proposal.get("worksheet", {}).get("unmapped_fields", [])
        result["unmapped_goods_fields"] = sorted({field for g in proposal["register_goods"]
                                                  for field in g.get("unmapped_fields", [])})
        result["state"] = ("unavailable" if unavailable or not checks else
                            "current" if all(c["matches"] for c in checks) else "mismatch")
    except packages.DeclarationAttachmentAccessError:
        raise
    except packages.DeclarationAttachmentConflictError as exc:
        result["issues"].append("current_shipment_description_review_required" if
            str(exc) == "document_descriptions_approval_required" else
            "current_shipment_evidence_unavailable")
    except (packages.DeclarationAttachmentError, SQLAlchemyError, ValueError, TypeError,
            KeyError, IndexError, AttributeError, RecursionError):
        result["issues"].append("current_shipment_evidence_unavailable")
    result["fingerprint"] = packages._digest(result)
    return result
