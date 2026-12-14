"""Staff acknowledgement of one saved draft preflight snapshot, never approval."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import re
from uuid import UUID

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight, saved_forms
from app.domain.preparation.contracts import DraftReviewIn
from app.services.record_template import can_edit_template_draft


LEDGER_KEY = "_preparation_draft_reviews"
SCOPE = "saved_draft_preflight_acknowledgement"
MAX_ITEMS = 100
MAX_LEDGER_BYTES = 1_000_000
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_CODE = re.compile(r"[a-z][a-z0-9_]{0,127}\Z")
_RECEIPT_KEYS = frozenset({
    "contract_version", "scope", "request_id", "request_intent_sha256", "draft_id", "client_id",
    "record_id", "dataset_id", "version_no", "dataset_sha256", "preflight_fingerprint",
    "catalog_sha256", "reviewed_by", "reviewed_at", "reviewed_snapshot", "reason", "observed",
})
_OBSERVED_KEYS = frozenset({
    "blockers", "unresolved_scopes", "form_issue_count", "dataset_validation_ok", "goods_match",
    "initial_source_scope", "initial_source_state", "current_evidence_fingerprint",
    "current_line_evidence_fingerprint", "attachment_scope", "attachment_state",
    "attachment_fingerprint", "plan_fingerprint", "package_state", "package_zip_sha256",
    "package_manifest_sha256",
})


def _hash(value):
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _optional_hash(value):
    return value is None or _hash(value)


def _codes(values):
    return (isinstance(values, list) and len(values) <= 100
            and all(isinstance(v, str) and _CODE.fullmatch(v) for v in values))


def _intent_sha(draft_id, client_id, record_id, actor_id, request):
    return packages._digest({"draft_id": draft_id, "client_id": client_id,
                             "record_id": record_id, "actor_id": actor_id,
                             "request": request})


def _valid_receipt(item, draft_id, client_id, linked_records):
    if not isinstance(item, dict) or set(item) != _RECEIPT_KEYS:
        return False
    try:
        request_id = UUID(item["request_id"])
    except (ValueError, TypeError, AttributeError):
        return False
    if (str(request_id) != item["request_id"] or item["contract_version"] != "1"
            or item["scope"] != SCOPE or item["reviewed_snapshot"] is not True
            or any(not saved_forms._positive_int(item[k]) for k in
                   ("draft_id", "client_id", "record_id", "dataset_id", "version_no", "reviewed_by"))
            or item["draft_id"] != draft_id or item["client_id"] != client_id
            or item["record_id"] not in linked_records
            or any(not _hash(item[k]) for k in
                   ("request_intent_sha256", "dataset_sha256", "preflight_fingerprint", "catalog_sha256"))
            or not saved_forms._valid_time(item["reviewed_at"])
            or not isinstance(item["reason"], str) or not 3 <= len(item["reason"]) <= 500
            or item["reason"] != item["reason"].strip()):
        return False
    expected_intent = _intent_sha(item["draft_id"], item["client_id"], item["record_id"],
                                  item["reviewed_by"], {
                                      "request_id": item["request_id"],
                                      "expected_dataset_id": item["dataset_id"],
                                      "expected_dataset_sha256": item["dataset_sha256"],
                                      "expected_preflight_fingerprint": item["preflight_fingerprint"],
                                      "reviewed_snapshot": True, "reason": item["reason"],
                                  })
    if item["request_intent_sha256"] != expected_intent:
        return False
    observed = item["observed"]
    if not isinstance(observed, dict) or set(observed) != _OBSERVED_KEYS:
        return False
    return bool(
        _codes(observed["blockers"]) and _codes(observed["unresolved_scopes"])
        and type(observed["form_issue_count"]) is int and 0 <= observed["form_issue_count"] <= 20000
        and type(observed["dataset_validation_ok"]) is bool and type(observed["goods_match"]) is bool
        and observed["initial_source_scope"] == "initial_save_sources_only"
        and observed["initial_source_state"] in ("current", "stale", "unavailable", "invalid")
        and observed["attachment_scope"] == "draft_attachment_presence_only"
        and observed["attachment_state"] in ("matched", "mismatch", "unavailable")
        and observed["package_state"] in (None, "prepared", "approved")
        and _hash(observed["attachment_fingerprint"])
        and all(_optional_hash(observed[k]) for k in (
            "current_evidence_fingerprint", "current_line_evidence_fingerprint",
            "plan_fingerprint", "package_zip_sha256", "package_manifest_sha256"))
    )


def _ledger(draft, client_id, linked_records):
    data = draft.extracted_data
    if not isinstance(data, dict):
        raise packages.DeclarationAttachmentConflictError("preparation_draft_reviews_invalid")
    if LEDGER_KEY not in data:
        return {"version": 1, "items": []}
    ledger = data[LEDGER_KEY]
    if (not isinstance(ledger, dict) or set(ledger) != {"version", "items"}
            or type(ledger["version"]) is not int or ledger["version"] != 1
            or not isinstance(ledger["items"], list) or len(ledger["items"]) > MAX_ITEMS):
        raise packages.DeclarationAttachmentConflictError("preparation_draft_reviews_invalid")
    try:
        size = len(packages._json(ledger).encode("utf-8"))
    except (TypeError, ValueError, RecursionError, UnicodeError) as exc:
        raise packages.DeclarationAttachmentConflictError("preparation_draft_reviews_invalid") from exc
    if size > MAX_LEDGER_BYTES:
        raise packages.DeclarationAttachmentConflictError("preparation_draft_reviews_invalid")
    seen = set()
    for item in ledger["items"]:
        if (not _valid_receipt(item, draft.id, client_id, linked_records)
                or item["request_id"] in seen):
            raise packages.DeclarationAttachmentConflictError("preparation_draft_reviews_invalid")
        seen.add(item["request_id"])
    return ledger


def _editable(db, report, record_id):
    record = db.execute(text("SELECT id,status,mrn,is_archived FROM records WHERE id=:id"),
                        {"id": record_id}).mappings().one()
    row = db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets "
                          "WHERE id=:id AND record_id=:rid"),
                     {"id": report["dataset_id"], "rid": record_id}).mappings().one()
    data = form_preflight._dataset(row["dataset_json"], row["dataset_sha256"])
    return can_edit_template_draft(record, row, data["metadata"]["declaration_template"], True)


def _context(db, draft_id, actor_id, record_id):
    draft, _, client_id = packages._context(db, draft_id, actor_id)
    report = form_preflight.inspect_saved_form_preflight_in_session(
        db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
    linked_records = {item["record_id"] for item in saved_forms._ledger(draft)["items"]}
    ledger = _ledger(draft, client_id, linked_records)
    editable = _editable(db, report, record_id)
    return draft, client_id, report, ledger, editable


def _response(record_id, report, ledger, editable, *, changed=False, replayed=False):
    items = []
    for item in ledger["items"]:
        if item["record_id"] != record_id:
            continue
        current = bool(editable and item["dataset_id"] == report["dataset_id"]
                       and item["version_no"] == report["version_no"]
                       and item["dataset_sha256"] == report["dataset_sha256"]
                       and item["preflight_fingerprint"] == report["fingerprint"])
        items.append({"receipt": item, "state": "current" if current else "stale"})
    return {"scope": SCOPE, "record_id": record_id,
            "current": {"dataset_id": report["dataset_id"], "version_no": report["version_no"],
                        "dataset_sha256": report["dataset_sha256"],
                        "preflight_fingerprint": report["fingerprint"],
                        "can_record_review": bool(editable and len(ledger["items"]) < MAX_ITEMS)},
            "items": items, "changed": changed, "replayed": replayed,
            "ready_for_submission": False, "handoff_available": False}


def inspect_draft_reviews(draft_id: int, actor_id: int, record_id: int) -> dict:
    with packages.SessionLocal() as db:
        _, _, report, ledger, editable = _context(db, draft_id, actor_id, record_id)
        return _response(record_id, report, ledger, editable)


def record_draft_review(draft_id: int, actor_id: int, record_id: int, **payload) -> dict:
    request = DraftReviewIn.model_validate(payload)
    with packages.SessionLocal() as db:
        draft, client_id, report, ledger, editable = _context(db, draft_id, actor_id, record_id)
        if (report["dataset_id"] != request.expected_dataset_id
                or report["dataset_sha256"] != request.expected_dataset_sha256
                or report["fingerprint"] != request.expected_preflight_fingerprint):
            raise packages.DeclarationAttachmentConflictError("preparation_draft_review_stale")
        if not editable:
            raise packages.DeclarationAttachmentConflictError("preparation_draft_review_unavailable")
        intent_sha = _intent_sha(draft_id, client_id, record_id, actor_id,
                                request.model_dump(mode="json"))
        uuid = str(request.request_id)
        prior = next((item for item in ledger["items"] if item["request_id"] == uuid), None)
        if prior is not None:
            if prior["request_intent_sha256"] != intent_sha:
                raise packages.DeclarationAttachmentConflictError("preparation_draft_review_request_reused")
            return _response(record_id, report, ledger, editable, replayed=True)
        if len(ledger["items"]) >= MAX_ITEMS:
            raise packages.DeclarationAttachmentConflictError("preparation_draft_reviews_limit")
        source = report["initial_source_freshness"]
        attachment = report["attachment_preflight"]
        package = attachment["package"] or {}
        plan = attachment["plan"] or {}
        observed = {
            "blockers": list(report["blockers"]),
            "unresolved_scopes": list(attachment["unresolved_scopes"]),
            "form_issue_count": report["form_inspection"]["issue_count"],
            "dataset_validation_ok": report["dataset_validation"]["ok"],
            "goods_match": report["goods_comparison"]["matches"],
            "initial_source_scope": source["scope"],
            "initial_source_state": source["state"],
            "current_evidence_fingerprint": source["current_evidence_fingerprint"],
            "current_line_evidence_fingerprint": source["current_line_evidence_fingerprint"],
            "attachment_scope": attachment["scope"],
            "attachment_state": attachment["state"],
            "attachment_fingerprint": attachment["fingerprint"],
            "plan_fingerprint": plan.get("fingerprint"),
            "package_state": package.get("state"),
            "package_zip_sha256": package.get("zip_sha256"),
            "package_manifest_sha256": package.get("manifest_sha256"),
        }
        item = {"contract_version": "1", "scope": SCOPE,
                "request_id": uuid, "request_intent_sha256": intent_sha,
                "draft_id": draft_id, "client_id": client_id, "record_id": record_id,
                "dataset_id": report["dataset_id"], "version_no": report["version_no"],
                "dataset_sha256": report["dataset_sha256"],
                "preflight_fingerprint": report["fingerprint"],
                "catalog_sha256": report["catalog_sha256"],
                "reviewed_by": actor_id, "reviewed_at": datetime.now(timezone.utc).isoformat(),
                "reviewed_snapshot": True, "reason": request.reason, "observed": observed}
        if not _valid_receipt(item, draft_id, client_id, {record_id}):
            raise packages.DeclarationAttachmentConflictError("preparation_draft_review_snapshot_invalid")
        updated = {"version": 1, "items": [*ledger["items"], item]}
        if len(packages._json(updated).encode("utf-8")) > MAX_LEDGER_BYTES:
            raise packages.DeclarationAttachmentConflictError("preparation_draft_reviews_limit")
        draft.extracted_data = {**draft.extracted_data, LEDGER_KEY: updated}
        result = _response(record_id, report, updated, editable, changed=True)
        packages.log_event_system(db, "preparation_draft_review_recorded",
                                  client_id=client_id, user_id=actor_id,
                                  meta_dict={"draft_id": draft_id, "record_id": record_id,
                                             "dataset_id": report["dataset_id"],
                                             "dataset_sha256": report["dataset_sha256"],
                                             "preflight_fingerprint": report["fingerprint"],
                                             "request_id": uuid})
        return result
