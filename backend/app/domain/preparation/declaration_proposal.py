"""Source-bound EX form proposal, reusing the existing catalog; no Records writes.

Only explicitly selected and still verifiable summary choices are carried over.
Aggregate shipment values never populate individual goods, parties or procedures.
"""
from copy import deepcopy

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.evidence import inspect_sources_in_session
from app.domain.preparation.invoice_lines import inspect_invoice_lines_in_session
from app.domain.preparation.source_choices import TARGETS, _normalize
from app.services.customs_forms import blank, inspect, profile
from app.services.record_template import clean_tree

PROFILE = "ex-ie515-3.10"
MAPPINGS = {
    "currency": ("invoiceCurrency",),
    "total_amount": ("totalAmountInvoiced",),
    "incoterm": ("GoodsShipment", "DeliveryTerms", "incotermCode"),
    "incoterm_place": ("GoodsShipment", "DeliveryTerms", "location"),
    "gross_weight": ("GoodsShipment", "Consignment", "grossMass"),
}


def _set_leaf(tree, schema, path, value):
    node, spec = tree, schema
    for tag in path:
        matches = [child for child in spec["children"] if child["tag"] == tag and not child["system"]]
        if len(matches) != 1:
            raise packages.DeclarationAttachmentValidationError(["proposal_catalog_path_unavailable"])
        spec = matches[0]
        nodes = [child for child in node["children"] if child["tag"] == tag]
        if len(nodes) > 1:
            raise packages.DeclarationAttachmentValidationError(["proposal_path_ambiguous"])
        if not nodes:
            created = blank(spec)
            node["children"].append(created)
            nodes = [created]
        node = nodes[0]
    if spec["children"] or node["children"]:
        raise packages.DeclarationAttachmentValidationError(["proposal_leaf_required"])
    node["text"] = str(value)


def _apply_goods(tree, schema, selected):
    shipment = next(child for child in tree["children"] if child["tag"] == "GoodsShipment")
    shipment_spec = next(child for child in schema["children"] if child["tag"] == "GoodsShipment")
    item_spec = next(child for child in shipment_spec["children"] if child["tag"] == "GoodsItem")
    existing = [child for child in shipment["children"] if child["tag"] == "GoodsItem"]
    if len(existing) != 1 or any(child["text"] for child in existing[0]["children"]):
        raise packages.DeclarationAttachmentValidationError(["proposal_goods_template_ambiguous"])
    insert_at = shipment["children"].index(existing[0])
    shipment["children"] = [child for child in shipment["children"] if child["tag"] != "GoodsItem"]
    applied = []
    for order, candidate in enumerate(selected, 1):
        description = next(cell["value"] for cell in candidate["observations"] if cell["field"] == "description")
        item = blank(item_spec)
        _set_leaf(item, item_spec, ("goodsItemNumber",), order)
        _set_leaf(item, item_spec, ("descriptionOfGoods",), description)
        shipment["children"].insert(insert_at + order - 1, item)
        applied.append({"candidate_id": candidate["candidate_id"], "order": order,
                        "goods_item_number": str(order),
                        "path": f"Declaration/GoodsShipment/GoodsItem[{order}]/descriptionOfGoods",
                        "description": description,
                        "source": deepcopy(candidate["source"]),
                        "document_id": candidate["document_id"],
                        "filename": candidate["filename"],
                        "location": deepcopy(candidate["location"])})
    return applied


