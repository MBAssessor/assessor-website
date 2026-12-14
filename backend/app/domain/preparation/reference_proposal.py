"""Explicit, read-only plan-reference placement preview for a saved EX draft."""
from __future__ import annotations

from copy import deepcopy
import re

from sqlalchemy import select, text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight
from app.domain.preparation.contracts import ReferenceProposalIn
from app.domain.preparation.record_adapter import reference_occurrences
from app.models.draft_document import DraftDocument
from app.services.record_template import can_edit_template_draft


SCOPE = "saved_draft_document_reference_proposal"
_CODE = re.compile(r"[A-Z0-9]{4}\Z")
_SEQUENCE = re.compile(r"\+?[0-9]{1,5}\Z")
_COLLECTION = {"supporting": "SupportingDocument", "transport": "TransportDocument"}


def _xml_safe(value):
    return isinstance(value, str) and all(
        ord(char) in (9, 10, 13) or 0x20 <= ord(char) <= 0xD7FF
        or 0xE000 <= ord(char) <= 0xFFFD or 0x10000 <= ord(char) <= 0x10FFFF
        for char in value)


def _targets(tree):
    """Enumerate only saved, profile-supported parents; never invent a group."""
    shipment = [child for child in tree.get("children", []) if child["tag"] == "GoodsShipment"]
    if len(shipment) > 1:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_target_ambiguous")
    if not shipment:
        return [], {}
    ship = shipment[0]
    base = "/Declaration/GoodsShipment[1]"
    options = [{"parent_path": base, "kind": "supporting",
                "collection_tag": "SupportingDocument"}]
    nodes = {(base, "supporting"): ship}
    consignments = [child for child in ship.get("children", []) if child["tag"] == "Consignment"]
    if len(consignments) > 1:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_target_ambiguous")
    if consignments:
        path = base + "/Consignment[1]"
        options.append({"parent_path": path, "kind": "transport",
                        "collection_tag": "TransportDocument"})
        nodes[(path, "transport")] = consignments[0]
    items = [child for child in ship.get("children", []) if child["tag"] == "GoodsItem"]
    for index, item in enumerate(items, start=1):
        path = base + f"/GoodsItem[{index}]"
        for kind in ("supporting", "transport"):
            options.append({"parent_path": path, "kind": kind,
                            "collection_tag": _COLLECTION[kind]})
            nodes[(path, kind)] = item
    return options, nodes


def _rows(parent, tag):
    """Return existing rows only if each has one exact key and ordinal 1..n."""
    rows = [child for child in parent.get("children", []) if child["tag"] == tag]
    if len(rows) > 99:
        return None
    for position, row in enumerate(rows, start=1):
        values = {}
        for child in row.get("children", []):
            values.setdefault(child["tag"], []).append(child.get("text"))
        if any(len(values.get(key, [])) != 1 for key in ("sequenceNumber", "type", "referenceNumber")):
            return None
        sequence, code, number = (values[key][0] for key in
                                  ("sequenceNumber", "type", "referenceNumber"))
        if (not isinstance(sequence, str) or _SEQUENCE.fullmatch(sequence) is None
                or int(sequence) != position or not isinstance(code, str)
                or _CODE.fullmatch(code) is None or not isinstance(number, str)
                or not number or number != number.strip() or len(number) > 70
                or not _xml_safe(number)):
            return None
    return rows


def _plan(db, draft, docs, expected, record):
    try:
        stored, plan = packages._plan(draft, docs)
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_plan_invalid") from exc
    try:
        fingerprint = packages._digest({"source_fingerprint": stored["source_fingerprint"],
                                        "selection": stored["selection"]})
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_plan_invalid") from exc
    if stored.get("fingerprint") != fingerprint or fingerprint != expected:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_plan_stale")
    if (not isinstance(record["lrn"], str) or not record["lrn"] or plan.lrn != record["lrn"]
            or plan.mrn != record["mrn"]):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_plan_identity_mismatch")
    return stored, plan


