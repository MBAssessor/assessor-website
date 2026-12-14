"""Reviewed reference placement into a new saved EX draft version.

The immutable receipt is case-local control data. It is deliberately excluded
from attachment source fingerprints and never grants validation or transport.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight, reference_proposal, saved_forms
from app.domain.preparation.contracts import ReferenceApplyIn
from app.domain.preparation.record_adapter import reference_occurrences


LEDGER_KEY = "_preparation_reference_applies"
SCOPE = "saved_draft_reference_apply"
MAX_ITEMS = 100
MAX_LEDGER_BYTES = 1_000_000
MAX_DATASET_BYTES = 2_000_000
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_RECEIPT_KEYS = frozenset({
    "contract_version", "scope", "request_id", "draft_id", "client_id", "record_id",
    "actor_id", "created_at", "request", "source_version_no", "result", "intent_sha256",
})
_REQUEST_KEYS = frozenset({
    "expected_dataset_id", "expected_dataset_sha256", "expected_preflight_fingerprint",
    "expected_plan_fingerprint", "expected_proposal_fingerprint", "placements",
    "reviewed_placements", "reason",
})
_RESULT_KEYS = frozenset({
    "dataset_id", "version_no", "dataset_sha256", "preflight_fingerprint",
    "proposed_tree_sha256", "projected_references_sha256", "catalog_sha256",
    "selected_source_proof_sha256",
})


def _sha(value):
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _intent(draft_id, client_id, record_id, actor_id, request_id, request):
    return packages._digest({"draft_id": draft_id, "client_id": client_id,
                             "record_id": record_id, "actor_id": actor_id,
                             "request_id": request_id, "request": request})


def _valid_receipt(item, draft_id, client_id, linked_records):
    if not isinstance(item, dict) or set(item) != _RECEIPT_KEYS:
        return False
    try:
        uid = UUID(item["request_id"])
    except (ValueError, TypeError, AttributeError):
        return False
    if (str(uid) != item["request_id"] or item["contract_version"] != "1"
            or item["scope"] != SCOPE
            or any(not saved_forms._positive_int(item[key]) for key in
                   ("draft_id", "client_id", "record_id", "actor_id", "source_version_no"))
            or item["draft_id"] != draft_id or item["client_id"] != client_id
            or item["record_id"] not in linked_records
            or not saved_forms._valid_time(item["created_at"])
            or not isinstance(item["request"], dict) or set(item["request"]) != _REQUEST_KEYS
            or not isinstance(item["result"], dict) or set(item["result"]) != _RESULT_KEYS):
        return False
    try:
        request = ReferenceApplyIn.model_validate({"request_id": item["request_id"],
                                                    **item["request"]})
    except (ValidationError, HTTPException, ValueError, TypeError, UnicodeError, RecursionError):
        return False
    if request.model_dump(mode="json", exclude={"request_id"}) != item["request"]:
        return False
    result = item["result"]
    if (any(not saved_forms._positive_int(result[key]) for key in ("dataset_id", "version_no"))
            or result["version_no"] != item["source_version_no"] + 1
            or any(not _sha(result[key]) for key in _RESULT_KEYS - {"dataset_id", "version_no"})
            or not _sha(item["intent_sha256"])):
        return False
    return item["intent_sha256"] == _intent(
        draft_id, client_id, item["record_id"], item["actor_id"], item["request_id"], item["request"])


def _ledger(draft, client_id):
    data = draft.extracted_data
    if not isinstance(data, dict):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_ledger_invalid")
    if LEDGER_KEY not in data:
        return {"version": 1, "items": []}
    ledger = data[LEDGER_KEY]
    if (not isinstance(ledger, dict) or set(ledger) != {"version", "items"}
            or type(ledger["version"]) is not int or ledger["version"] != 1
            or not isinstance(ledger["items"], list) or len(ledger["items"]) > MAX_ITEMS):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_ledger_invalid")
    try:
        size = len(packages._json(ledger).encode("utf-8"))
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_ledger_invalid") from exc
    if size > MAX_LEDGER_BYTES:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_ledger_invalid")
    linked = {item["record_id"] for item in saved_forms._ledger(draft)["items"]}
    seen = set()
    for item in ledger["items"]:
        if (not _valid_receipt(item, draft.id, client_id, linked)
                or item["request_id"] in seen):
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_ledger_invalid")
        seen.add(item["request_id"])
    return ledger


def _response(record_id, source_id, row_id, version, sha, result_fp, *, changed, replayed,
              review_required=True):
    return {"record_id": record_id, "source_dataset_id": source_id,
            "dataset_id": row_id, "version_no": version, "dataset_sha256": sha,
            "preflight_fingerprint": result_fp, "changed": changed, "replayed": replayed,
            "template_review_required": review_required, "business_rules_checked": False,
            "ready_for_submission": False, "handoff": False, "handoff_available": False}


def _unchanged_source_context(report):
    """Only evidence/plan/check-date fields; canonical reference results may change."""
    attachment = report["attachment_preflight"]
    package = attachment["package"]
    if isinstance(package, dict) and package.get('kind') == 'saved_declaration_attachment_preparation_recipe':
        # A new dataset intentionally invalidates the old output recipe. That
        # is not source drift. Still bind the exact recipe and all current
        # registry, policy, source, job and copy-ledger evidence independently.
        package = {key: package.get(key) for key in (
            'kind', 'receipt_sha256', 'manifest_sha256', 'dataset_id',
            'dataset_sha256', 'binding_fingerprint', 'source_context_sha256')}
    return {"initial_source_freshness": report["initial_source_freshness"],
            "classifier_check_date": report["form_inspection"]["classifier_checks"].get("on"),
            "attachment_plan": attachment["plan"],
            "attachment_plan_references": attachment["plan_references"],
            "attachment_identity": attachment["identity"],
            "attachment_package": package,
            "exporter_archive_binding": attachment.get("exporter_archive_binding")}


def _replay(db, draft, docs, client_id, record_id, report, record, current_data, item):
    request = item["request"]
    result = item["result"]
    if (report["dataset_id"] != result["dataset_id"]
            or report["version_no"] != result["version_no"]
            or report["dataset_sha256"] != result["dataset_sha256"]
            or report["fingerprint"] != result["preflight_fingerprint"]
            or report["catalog_sha256"] != result["catalog_sha256"]):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_replay_stale")
    source = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256 "
                             "FROM record_datasets WHERE id=:id AND record_id=:rid"),
                        {"id": request["expected_dataset_id"], "rid": record_id}).mappings().first()
    if (not source or source["version_no"] != item["source_version_no"]
            or source["dataset_sha256"] != request["expected_dataset_sha256"]):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_replay_stale")
    source_data = form_preflight._dataset(source["dataset_json"], source["dataset_sha256"])
    current_tree = current_data["metadata"]["declaration_template"]
    expected = deepcopy(source_data)
    expected["metadata"]["declaration_template"] = deepcopy(current_tree)
    expected["metadata"]["template_review_required"] = True
    if (expected != current_data
            or packages._digest(current_tree) != result["proposed_tree_sha256"]
            or packages._digest(reference_occurrences(current_tree)) != result["projected_references_sha256"]):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_replay_stale")
    _, plan = reference_proposal._plan(db, draft, docs, request["expected_plan_fingerprint"], record)
    indices = {placement["reference_index"] for placement in request["placements"]}
    try:
        proof = reference_proposal._selected_sources(db, docs, plan, indices, client_id)
    except (packages.DeclarationAttachmentError, ValueError, OSError) as exc:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_replay_stale") from exc
    if proof != result["selected_source_proof_sha256"]:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_replay_stale")
    return _response(record_id, source["id"], result["dataset_id"], result["version_no"],
                     result["dataset_sha256"], result["preflight_fingerprint"],
                     changed=False, replayed=True)


def apply_reference_proposal(draft_id: int, actor_id: int, record_id: int, **payload) -> dict:
    request = ReferenceApplyIn.model_validate(payload)
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        report = form_preflight.inspect_saved_form_preflight_in_session(
            db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        record, row, source, _ = reference_proposal._locked_dataset(db, record_id, report)
        ledger = _ledger(draft, client_id)
        request_dict = request.model_dump(mode="json", exclude={"request_id"})
        uid = str(request.request_id)
        intent_sha = _intent(draft_id, client_id, record_id, actor_id, uid, request_dict)
        prior = next((item for item in ledger["items"] if item["request_id"] == uid), None)
        if prior is not None:
            if (prior["intent_sha256"] != intent_sha or prior["record_id"] != record_id
                    or prior["actor_id"] != actor_id):
                raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_request_reused")
            return _replay(db, draft, docs, client_id, record_id, report, record, source, prior)
        if (report["dataset_id"] != request.expected_dataset_id
                or report["dataset_sha256"] != request.expected_dataset_sha256
                or report["fingerprint"] != request.expected_preflight_fingerprint):
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_stale")
        preview, candidate, row, source = reference_proposal._preview_in_session(
            db, draft, docs, client_id, draft_id, record_id, request, actor_id=actor_id)
        if (preview["proposal_fingerprint"] != request.expected_proposal_fingerprint
                or preview["state"] != "proposed" or candidate is None):
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_proposal_stale")
        if not any(item["state"] == "would_add" for item in preview["placements"]):
            return _response(record_id, row["id"], row["id"], row["version_no"],
                             row["dataset_sha256"], report["fingerprint"],
                             changed=False, replayed=False,
                             review_required=source["metadata"].get("template_review_required") is True)
        if len(ledger["items"]) >= MAX_ITEMS:
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_limit")
        data = deepcopy(source)
        data["metadata"]["declaration_template"] = candidate
        data["metadata"]["template_review_required"] = True
        try:
            encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
            bytes_ = encoded.encode("utf-8")
        except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
            raise packages.DeclarationAttachmentValidationError(["preparation_reference_dataset_invalid"]) from exc
        if len(bytes_) > MAX_DATASET_BYTES:
            raise packages.DeclarationAttachmentValidationError(["preparation_reference_dataset_too_large"])
        digest = hashlib.sha256(bytes_).hexdigest()
        now = datetime.now(timezone.utc)
        version = row["version_no"] + 1
        row_id = db.execute(text(
            "INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,"
            "status,created_at,created_by_user_id) "
            "VALUES(:rid,:version,:data,:sha,'draft',:now,:actor) RETURNING id"),
            {"rid": record_id, "version": version, "data": encoded,
             "sha": digest, "now": now, "actor": actor_id}).scalar_one()
        db.execute(text("UPDATE records SET updated_at=:now WHERE id=:rid"),
                   {"now": now, "rid": record_id})
        # All fresh inspection (which may expire ORM state) precedes ledger assignment.
        fresh = form_preflight.inspect_saved_form_preflight_in_session(
            db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        if (fresh["dataset_id"] != row_id or fresh["dataset_sha256"] != digest
                or fresh["version_no"] != version or fresh["catalog_sha256"] != preview["catalog_sha256"]
                or _unchanged_source_context(fresh) != _unchanged_source_context(report)):
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_result_stale")
        refreshed_record, _, _, _ = reference_proposal._locked_dataset(db, record_id, fresh)
        _, current_plan = reference_proposal._plan(
            db, draft, docs, request.expected_plan_fingerprint, refreshed_record)
        indices = {item.reference_index for item in request.placements}
        try:
            selected_proof = reference_proposal._selected_sources(db, docs, current_plan, indices, client_id)
        except (packages.DeclarationAttachmentError, ValueError, OSError) as exc:
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_sources_changed") from exc
        if selected_proof != preview["selected_source_proof_sha256"]:
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_sources_changed")
        receipt = {
            "contract_version": "1", "scope": SCOPE, "request_id": uid,
            "draft_id": draft_id, "client_id": client_id, "record_id": record_id,
            "actor_id": actor_id, "created_at": now.isoformat(),
            "request": request_dict, "source_version_no": row["version_no"],
            "result": {"dataset_id": row_id, "version_no": version,
                       "dataset_sha256": digest, "preflight_fingerprint": fresh["fingerprint"],
                       "proposed_tree_sha256": preview["proposed_tree_sha256"],
                       "projected_references_sha256": preview["projected_references_sha256"],
                       "catalog_sha256": preview["catalog_sha256"],
                       "selected_source_proof_sha256": selected_proof},
            "intent_sha256": intent_sha,
        }
        if not _valid_receipt(receipt, draft_id, client_id, {record_id}):
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_receipt_invalid")
        updated = {"version": 1, "items": [*ledger["items"], receipt]}
        if len(packages._json(updated).encode("utf-8")) > MAX_LEDGER_BYTES:
            raise packages.DeclarationAttachmentConflictError("preparation_reference_apply_limit")
        draft.extracted_data = {**draft.extracted_data, LEDGER_KEY: updated}
        result = _response(record_id, row["id"], row_id, version, digest,
                           fresh["fingerprint"], changed=True, replayed=False)
        packages.log_event_system(db, "preparation_reference_proposal_applied",
                                  client_id=client_id, user_id=actor_id,
                                  meta_dict={"draft_id": draft_id, "record_id": record_id,
                                             "source_dataset_id": row["id"],
                                             "dataset_id": row_id, "dataset_sha256": digest,
                                             "proposal_fingerprint": preview["proposal_fingerprint"],
                                             "selected_source_proof_sha256": selected_proof,
                                             "placement_count": len(request.placements),
                                             "request_id": uid})
        return result
