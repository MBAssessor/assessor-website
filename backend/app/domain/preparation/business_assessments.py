"""Append-only staff assessments of known frozen review gaps, never readiness.

The evidence locator is a staff assertion about an original document. The
server verifies its same-case identity and bytes, not the stated page or span.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from uuid import UUID

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import business_review, review_artifact, saved_forms


LEDGER_KEY = "_preparation_business_assessments_v1"
SCOPE = "known_frozen_gap_assessments"
MAX_ITEMS = 100
MAX_LEDGER_BYTES = 1_000_000
MAX_EVIDENCE_REFS = 20
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_REQUEST_KEYS = frozenset({
    "request_id", "expected_report_fingerprint", "expected_binding_fingerprint",
    "gap_id", "result", "applicable_rule", "authority_title", "authority_version",
    "authority_section", "rationale", "evidence_refs", "reviewed_gap",
    "supersedes_request_id",
})
_RECEIPT_KEYS = frozenset({
    "contract_version", "scope", "request_id", "request_intent_sha256",
    "draft_id", "client_id", "record_id", "dataset_id", "binding_fingerprint",
    "report_fingerprint", "gap_id", "gap_item_sha256", "gap_kind", "gap_rules",
    "actor_id", "recorded_at", "request",
})
_RESULTS = frozenset({"satisfied", "not_applicable", "failed", "unresolved"})
_POSITIVE = frozenset({"satisfied", "not_applicable"})


def _invalid(code="business_assessment_invalid"):
    raise packages.DeclarationAttachmentValidationError([code])


def _sha(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _uuid(value):
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _text(value, minimum, maximum):
    return (isinstance(value, str) and minimum <= len(value) <= maximum
            and value == value.strip()
            and all(32 <= ord(char) <= 0x10ffff and not 0xd800 <= ord(char) <= 0xdfff
                    for char in value))


def _normalize_request(value):
    if not isinstance(value, dict) or not set(value) <= _REQUEST_KEYS:
        _invalid()
    request = dict(value)
    request.setdefault("supersedes_request_id", None)
    if (set(request) != _REQUEST_KEYS
            or not _uuid(request["request_id"])
            or any(not _sha(request[key]) for key in
                   ("expected_report_fingerprint", "expected_binding_fingerprint", "gap_id"))
            or not isinstance(request["result"], str) or request["result"] not in _RESULTS
            or request["reviewed_gap"] is not True
            or (request["supersedes_request_id"] is not None
                and not _uuid(request["supersedes_request_id"]))
            or not _text(request["applicable_rule"], 2, 160)
            or not _text(request["authority_title"], 3, 200)
            or not _text(request["authority_version"], 1, 100)
            or not _text(request["authority_section"], 1, 160)
            or not _text(request["rationale"], 3, 2000)):
        _invalid()
    refs = request["evidence_refs"]
    if (not isinstance(refs, list) or len(refs) > MAX_EVIDENCE_REFS
            or (request["result"] in _POSITIVE and not refs)):
        _invalid()
    seen = set()
    normalized = []
    for ref in refs:
        if (not isinstance(ref, dict) or set(ref) != {"document_id", "sha256", "locator"}
                or type(ref["document_id"]) is not int or ref["document_id"] <= 0
                or ref["document_id"] in seen or not _sha(ref["sha256"])
                or not _text(ref["locator"], 3, 500)):
            _invalid()
        seen.add(ref["document_id"])
        normalized.append(dict(ref))
    request["evidence_refs"] = normalized
    return request


def _intent(draft_id, client_id, actor_id, request):
    return packages._digest({"draft_id": draft_id, "client_id": client_id,
                             "actor_id": actor_id, "request": request})


def _valid_receipt(item, draft_id, client_id):
    if (not isinstance(item, dict) or set(item) != _RECEIPT_KEYS
            or not isinstance(item.get("request"), dict)
            or set(item["request"]) != _REQUEST_KEYS):
        return False
    try:
        request = _normalize_request(item["request"])
    except packages.DeclarationAttachmentValidationError:
        return False
    if (item["contract_version"] != "1" or item["scope"] != SCOPE
            or not _uuid(item["request_id"])
            or request["request_id"] != item["request_id"]
            or any(not saved_forms._positive_int(item[key]) for key in
                   ("draft_id", "client_id", "record_id", "dataset_id", "actor_id"))
            or item["draft_id"] != draft_id or item["client_id"] != client_id
            or any(not _sha(item[key]) for key in
                   ("request_intent_sha256", "binding_fingerprint", "report_fingerprint",
                    "gap_id", "gap_item_sha256"))
            or request["expected_binding_fingerprint"] != item["binding_fingerprint"]
            or request["expected_report_fingerprint"] != item["report_fingerprint"]
            or request["gap_id"] != item["gap_id"]
            or not isinstance(item["gap_kind"], str)
            or item["gap_kind"] not in {"pending_condition", "classifier_unavailable"}
            or not isinstance(item["gap_rules"], list) or len(item["gap_rules"]) > 20
            or any(not _text(rule, 1, 80) for rule in item["gap_rules"])
            or (item["gap_kind"] == "pending_condition" and not item["gap_rules"])
            or (item["gap_kind"] == "classifier_unavailable" and item["gap_rules"])
            or not saved_forms._valid_time(item["recorded_at"])):
        return False
    return item["request_intent_sha256"] == _intent(
        draft_id, client_id, item["actor_id"], request)


def _ledger(draft, client_id):
    data = draft.extracted_data
    if not isinstance(data, dict):
        raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_invalid")
    ledger = data.get(LEDGER_KEY, {"version": 1, "items": []})
    if (not isinstance(ledger, dict) or set(ledger) != {"version", "items"}
            or type(ledger["version"]) is not int or ledger["version"] != 1
            or not isinstance(ledger["items"], list) or len(ledger["items"]) > MAX_ITEMS):
        raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_invalid")
    try:
        size = len(packages._json(ledger).encode("utf-8"))
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_invalid") from exc
    if size > MAX_LEDGER_BYTES:
        raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_invalid")
    seen, latest = set(), {}
    for item in ledger["items"]:
        if not _valid_receipt(item, draft.id, client_id):
            raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_invalid")
        uid = item["request_id"]
        key = (item["binding_fingerprint"], item["gap_id"])
        prior = latest.get(key)
        if (uid in seen or item["request"]["supersedes_request_id"] != prior):
            raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_invalid")
        seen.add(uid)
        latest[key] = uid
    return ledger, latest


def _selected_originals(artifact, docs):
    """Use the artifact's currently verified ZIP manifest, not an unselected draft file."""
    manifest = artifact.get("attachment_manifest")
    binding = artifact.get("binding")
    if not isinstance(manifest, dict) or not isinstance(binding, dict):
        _invalid("business_assessment_evidence_unavailable")
    try:
        encoded = packages._json(manifest).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise packages.DeclarationAttachmentValidationError(["business_assessment_evidence_unavailable"]) from exc
    if hashlib.sha256(encoded).hexdigest() != binding.get("attachment_manifest_sha256"):
        _invalid("business_assessment_evidence_unavailable")
    accepted = manifest.get("accepted")
    if not isinstance(accepted, list) or len(accepted) > 30:
        _invalid("business_assessment_evidence_unavailable")
    by_id = {doc.id: doc for doc in docs}
    selected = {}
    for entry in accepted:
        if (not isinstance(entry, dict) or not _sha(entry.get("sha256"))
                or not isinstance(entry.get("document_ids"), list)
                or not entry["document_ids"]):
            _invalid("business_assessment_evidence_unavailable")
        for identity in entry["document_ids"]:
            doc = by_id.get(identity) if type(identity) is int and identity > 0 else None
            if doc is None or identity in selected or doc.sha256 != entry["sha256"]:
                _invalid("business_assessment_evidence_unavailable")
            selected[identity] = doc.sha256
    return selected


