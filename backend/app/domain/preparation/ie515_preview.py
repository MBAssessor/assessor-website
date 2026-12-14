"""Read-only full-document IE515 XSD calculation for one saved EX draft."""
from __future__ import annotations

from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight
from app.domain.preparation.contracts import Ie515PreviewIn
from app.services import ex_xsd_check, ie515_export
from app.services.record_template import can_edit_template_draft


SCOPE = "saved_draft_ie515_full_xsd_preview"
XSD_SCOPE = "IE515_FULL_DOCUMENT"


def _issues(validation):
    rows = []
    truncated = bool(validation.get("issues_truncated"))
    for issue in validation.get("issues", [])[:100]:
        if not isinstance(issue, str):
            rows.append({"path": "", "message": "xsd_issue_unavailable"})
            continue
        path, separator, message = issue.partition(" — ")
        if not separator:
            path, message = "", issue
        if len(path) > 300 or len(message) > 500:
            truncated = True
        rows.append({"path": path[:300], "message": message[:500]})
    if len(validation.get("issues", [])) > 100:
        truncated = True
    return rows, truncated


def _base_result(report, record_id, role):
    return {
        "scope": SCOPE, "record_id": record_id,
        "dataset_id": report["dataset_id"], "version_no": report["version_no"],
        "dataset_sha256": report["dataset_sha256"],
        "base_preflight_fingerprint": report["fingerprint"],
        "sender_role": role, "state": "unavailable", "checked": False,
        "valid": False, "full_scope": False, "xsd_scope": XSD_SCOPE,
        "schema_version": "3.10", "schema_hashes": dict(ex_xsd_check.PINS),
        "engine": "lxml/libxml2", "envelope_checked": False,
        "issues": [], "total_issues": 0, "issues_truncated": False,
        "xml_sha256": None, "envelope_sha256": None,
        "changed": False, "business_rules_checked": False,
        "ready_for_submission": False, "handoff_available": False,
    }


def _locked_dataset(db, record_id, report):
    # The same transaction already holds draft → Records → latest dataset locks
    # through inspect_saved_form_preflight_in_session.
    record = db.execute(text("SELECT id,status,lrn,mrn,is_archived FROM records WHERE id=:id"),
                        {"id": record_id}).mappings().one()
    row = db.execute(text("SELECT id,record_id,version_no,dataset_json,dataset_sha256,status "
                          "FROM record_datasets WHERE id=:id AND record_id=:rid"),
                     {"id": report["dataset_id"], "rid": record_id}).mappings().one()
    if (row["id"] != report["dataset_id"] or row["version_no"] != report["version_no"]
            or row["dataset_sha256"] != report["dataset_sha256"]):
        raise packages.DeclarationAttachmentConflictError("preparation_ie515_preview_stale")
    data = form_preflight._dataset(row["dataset_json"], row["dataset_sha256"])
    tree = data["metadata"]["declaration_template"]
    if not can_edit_template_draft(record, row, tree, True):
        raise packages.DeclarationAttachmentConflictError("preparation_ie515_preview_unavailable")
    if not isinstance(record["lrn"], str) or not record["lrn"]:
        raise packages.DeclarationAttachmentConflictError("preparation_ie515_preview_lrn_unavailable")
    return record, data


def preview_ie515(draft_id: int, actor_id: int, record_id: int, **payload) -> dict:
    request = Ie515PreviewIn.model_validate(payload)
    with packages.SessionLocal() as db:
        draft, _, client_id = packages._context(db, draft_id, actor_id)
        report = form_preflight.inspect_saved_form_preflight_in_session(
            db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        if (report["dataset_id"] != request.expected_dataset_id
                or report["dataset_sha256"] != request.expected_dataset_sha256
                or report["fingerprint"] != request.expected_preflight_fingerprint):
            raise packages.DeclarationAttachmentConflictError("preparation_ie515_preview_stale")
        record, data = _locked_dataset(db, record_id, report)
        result = _base_result(report, record_id, request.sender_role)
        try:
            built = ie515_export.build_ie515_export(
                "EX", data, record["lrn"], request.sender_role)
        except HTTPException:
            try:
                ie515_export._sender_identifier(
                    data["metadata"]["declaration_template"], request.sender_role)
            except HTTPException:
                result["issues"] = [{"path": ie515_export.SENDER_PATHS[request.sender_role],
                                     "message": "sender_identity_required"}]
            else:
                result["issues"] = [{"path": "", "message": "ie515_build_rejected"}]
            result["total_issues"] = 1
        else:
            xml = built["xml_text"]
            validation = ie515_export.check_ie515_document(xml)
            issues, truncated = _issues(validation)
            full_check = bool(validation["checked"] and validation["envelope_checked"]
                              and validation["scope"] == XSD_SCOPE)
            result.update({
                "state": ("valid" if full_check and validation["valid"] else
                          "invalid" if full_check else "unavailable"),
                "checked": validation["checked"],
                "valid": full_check and validation["valid"],
                "full_scope": full_check,
                "xsd_scope": validation["scope"],
                "schema_version": validation["schema_version"],
                "schema_hashes": validation["schema_sha256"],
                "engine": validation["engine"],
                "envelope_checked": validation["envelope_checked"],
                "issues": issues, "total_issues": validation["total_issues"],
                "issues_truncated": truncated,
                "xml_sha256": sha256(xml.encode("utf-8")).hexdigest(),
                "envelope_sha256": packages._digest(built["envelope"]),
            })
        # Reinspect the current sources and package in this same session after
        # generator/XSD work. A stale request cannot return a successful preview.
        fresh = form_preflight.inspect_saved_form_preflight_in_session(
            db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        if (fresh["dataset_id"] != report["dataset_id"]
                or fresh["dataset_sha256"] != report["dataset_sha256"]
                or fresh["fingerprint"] != report["fingerprint"]):
            raise packages.DeclarationAttachmentConflictError("preparation_ie515_preview_stale")
        result["preview_fingerprint"] = packages._digest(result)
        return result