def _locked_dataset(db, record_id, report):
    # Preflight already locked the latest Records row and dataset in this session.
    record = db.execute(text("SELECT id,status,lrn,mrn,is_archived FROM records WHERE id=:id"),
                        {"id": record_id}).mappings().one()
    row = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256,status FROM record_datasets "
                          "WHERE id=:id AND record_id=:rid"),
                     {"id": report["dataset_id"], "rid": record_id}).mappings().one()
    if row["version_no"] != report["version_no"] or row["dataset_sha256"] != report["dataset_sha256"]:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_dataset_stale")
    data = form_preflight._dataset(row["dataset_json"], row["dataset_sha256"])
    tree = data["metadata"]["declaration_template"]
    if not can_edit_template_draft(record, row, tree, True):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_dataset_unavailable")
    return record, row, data, tree


def _view(report, record_id, stored, plan, targets, request):
    selected = {entry.reference_index for entry in request.placements}
    view = {"scope": SCOPE, "record_id": record_id,
            "dataset_id": report["dataset_id"], "version_no": report["version_no"],
            "dataset_sha256": report["dataset_sha256"],
            "preflight_fingerprint": report["fingerprint"],
            "catalog_sha256": report["catalog_sha256"],
            "plan_fingerprint": stored["fingerprint"],
            "state": "awaiting_selection" if not request.placements else "unavailable",
            "target_options": targets,
            "plan_references": [{"index": index, "kind": ref.kind,
                                 "code": ref.code, "number": ref.number}
                                for index, ref in enumerate(packages.submission_references(plan), start=1)],
            "placements": [],
            "unmapped_references": [{"index": index, "kind": ref.kind,
                                     "reason": "additional_unmapped" if ref.kind == "additional"
                                     else "not_selected"}
                                    for index, ref in enumerate(plan.references, start=1)
                                    if index not in selected or ref.kind == "additional"],
            "projected_references": [], "projected_references_sha256": None,
            "proposed_tree_sha256": None,
            "source_proof_scope": "none", "selected_source_proof_sha256": None,
            "changed": False, "business_rules_checked": False,
            "ready_for_submission": False, "handoff_available": False}
    originals = plan.references
    numbered = packages.submission_references(plan)
    if any(a.number != b.number for a,b in zip(originals, numbered)):
        view["submission_numbering_policy"] = packages.attachment_numbering.POLICY
        view["submission_numbering"] = packages.attachment_numbering.numbering_map(plan)
    return view


def _selected_sources(db, docs, plan, indices, client_id):
    selected = [ref for index, ref in enumerate(plan.references, start=1) if index in indices]
    subset = plan.model_copy(update={"references": selected})
    _, proof = packages._sources(db, docs, subset, client_id)
    return packages._digest(sorted(proof, key=lambda item: item["id"]))