def build_declaration_proposal_in_session(db, draft_id, actor_user_id, fields,
                                          expected_evidence_fingerprint, reviewed_scope,
                                          goods_candidate_ids=None, expected_line_evidence_fingerprint=None):
    goods_candidate_ids = [] if goods_candidate_ids is None else goods_candidate_ids
    if (reviewed_scope is not True or not isinstance(fields, list) or not isinstance(goods_candidate_ids, list)
            or not (fields or goods_candidate_ids) or len(goods_candidate_ids) > 100
            or any(not isinstance(value, str) or len(value) != 64 or
                   any(char not in "0123456789abcdef" for char in value) for value in goods_candidate_ids)
            or len(set(goods_candidate_ids)) != len(goods_candidate_ids)
            or len(fields) > len(MAPPINGS) or any(not isinstance(f, str) or f not in MAPPINGS for f in fields)
            or len(set(fields)) != len(fields)):
        raise packages.DeclarationAttachmentValidationError(["proposal_fields_and_reviewed_scope_required"])
    if goods_candidate_ids and (not isinstance(expected_line_evidence_fingerprint, str)
            or len(expected_line_evidence_fingerprint) != 64):
        raise packages.DeclarationAttachmentValidationError(["proposal_line_fingerprint_required"])
    if "incoterm_place" in fields and "incoterm" not in fields:
        raise packages.DeclarationAttachmentValidationError(["proposal_delivery_term_required_for_location"])
    draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
    evidence = inspect_sources_in_session(db, draft, docs, client_id)
    if expected_evidence_fingerprint != evidence["evidence_fingerprint"]:
        raise packages.DeclarationAttachmentConflictError("preparation_evidence_changed")
    if any(evidence["inventory"]["limits"].values()):
        raise packages.DeclarationAttachmentValidationError(["source_inventory_incomplete"])
    line_view = None
    selected_goods = []
    if goods_candidate_ids:
        line_view = inspect_invoice_lines_in_session(db, draft, docs, client_id)
        if line_view["line_evidence_fingerprint"] != expected_line_evidence_fingerprint:
            raise packages.DeclarationAttachmentConflictError("preparation_line_evidence_changed")
        candidates_by_id = {item["candidate_id"]: item for item in line_view["candidates"]}
        if len(candidates_by_id) != len(line_view["candidates"]):
            raise packages.DeclarationAttachmentValidationError(["proposal_goods_candidates_ambiguous"])
        selected_goods = [candidates_by_id.get(value) for value in goods_candidate_ids]
        if any(item is None for item in selected_goods):
            raise packages.DeclarationAttachmentConflictError("proposal_goods_candidate_stale")
        if len({item["document_id"] for item in selected_goods}) != 1:
            raise packages.DeclarationAttachmentValidationError(["proposal_goods_one_document_required"])
        if any(not item["description_transfer_available"] for item in selected_goods):
            raise packages.DeclarationAttachmentValidationError(["proposal_goods_description_unavailable"])
    summary = (draft.extracted_data or {}).get("summary") or {}
    journal = summary.get("_source_choices") or {}
    candidates = {c["candidate_id"]: c for c in evidence["inventory"]["candidates"]}
    spec = profile(PROFILE)
    tree = blank(spec["tree"])
    applied = []
    for field in sorted(fields):
        chosen = journal.get(field)
        if not isinstance(chosen, dict):
            raise packages.DeclarationAttachmentValidationError(["proposal_reviewed_source_required:" + field])
        candidate = candidates.get(chosen.get("candidate_id"))
        if (not candidate or candidate["field"] != field or candidate["source"].get("incomplete")
                or chosen.get("source") != candidate["source"] or not chosen.get("reviewed_by")
                or not chosen.get("reason") or not evidence["input_context_fingerprint"]
                or chosen.get("input_context_fingerprint") != evidence["input_context_fingerprint"]):
            raise packages.DeclarationAttachmentConflictError("proposal_source_choice_stale")
        try:
            value = _normalize(field, candidate["value"])
        except (ValueError, ArithmeticError) as exc:
            raise packages.DeclarationAttachmentValidationError(["proposal_source_value_invalid"]) from exc
        section, key = TARGETS[field]
        if value != chosen.get("value") or (summary.get(section) or {}).get(key) != value:
            raise packages.DeclarationAttachmentConflictError("proposal_summary_choice_changed")
        # Preserve the exact reviewed place. Never shorten it or derive a
        # country / UN/LOCODE from free text to satisfy another field.
        if field == "incoterm_place" and len(value) > 35:
            raise packages.DeclarationAttachmentValidationError(["proposal_delivery_location_too_long"])
        _set_leaf(tree, spec["tree"], MAPPINGS[field], value)
        applied.append({"field": field, "path": "Declaration/" + "/".join(MAPPINGS[field]),
                        "value": value, "choice": deepcopy(chosen)})
    applied_goods = _apply_goods(tree, spec["tree"], selected_goods) if selected_goods else []
    tree = clean_tree(tree)
    inspection = inspect(PROFILE, tree)
    # Force fresh ORM reads: the same Session may otherwise return a cached
    # extraction JSON even when its row changed during catalog inspection.
    db.expire_all()
    # Re-read the original/reply evidence after the catalog inspection.
    current = inspect_sources_in_session(db, draft, docs, client_id)
    if current["evidence_fingerprint"] != expected_evidence_fingerprint:
        raise packages.DeclarationAttachmentConflictError("preparation_evidence_changed")
    if selected_goods:
        current_lines = inspect_invoice_lines_in_session(db, draft, docs, client_id)
        if current_lines["line_evidence_fingerprint"] != expected_line_evidence_fingerprint:
            raise packages.DeclarationAttachmentConflictError("preparation_line_evidence_changed")
    proposal = {"contract_version": "1", "kind": "canonical_export_draft_proposal",
                "profile_id": PROFILE, "draft_id": draft.id, "client_id": client_id,
                "evidence_fingerprint": expected_evidence_fingerprint,
                "catalog_sha256": packages._digest(spec), "declaration": tree,
                "applied_fields": applied, "inspection": inspection,
                "scope_reviewed_by": actor_user_id, "record_created": False,
                "ready_for_submission": False, "handoff_available": False,
                "unmapped_summary_fields": sorted(field for field in journal if field not in fields),
                "blockers": ["proposal_requires_complete_form_review", "business_rule_coverage_incomplete"],
                "notice": "Deklaracijos ruošinys peržiūrai. Prekės, šalys, procedūros ir dokumentų taikymo lygis nespėjami."}
    if selected_goods:
        proposal.update({"goods_candidate_ids": list(goods_candidate_ids),
                         "line_evidence_fingerprint": expected_line_evidence_fingerprint,
                         "applied_goods": applied_goods,
                         "notice": "Deklaracijos ruošinys peržiūrai. Perkelti tik pasirinktų eilučių tikslūs prekių aprašymai; kiekiai, sumos, vienetai, kodai, šalys ir procedūros nespėjami."})
    proposal["proposal_fingerprint"] = packages._digest(proposal)
    return proposal


def build_declaration_proposal(draft_id, actor_user_id, fields,
                               expected_evidence_fingerprint, reviewed_scope,
                               goods_candidate_ids=None, expected_line_evidence_fingerprint=None):
    with packages.SessionLocal() as db:
        return build_declaration_proposal_in_session(db, draft_id, actor_user_id, fields,
                                                     expected_evidence_fingerprint, reviewed_scope,
                                                     goods_candidate_ids, expected_line_evidence_fingerprint)
