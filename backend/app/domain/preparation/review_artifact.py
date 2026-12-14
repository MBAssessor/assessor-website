"""Immutable internal review evidence; explicitly not a submission authorization."""
import hashlib
import json
import os
import re
from zipfile import ZipFile
from uuid import uuid4
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.record_adapter import load_frozen_dataset, reconcile_references
from app.services.customs_forms import inspect as inspect_form, profile
from app.domain.preparation.rule_inventory import catalog_fingerprint
from app.domain.preparation.uniqueness_context import add_uniqueness_context
from app.services.ie515_export import PROFILE, build_ie515_export, check_ie515_document
from app.services.document_pipeline import _package_hash
from app.domain.preparation import clarifications, invoice_lines


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _inputs(db, draft_id, actor_id, record_id, dataset_id, sender_role, *, lock_context=True):
    # Every pass precedes pointer assignment. Refresh source rows rather than
    # reusing a cached DocumentIngest after generator/XSD work.
    db.expire_all()
    draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=lock_context)
    stored, plan = packages._plan(draft, docs)
    package_path, package = packages._verified_package(db, draft, docs, client_id)
    if package["state"] != "approved":
        raise packages.DeclarationAttachmentConflictError("attachment_package_approval_required")
    record, row, dataset = load_frozen_dataset(db, record_id, dataset_id, client_id, lock_context=lock_context)
    from app.services.exporter_archive import require_exporter
    require_exporter(db, client_id, dataset, for_update=lock_context)
    from app.domain.preparation.mass_freshness import inspect_mass_freshness
    mass_source_freshness = inspect_mass_freshness(db,draft,docs,client_id,record_id,row,dataset,
                                                  packages._digest(profile(PROFILE)))
    if plan.lrn != record["lrn"] or (plan.mrn is not None and plan.mrn != record["mrn"]):
        raise packages.DeclarationAttachmentValidationError(["declaration_identity_mismatch"])
    if sender_role not in {"declarant", "representative"}:
        raise packages.DeclarationAttachmentValidationError(["sender_role_required"])
    metadata = dataset.get("metadata", {})
    if not isinstance(metadata, dict) or metadata.get("customs_form_id") != PROFILE or not isinstance(metadata.get("declaration_template"), dict):
        raise packages.DeclarationAttachmentValidationError(["canonical_export_dataset_required"])
    # Structural inspection precedes traversal of user-saved canonical nodes.
    try:
        inspection = inspect_form(PROFILE, metadata["declaration_template"])
        inspection = add_uniqueness_context(profile(PROFILE), metadata["declaration_template"], inspection,
                                            record_lrn=record["lrn"], sender_role=sender_role)
        rule_catalog_sha = catalog_fingerprint(profile(PROFILE))
    except (ImportError, OSError) as exc:
        raise packages.DeclarationAttachmentValidationError(["declaration_profile_unavailable"]) from exc
    references = reconcile_references(metadata["declaration_template"], plan)
    with ZipFile(package_path) as archive:
        manifest_bytes = archive.read("manifest.json")
    manifest = json.loads(manifest_bytes)
    source_fingerprint = stored["source_fingerprint"]
    ledger = clarifications._public(db, client_id, clarifications._ledger(draft), source_fingerprint,
        context_source_fingerprint=clarifications._source_context_fingerprint(db, draft, docs, client_id), draft_id=draft.id)
    if any(item["stale"] for item in ledger["items"]):
        raise packages.DeclarationAttachmentConflictError("clarification_answer_source_stale")
    mail_evidence = None
    if draft.inbound_message_id:
        original = clarifications.read_inbound_body(db, draft.inbound_message_id, client_id)
        mail_evidence = {key: original[key] for key in ("inbound_message_id", "raw_sha256", "body_sha256")}
    try:
        lines = invoice_lines.inspect_invoice_lines_in_session(db, draft, docs, client_id)
        if not isinstance(lines, dict):
            raise ValueError("source_evidence_invalid")
        source_evidence_fp = lines.get("evidence_fingerprint")
        line_evidence_fp = lines.get("line_evidence_fingerprint")
        if any(not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
               for value in (source_evidence_fp, line_evidence_fp)):
            raise ValueError("source_evidence_invalid")
    except (packages.DeclarationAttachmentError, OSError, ValueError, TypeError,
            KeyError, RecursionError, SQLAlchemyError) as exc:
        raise packages.DeclarationAttachmentValidationError(["declaration_source_evidence_unavailable"]) from exc
    binding = {"source_fingerprint": stored["source_fingerprint"], "plan_fingerprint": stored["fingerprint"],
               "source_evidence_binding_version": "1",
               "source_evidence_fingerprint": source_evidence_fp,
               "line_evidence_fingerprint": line_evidence_fp,
               "record_id": record_id, "dataset_id": dataset_id, "dataset_version": row["version_no"],
               "dataset_sha256": row["dataset_sha256"], "sender_role": sender_role,
               "attachment_zip_sha256": _package_hash(package_path),
               "attachment_manifest_sha256": _sha(manifest_bytes),
               "reference_inventory_version": "2",
               "business_rule_catalog_version": "1",
               "business_rule_catalog_sha256": rule_catalog_sha,
               "uniqueness_context_version": "1",
               "uniqueness_context_fingerprint": inspection["uniqueness_context"]["context_fingerprint"],
               "document_references_sha256": packages._digest(references),
               "profile_inspection_sha256": packages._digest(inspection),
               "original_mail_evidence": mail_evidence,
               "open_clarifications": sum(item["effective_status"] != "answer_reviewed" for item in ledger["items"]),
               "clarifications_sha256": packages._digest(ledger),
               "mass_source_freshness": mass_source_freshness}
    return draft, docs, client_id, record, dataset, inspection, references, manifest, binding