def _check_evidence(refs, selected):
    if any(selected.get(ref["document_id"]) != ref["sha256"] for ref in refs):
        raise packages.DeclarationAttachmentConflictError("business_assessment_evidence_changed")


def _verify_current_receipts(report, ledger, selected):
    """Never label a same-binding receipt current without its gap and bytes proof."""
    gaps = {gap["gap_id"]: gap for gap in report["gaps"]}
    for item in ledger["items"]:
        if (item["binding_fingerprint"] != report["binding_fingerprint"]
                or item["report_fingerprint"] != report["fingerprint"]):
            continue
        gap = gaps.get(item["gap_id"])
        if (gap is None or item["record_id"] != report["record_id"]
                or item["dataset_id"] != report["dataset_id"]
                or item["gap_item_sha256"] != gap["item_sha256"]
                or item["gap_kind"] != gap["kind"] or item["gap_rules"] != gap["rules"]):
            raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_invalid")
        _check_evidence(item["request"]["evidence_refs"], selected)


def _response(report, ledger, latest, *, changed=False, replayed=False):
    current_ids = {gap["gap_id"] for gap in report["gaps"]}
    items = []
    for item in ledger["items"]:
        if (item["binding_fingerprint"] != report["binding_fingerprint"]
                or item["report_fingerprint"] != report["fingerprint"]
                or item["gap_id"] not in current_ids):
            state = "stale"
        elif latest[(item["binding_fingerprint"], item["gap_id"])] != item["request_id"]:
            state = "superseded"
        else:
            state = "current"
        items.append({"receipt": item, "state": state})
    return {"scope": SCOPE, "draft_id": report["draft_id"],
            "record_id": report["record_id"], "dataset_id": report["dataset_id"],
            "binding_fingerprint": report["binding_fingerprint"],
            "report_fingerprint": report["fingerprint"],
            "hard_blockers": report["hard_blockers"],
            "can_record_assessment": len(ledger["items"]) < MAX_ITEMS,
            "items": items, "changed": changed, "replayed": replayed,
            "business_rules_checked": False, "ready_for_submission": False,
            "handoff": False, "handoff_available": False}


