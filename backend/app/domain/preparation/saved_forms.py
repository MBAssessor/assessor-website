"""Bounded historical links from a preparation draft to saved Records forms.

The ledger is a pointer, not a declaration or source-currentness assertion.
The save caller owns the transaction; this module never commits it.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages


LEDGER_KEY = "_preparation_form_saves"
MAX_ITEMS = 100
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_ITEM_KEYS = frozenset({"record_id", "proposal_fingerprint", "evidence_fingerprint",
                        "saved_declaration_sha256", "created_by", "created_at"})


def _positive_int(value):
    return type(value) is int and value > 0


def _valid_hash(value):
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _valid_time(value):
    if not isinstance(value, str) or len(value) > 40:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _ledger(draft):
    data = draft.extracted_data
    if not isinstance(data, dict):
        raise packages.DeclarationAttachmentConflictError("preparation_form_saves_invalid")
    value = data.get(LEDGER_KEY)
    if value is None:
        return {"version": 1, "items": []}
    if (not isinstance(value, dict) or set(value) != {"version", "items"}
            or type(value["version"]) is not int or value["version"] != 1
            or not isinstance(value["items"], list) or len(value["items"]) > MAX_ITEMS):
        raise packages.DeclarationAttachmentConflictError("preparation_form_saves_invalid")
    seen_records, seen_proposals = set(), set()
    for item in value["items"]:
        if (not isinstance(item, dict) or set(item) != _ITEM_KEYS
                or not _positive_int(item["record_id"]) or not _positive_int(item["created_by"])
                or not _valid_hash(item["proposal_fingerprint"])
                or not _valid_hash(item["evidence_fingerprint"])
                or not _valid_hash(item["saved_declaration_sha256"])
                or not _valid_time(item["created_at"])
                or item["record_id"] in seen_records or item["proposal_fingerprint"] in seen_proposals):
            raise packages.DeclarationAttachmentConflictError("preparation_form_saves_invalid")
        seen_records.add(item["record_id"])
        seen_proposals.add(item["proposal_fingerprint"])
    return value


def _context(db, draft_id, actor_id, *, lock_context=True):
    draft, _, client_id = packages._context(db, draft_id, actor_id, lock=lock_context)
    return draft, client_id


def ensure_no_duplicate_form(db, draft_id, actor_id, proposal_fingerprint):
    """Reject a distinct request UUID for an already linked proposal."""
    draft, _ = _context(db, draft_id, actor_id)
    if not _valid_hash(proposal_fingerprint):
        raise packages.DeclarationAttachmentValidationError(["preparation_form_proposal_fingerprint_invalid"])
    ledger = _ledger(draft)
    if any(item["proposal_fingerprint"] == proposal_fingerprint for item in ledger["items"]):
        raise packages.DeclarationAttachmentConflictError("preparation_form_already_saved")
    if len(ledger["items"]) >= MAX_ITEMS:
        raise packages.DeclarationAttachmentConflictError("preparation_form_saves_limit")


def link_saved_form(db, draft_id, actor_id, provenance, record_id):
    """Append one immutable pointer in the caller's uncommitted DB session."""
    draft, client_id = _context(db, draft_id, actor_id)
    ledger = _ledger(draft)
    if (not isinstance(provenance, dict) or not _positive_int(record_id)
            or type(provenance.get("draft_id")) is not int or provenance["draft_id"] != draft_id
            or type(provenance.get("client_id")) is not int or provenance["client_id"] != client_id
            or any(not _valid_hash(provenance.get(key)) for key in
                   ("proposal_fingerprint", "evidence_fingerprint", "saved_declaration_sha256"))):
        raise packages.DeclarationAttachmentValidationError(["preparation_form_link_invalid"])
    if (("origin_record_id" in provenance and
         (type(provenance["origin_record_id"]) is not int or provenance["origin_record_id"] != record_id))
            or ("origin_version_no" in provenance and
                (type(provenance["origin_version_no"]) is not int or provenance["origin_version_no"] != 1))):
        raise packages.DeclarationAttachmentValidationError(["preparation_form_link_invalid"])
    if any(item["proposal_fingerprint"] == provenance["proposal_fingerprint"] for item in ledger["items"]):
        raise packages.DeclarationAttachmentConflictError("preparation_form_already_saved")
    if any(item["record_id"] == record_id for item in ledger["items"]):
        raise packages.DeclarationAttachmentConflictError("preparation_form_saves_invalid")
    if len(ledger["items"]) >= MAX_ITEMS:
        raise packages.DeclarationAttachmentConflictError("preparation_form_saves_limit")
    item = {"record_id": record_id,
            "proposal_fingerprint": provenance["proposal_fingerprint"],
            "evidence_fingerprint": provenance["evidence_fingerprint"],
            "saved_declaration_sha256": provenance["saved_declaration_sha256"],
            "created_by": actor_id,
            "created_at": datetime.now(timezone.utc).isoformat()}
    if _verified_row(db, item, draft_id, client_id) is None:
        raise packages.DeclarationAttachmentConflictError("preparation_form_link_unavailable")
    draft.extracted_data = {**draft.extracted_data,
                            LEDGER_KEY: {"version": 1, "items": [*ledger["items"], item]}}
    db.flush()
    return item