def _preview_in_session(db, draft, docs, client_id, draft_id, record_id, request, *, actor_id=None):
    """Return the public preview and its private, same-session candidate/source."""
    report = form_preflight.inspect_saved_form_preflight_in_session(
        db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
    if (report["dataset_id"] != request.expected_dataset_id
            or report["dataset_sha256"] != request.expected_dataset_sha256
            or report["fingerprint"] != request.expected_preflight_fingerprint):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_proposal_stale")
    record, row, data, tree = _locked_dataset(db, record_id, report)
    stored, plan = _plan(db, draft, docs, request.expected_plan_fingerprint, record)
    targets, _ = _targets(tree)
    result = _view(report, record_id, stored, plan, targets, request)
    if request.placements:
        candidate = deepcopy(tree)
        _, nodes = _targets(candidate)
        seen_pair, seen_tuple = set(), set()
        selected_indices = set()
        blocked = False
        for placement in request.placements:
            index, path = placement.reference_index, placement.parent_path
            if index > len(plan.references):
                raise packages.DeclarationAttachmentValidationError(["reference_index_unavailable"])
            ref = packages.submission_references(plan)[index - 1]
            pair = (index, path)
            if pair in seen_pair:
                raise packages.DeclarationAttachmentValidationError(["reference_placement_duplicate"])
            seen_pair.add(pair)
            if not any(path == option["parent_path"] for option in targets):
                raise packages.DeclarationAttachmentValidationError(["reference_parent_invalid"])
            if ref.kind != "additional" and (path, ref.kind) not in nodes:
                raise packages.DeclarationAttachmentValidationError(["reference_parent_invalid"])
            key = (path, ref.kind, ref.code, ref.number)
            if key in seen_tuple:
                raise packages.DeclarationAttachmentValidationError(["reference_placement_duplicate"])
            seen_tuple.add(key)
            selected_indices.add(index)
            placement_view = {"reference_index": index, "parent_path": path,
                              "code": ref.code, "number": ref.number,
                              "state": "blocked", "reasons": []}
            result["placements"].append(placement_view)
            if ref.kind == "additional":
                placement_view["reasons"].append("additional_reference_unmapped")
            elif (not isinstance(ref.code, str) or _CODE.fullmatch(ref.code) is None
                  or not ref.number or ref.number != ref.number.strip()
                  or len(ref.number) > 70 or not _xml_safe(ref.number)):
                placement_view["reasons"].append("reference_value_incompatible")
            elif not ref.files or ref.missing_reason:
                placement_view["reasons"].append("reference_file_evidence_required")
            else:
                parent = nodes[(path, ref.kind)]
                tag = _COLLECTION[ref.kind]
                rows = _rows(parent, tag)
                if rows is None:
                    placement_view["reasons"].append("existing_reference_rows_ambiguous")
                else:
                    matching = [row for row in rows if
                        next(c["text"] for c in row["children"] if c["tag"] == "type") == ref.code
                        and next(c["text"] for c in row["children"] if c["tag"] == "referenceNumber") == ref.number]
                    if len(matching) > 1:
                        placement_view["reasons"].append("existing_reference_duplicate")
                    elif len(matching) == 1:
                        placement_view["state"] = "already_present"
                    elif len(rows) >= 99:
                        placement_view["reasons"].append("reference_collection_limit")
                    else:
                        sequence = str(len(rows) + 1)
                        parent["children"].append({"tag": tag, "text": "", "children": [
                            {"tag": "sequenceNumber", "text": sequence, "children": []},
                            {"tag": "referenceNumber", "text": ref.number, "children": []},
                            {"tag": "type", "text": ref.code, "children": []},
                        ]})
                        placement_view["state"] = "would_add"
            blocked = blocked or placement_view["state"] == "blocked"
        if not blocked:
            try:
                proof_sha = _selected_sources(db, docs, plan, selected_indices, client_id)
            except (packages.DeclarationAttachmentError, ValueError, OSError):
                blocked = True
                for item in result["placements"]:
                    item["state"] = "blocked"
                    item["reasons"].append("selected_source_unavailable")
            if not blocked:
                result["state"] = "proposed"
                result["source_proof_scope"] = "selected_plan_references"
                result["selected_source_proof_sha256"] = proof_sha
                result["projected_references"] = reference_occurrences(candidate)
                result["projected_references_sha256"] = packages._digest(result["projected_references"])
                result["proposed_tree_sha256"] = packages._digest(candidate)
    # A second same-session inspection and source check binds the result to
    # the source, plan and dataset observed after all candidate calculations.
    fresh = form_preflight.inspect_saved_form_preflight_in_session(
        db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
    if (fresh["dataset_id"] != report["dataset_id"]
            or fresh["dataset_sha256"] != report["dataset_sha256"]
            or fresh["fingerprint"] != report["fingerprint"]):
        raise packages.DeclarationAttachmentConflictError("preparation_reference_proposal_stale")
    refreshed_stored, _ = _plan(db, draft, docs, request.expected_plan_fingerprint, record)
    if refreshed_stored["fingerprint"] != stored["fingerprint"]:
        raise packages.DeclarationAttachmentConflictError("preparation_reference_plan_stale")
    if result["state"] == "proposed":
        try:
            if _selected_sources(db, docs, plan, selected_indices, client_id) != result["selected_source_proof_sha256"]:
                raise packages.DeclarationAttachmentConflictError("preparation_reference_sources_changed")
        except (packages.DeclarationAttachmentError, ValueError, OSError) as exc:
            raise packages.DeclarationAttachmentConflictError("preparation_reference_sources_changed") from exc
    result["proposal_fingerprint"] = packages._digest(result)
    return result, candidate if request.placements and result["state"] == "proposed" else None, row, data


def preview_reference_proposal(draft_id: int, actor_id: int, record_id: int, **payload) -> dict:
    request = ReferenceProposalIn.model_validate(payload)
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        result, _, _, _ = _preview_in_session(db, draft, docs, client_id,
                                              draft_id, record_id, request, actor_id=actor_id)
        return result