def _full_xsd(xml):
    result = check_ie515_document(xml)
    if not (result.get("checked") is True and result.get("valid") is True
            and result.get("envelope_checked") is True and result.get("scope") == "IE515_FULL_DOCUMENT"):
        raise packages.DeclarationAttachmentValidationError(["full_xml_validation_required"])
    exchange = result.get('attachment_exchange')
    if (not isinstance(exchange, dict)
            or exchange.get('state') != 'not_applicable_no_embedded_attachments'
            or exchange.get('items') != [] or exchange.get('blockers') != []):
        # Present embedded attachments need contextual MIME/size evidence;
        # neither XSD success nor an approved local review ZIP supplies it.
        raise packages.DeclarationAttachmentValidationError(['attachment_exchange_review_required'])
    context = result.get('message_context')
    if not isinstance(context, dict) or context.get('sender_identifier_present') is not True:
        raise packages.DeclarationAttachmentValidationError(['message_sender_context_required'])
    # Registry uniqueness remains explicit pending evidence; a local review
    # artifact is permitted, with all business/readiness flags still false.
    return result


def _read(db, draft_id, actor_id, *, lock_context=True):
    draft, _, _ = packages._context(db, draft_id, actor_id, lock=lock_context)
    saved = (draft.extracted_data or {}).get("_preparation_review_artifact")
    if not saved:
        raise packages.DeclarationAttachmentConflictError("declaration_review_artifact_missing")
    values = _inputs(db, draft_id, actor_id, saved["record_id"], saved["dataset_id"], saved["sender_role"], lock_context=lock_context)
    binding = values[-1]
    if packages._digest(binding) != saved["binding_fingerprint"]:
        raise packages.DeclarationAttachmentConflictError("declaration_review_artifact_stale")
    filename = saved["filename"]
    if not re.fullmatch(r"declaration-review-[0-9a-f]{32}\.json", filename):
        raise packages.DeclarationAttachmentValidationError(["invalid_review_artifact_path"])
    path = packages._safe_folder(draft_id) / filename
    if path.is_symlink():
        raise packages.DeclarationAttachmentValidationError(["invalid_review_artifact_path"])
    try:
        with path.open("rb") as source:
            data = source.read(12_000_001)
        if len(data) > 12_000_000 or _sha(data) != saved["sha256"]:
            raise ValueError("artifact_digest")
        artifact = json.loads(data)
    except (OSError, ValueError) as exc:
        raise packages.DeclarationAttachmentValidationError(["review_artifact_digest_mismatch"]) from exc
    # Revalidate the preserved XML; never generate another UUID/envelope on read.
    validation = _full_xsd(artifact["xml_text"])
    if validation.get("schema_sha256") != artifact["xsd_validation"].get("schema_sha256"):
        raise packages.DeclarationAttachmentConflictError("declaration_validation_profile_changed")
    current = _inputs(db, draft_id, actor_id, saved["record_id"], saved["dataset_id"], saved["sender_role"], lock_context=lock_context)[-1]
    if packages._digest(current) != saved["binding_fingerprint"]:
        raise packages.DeclarationAttachmentConflictError("declaration_review_artifact_stale")
    return artifact