def _verified_origin_row(db, item, draft_id, client_id):
    record_id = item["record_id"]
    try:
        record = db.execute(text("SELECT id, client_id, record_type, lrn, mrn, status "
                                 "FROM records WHERE id=:id"), {"id": record_id}).mappings().first()
        if (not record or record["client_id"] != client_id or record["record_type"] != "EX"
                or not isinstance(record["lrn"], str) or not record["lrn"]
                or not isinstance(record["status"], str) or not record["status"]
                or record["mrn"] is not None and not isinstance(record["mrn"], str)):
            return None
        origin = db.execute(text("SELECT id, dataset_json, dataset_sha256 FROM record_datasets "
                                 "WHERE record_id=:id AND version_no=1"),
                            {"id": record_id}).mappings().all()
        latest = db.execute(text("SELECT id, version_no, status FROM record_datasets "
                                 "WHERE record_id=:id ORDER BY version_no DESC LIMIT 1"),
                            {"id": record_id}).mappings().first()
    except SQLAlchemyError:
        return None
    if (len(origin) != 1 or latest is None or not _positive_int(latest["id"])
            or not _positive_int(latest["version_no"])
            or not isinstance(latest["status"], str) or not latest["status"]):
        return None
    raw = origin[0]["dataset_json"]
    if isinstance(raw, str):
        if len(raw.encode("utf-8")) > 4_000_000:
            return None
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return None
        encoded = raw.encode("utf-8")
    elif isinstance(raw, dict):
        data = raw
        try:
            encoded = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
        except (TypeError, ValueError):
            return None
    else:
        return None
    if len(encoded) > 4_000_000 or hashlib.sha256(encoded).hexdigest() != origin[0]["dataset_sha256"]:
        return None
    metadata = data.get("metadata") if isinstance(data, dict) else None
    source = metadata.get("preparation_source_v1") if isinstance(metadata, dict) else None
    if (not isinstance(source, dict) or source.get("contract_version") != "1"
            or source.get("kind") != "preparation_form_source"
            or source.get("snapshot_scope") != "initial_save_only"
            or source.get("profile_id") != "ex-ie515-3.10"
            or not _valid_hash(source.get("catalog_sha256"))
            or type(source.get("origin_record_id")) is not int or source["origin_record_id"] != record_id
            or type(source.get("origin_version_no")) is not int or source["origin_version_no"] != 1
            or type(source.get("draft_id")) is not int or source["draft_id"] != draft_id
            or type(source.get("client_id")) is not int or source["client_id"] != client_id
            or any(source.get(key) != item[key] for key in
                   ("proposal_fingerprint", "evidence_fingerprint", "saved_declaration_sha256"))):
        return None
    tree = metadata.get("declaration_template")
    if not isinstance(tree, dict):
        return None
    try:
        if packages._digest(tree) != source["saved_declaration_sha256"]:
            return None
    except (TypeError, ValueError, RecursionError):
        return None
    return {"record_id": record_id, "available": True, "lrn": record["lrn"],
            "mrn": record["mrn"], "status": record["status"],
            "latest_dataset_id": latest["id"], "latest_version_no": latest["version_no"],
            "latest_dataset_status": latest["status"]}


def inspect_saved_forms(draft_id, actor_id):
    """Read historical links after owner and origin-integrity checks."""
    from app.domain.document_register import preview
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, client_id = _context(db, draft_id, actor_id, lock_context=False)
        ledger = _ledger(draft)
        items = []
        for pointer in ledger["items"]:
            row = _verified_row(db, pointer, draft_id, client_id)
            items.append(row if row is not None else
                         {"record_id": pointer["record_id"], "available": False,
                          "issue": "preparation_saved_form_unavailable"})
        return {"items": items, "issues": [], "changed": False,
                "ready_for_submission": False}


def _verified_row(db,item,draft_id,client_id):
    from app.domain.preparation.form_updates import verified_row
    return verified_row(db,item,draft_id,client_id)