def _public_response(report, ledger, latest, *, changed=False, replayed=False):
    # Projection consumes the already verified current report and receipts.
    # It cannot remove blockers or create an approval / transport permission.
    from app.domain.preparation.approval_gate import project_approval_prerequisites
    response = _response(report, ledger, latest, changed=changed, replayed=replayed)
    response["approval_prerequisites"] = project_approval_prerequisites(report, response)
    return response


def inspect_business_assessments(draft_id: int, actor_id: int) -> dict:
    with packages.SessionLocal() as db:
        artifact = review_artifact._read(db, draft_id, actor_id)
        report = business_review._inventory(artifact, draft_id)
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        ledger, latest = _ledger(draft, client_id)
        _verify_current_receipts(report, ledger, _selected_originals(artifact, docs))
        return _public_response(report, ledger, latest)


def record_business_assessment(draft_id: int, actor_id: int, request_dict: dict) -> dict:
    request = _normalize_request(request_dict)
    with packages.SessionLocal() as db:
        artifact = review_artifact._read(db, draft_id, actor_id)
        report = business_review._inventory(artifact, draft_id)
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        ledger, latest = _ledger(draft, client_id)
        if (request["expected_binding_fingerprint"] != report["binding_fingerprint"]
                or request["expected_report_fingerprint"] != report["fingerprint"]):
            raise packages.DeclarationAttachmentConflictError("business_assessment_review_stale")
        gap = next((gap for gap in report["gaps"] if gap["gap_id"] == request["gap_id"]), None)
        if gap is None:
            raise packages.DeclarationAttachmentConflictError("business_assessment_gap_stale")
        selected = _selected_originals(artifact, docs)
        _verify_current_receipts(report, ledger, selected)
        _check_evidence(request["evidence_refs"], selected)
        intent_sha = _intent(draft_id, client_id, actor_id, request)
        prior = next((item for item in ledger["items"] if item["request_id"] == request["request_id"]), None)
        key = (report["binding_fingerprint"], gap["gap_id"])
        if prior is not None:
            if (prior["actor_id"] != actor_id or prior["request_intent_sha256"] != intent_sha
                    or latest.get(key) != prior["request_id"]):
                raise packages.DeclarationAttachmentConflictError("business_assessment_request_reused")
            return _public_response(report, ledger, latest, replayed=True)
        if len(ledger["items"]) >= MAX_ITEMS:
            raise packages.DeclarationAttachmentConflictError("business_assessment_limit")
        if request["supersedes_request_id"] != latest.get(key):
            raise packages.DeclarationAttachmentConflictError("business_assessment_supersedes_required")

        # Repeat every current-source check before the only ORM ledger assignment.
        fresh_artifact = review_artifact._read(db, draft_id, actor_id)
        fresh = business_review._inventory(fresh_artifact, draft_id)
        fresh_draft, fresh_docs, fresh_client = packages._context(db, draft_id, actor_id)
        if (fresh_client != client_id or fresh["fingerprint"] != report["fingerprint"]
                or fresh["binding_fingerprint"] != report["binding_fingerprint"]
                or not any(item["gap_id"] == gap["gap_id"]
                           and item["item_sha256"] == gap["item_sha256"] for item in fresh["gaps"])):
            raise packages.DeclarationAttachmentConflictError("business_assessment_review_stale")
        fresh_selected = _selected_originals(fresh_artifact, fresh_docs)
        _check_evidence(request["evidence_refs"], fresh_selected)
        fresh_ledger, fresh_latest = _ledger(fresh_draft, fresh_client)
        _verify_current_receipts(fresh, fresh_ledger, fresh_selected)
        if (fresh_ledger != ledger or fresh_latest.get(key) != request["supersedes_request_id"]):
            raise packages.DeclarationAttachmentConflictError("business_assessment_ledger_changed")
        receipt = {"contract_version": "1", "scope": SCOPE,
                   "request_id": request["request_id"], "request_intent_sha256": intent_sha,
                   "draft_id": draft_id, "client_id": client_id,
                   "record_id": fresh["record_id"], "dataset_id": fresh["dataset_id"],
                   "binding_fingerprint": fresh["binding_fingerprint"],
                   "report_fingerprint": fresh["fingerprint"],
                   "gap_id": gap["gap_id"], "gap_item_sha256": gap["item_sha256"],
                   "gap_kind": gap["kind"], "gap_rules": list(gap["rules"]),
                   "actor_id": actor_id, "recorded_at": datetime.now(timezone.utc).isoformat(),
                   "request": request}
        if not _valid_receipt(receipt, draft_id, client_id):
            raise packages.DeclarationAttachmentConflictError("business_assessment_receipt_invalid")
        updated = {"version": 1, "items": [*ledger["items"], receipt]}
        if len(packages._json(updated).encode("utf-8")) > MAX_LEDGER_BYTES:
            raise packages.DeclarationAttachmentConflictError("business_assessment_limit")
        fresh_draft.extracted_data = {**fresh_draft.extracted_data, LEDGER_KEY: updated}
        latest = {**latest, key: request["request_id"]}
        response = _public_response(fresh, updated, latest, changed=True)
        packages.log_event_system(db, "preparation_business_gap_assessed",
                                  client_id=client_id, user_id=actor_id,
                                  meta_dict={"draft_id": draft_id,
                                             "record_id": fresh["record_id"],
                                             "dataset_id": fresh["dataset_id"],
                                             "binding_fingerprint": fresh["binding_fingerprint"],
                                             "report_fingerprint": fresh["fingerprint"],
                                             "gap_id": gap["gap_id"],
                                             "request_id": request["request_id"]})
        return response