def build_review_artifact(draft_id, actor_id, record_id, dataset_id, sender_role, expected_source_fingerprint):
    with packages.SessionLocal() as db:
        values = _inputs(db, draft_id, actor_id, record_id, dataset_id, sender_role)
        draft, docs, client_id, record, dataset, inspection, references, manifest, binding = values
        if binding["source_fingerprint"] != expected_source_fingerprint:
            raise packages.DeclarationAttachmentConflictError("preparation_sources_changed")
        fingerprint = packages._digest(binding)
        saved = (draft.extracted_data or {}).get("_preparation_review_artifact")
        if saved and saved.get("binding_fingerprint") == fingerprint:
            return _read(db, draft_id, actor_id)
        built = build_ie515_export("EX", dataset, record["lrn"], sender_role)
        validation = _full_xsd(built["xml_text"])
        blockers = ["business_rule_coverage_incomplete"]
        if binding["open_clarifications"]:
            blockers.append("clarifications_require_review")
        if inspection.get("issue_count"):
            blockers.append("declaration_profile_issues")
        if inspection.get("classifier_checks", {}).get("unavailable_lists"):
            blockers.append("declaration_classifiers_unavailable")
        if inspection.get("conditional_checks", {}).get("pending_fields"):
            blockers.append("declaration_conditions_pending")
        if binding["mass_source_freshness"]["state"] not in {"current","not_applicable"}:
            blockers.append("mass_sources_require_review")
        artifact = {"contract_version": "1", "artifact_kind": "internal_declaration_review",
                    "state": "prepared_for_review", "ready_for_submission": False,
                    "handoff_available": False, "blockers": blockers, "client_id": client_id,
                    "draft_id": draft_id, "binding": binding, "binding_fingerprint": fingerprint,
                    "dataset_snapshot": dataset, "xml_text": built["xml_text"],
                    "xml_sha256": _sha(built["xml_text"].encode("utf-8")), "envelope": built["envelope"],
                    "xsd_validation": validation, "profile_inspection": inspection,
                    "document_references": references, "attachment_manifest": manifest,
                    "package_approval": {key: (draft.extracted_data or {})["_attachment_package"].get(key)
                                         for key in ("approved_by", "approved_at")},
                    "prepared_by": actor_id, "prepared_at": packages._now(),
                    "notice": "Peržiūros įrodymas. Tai nėra leidimas pasirašyti ar pateikti deklaraciją."}
        data = packages._json(artifact).encode("utf-8")
        if len(data) > 12_000_000:
            raise packages.DeclarationAttachmentValidationError(["review_artifact_size_limit"])
        current = _inputs(db, draft_id, actor_id, record_id, dataset_id, sender_role)[-1]
        if packages._digest(current) != fingerprint:
            raise packages.DeclarationAttachmentConflictError("declaration_review_artifact_stale")
        path = packages._safe_folder(draft_id) / f"declaration-review-{uuid4().hex}.json"
        with path.open("xb") as target:
            os.chmod(path, 0o600)
            target.write(data)
        draft.extracted_data = dict(draft.extracted_data or {}, _preparation_review_artifact={
            "record_id": record_id, "dataset_id": dataset_id, "sender_role": sender_role,
            "binding_fingerprint": fingerprint, "filename": path.name, "sha256": _sha(data)})
        # Publish the pointer and its audit in the same transaction. A failed
        # audit leaves any new private immutable file unreferenced, retained.
        packages._audit(db, "preparation.declaration_review_artifact_prepared", draft, client_id, actor_id, fingerprint)
        return artifact


def get_review_artifact(draft_id, actor_id, *, missing_ok=False):
    """Optional display read distinguishes absence from a broken saved proof.

    Strict reads and all creation/approval/freeze checks remain unchanged.
    _read authenticates ownership before reporting a missing artifact.
    """
    with packages.SessionLocal() as db:
        try:
            return _read(db, draft_id, actor_id)
        except packages.DeclarationAttachmentConflictError as exc:
            if missing_ok is True and str(exc) == "declaration_review_artifact_missing":
                return None
            raise
