"""Authenticated read-only placement preview over a current saved EX draft."""
from copy import deepcopy
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight, invoice_lines, line_choices
from app.domain.preparation.mass_placement import assess_mass_placement
from app.domain.preparation.reference_proposal import _locked_dataset
from app.services.customs_forms import profile

SCOPE = "saved_draft_goods_mass_proposal"
_NUMBER = re.compile(r"[1-9][0-9]{0,4}\Z")


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def portable_strings(cls, value):
        from fastapi import HTTPException
        stack = [value]
        while stack:
            item = stack.pop()
            if type(item) is str:
                try:
                    item.encode("utf-8", errors="strict")
                except UnicodeError as exc:
                    raise HTTPException(422, "mass_proposal_invalid_utf8") from exc
            elif type(item) is dict:
                stack.extend(item.keys()); stack.extend(item.values())
            elif type(item) in (list, tuple):
                stack.extend(item)
        return value


class MassPlacementIn(_Input):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    receipt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    observation_id: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    target_goods_item_number: int = Field(gt=0, le=99999, strict=True)
    reviewed_mass_unit: bool = Field(strict=True)
    reviewed_correspondence: bool = Field(strict=True)
    reason: str = Field(min_length=3, max_length=1000, strict=True)

    @field_validator("reason")
    @classmethod
    def portable_reason(cls, value):
        try:
            if not line_choices._safe_text(value):
                raise ValueError("mass_reason_invalid")
        except UnicodeError as exc:
            raise ValueError("mass_reason_invalid") from exc
        return value

    @model_validator(mode="after")
    def explicit_reviews(self):
        if self.reviewed_mass_unit is not True or self.reviewed_correspondence is not True:
            raise ValueError("mass_reviews_required")
        return self


class MassProposalIn(_Input):
    model_config = ConfigDict(extra="forbid")
    expected_dataset_id: int = Field(gt=0, strict=True)
    expected_dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    expected_preflight_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    expected_line_evidence_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    expected_line_choices_revision: int = Field(ge=0, strict=True)
    placements: list[MassPlacementIn] = Field(default_factory=list, max_length=20)

    @field_validator("placements", mode="before")
    @classmethod
    def real_list(cls, value):
        if type(value) is not list:
            raise ValueError("mass_placements_invalid")
        return value


def _conflict(reason):
    raise packages.DeclarationAttachmentConflictError(reason)


def _targets(tree):
    ships = form_preflight._children(tree, "GoodsShipment", "Declaration")
    if len(ships) != 1:
        _conflict("mass_goods_shipment_unavailable")
    nodes, options = {}, []
    for index, node in enumerate(form_preflight._children(ships[0], "GoodsItem", "GoodsShipment"), 1):
        path = f"/Declaration/GoodsShipment[1]/GoodsItem[{index}]"
        number = form_preflight._leaf(node, ("goodsItemNumber",), path)
        if _NUMBER.fullmatch(number) is None or int(number) in nodes:
            _conflict("mass_goods_item_number_ambiguous")
        key = int(number)
        nodes[key] = node
        options.append({"goods_item_number": key, "path": path,
                        "description": form_preflight._leaf(node, ("descriptionOfGoods",), path)})
    return nodes, options


def _specs():
    result = {}
    def walk(node):
        if node.get("path") in {
            "IE515.Declaration.GoodsShipment.GoodsItem.netMass",
            "IE515.Declaration.GoodsShipment.GoodsItem.grossMass",
        }:
            result[node["tag"]] = node
        for child in node.get("children", []):
            walk(child)
    walk(profile(form_preflight.PROFILE)["tree"])
    return result


def _current_choices(ledger, lines):
    candidates = {c["candidate_id"]: c for c in lines["candidates"]}
    result = {}
    for receipt in ledger["entries"]:
        if receipt["line_evidence_fingerprint"] != lines["line_evidence_fingerprint"]:
            continue
        for choice in receipt["choices"]:
            candidate = candidates.get(choice["candidate_id"])
            if candidate is None or candidate.get("description_transfer_available") is not True:
                _conflict("mass_choice_candidate_unavailable")
            proposals = candidate["value_proposals"]
            observation = next((o for o in proposals["numeric_observations"]
                                if o["id"] == choice["observation_id"]), None)
            if (observation is None or any(choice.get(k) != observation.get(k) for k in
                    ("field", "raw_value", "column", "cell_kind", "source", "coordinate"))
                    or choice["context"] != proposals["context"]
                    or {"notation": choice["notation"], "decimal_value": choice["decimal_value"]}
                    not in observation["options"]):
                _conflict("mass_choice_source_mismatch")
            result[(receipt["receipt_sha256"], choice["observation_id"])] = choice
    return result


def _preview_in_session(db, draft, docs, client_id, draft_id, record_id, request, actor_id):
    report = form_preflight.inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
    if (report["dataset_id"] != request.expected_dataset_id
            or report["dataset_sha256"] != request.expected_dataset_sha256
            or report["fingerprint"] != request.expected_preflight_fingerprint):
        _conflict("mass_proposal_dataset_stale")
    _, _, _, tree = _locked_dataset(db, record_id, report)
    ledger = line_choices._ledger(draft, client_id)
    lines = invoice_lines.inspect_invoice_lines_in_session(db, draft, docs, client_id)
    if (ledger["revision"] != request.expected_line_choices_revision
            or lines["line_evidence_fingerprint"] != request.expected_line_evidence_fingerprint):
        _conflict("mass_proposal_choices_stale")
    choices = _current_choices(ledger, lines)
    nodes, options = _targets(tree)
    result = {"contract_version": 1, "scope": SCOPE, "record_id": record_id,
              "dataset_id": report["dataset_id"], "version_no": report["version_no"],
              "dataset_sha256": report["dataset_sha256"], "catalog_sha256": report["catalog_sha256"],
              "preflight_fingerprint": report["fingerprint"],
              "line_evidence_fingerprint": lines["line_evidence_fingerprint"],
              "line_choices_revision": ledger["revision"],
              "state": "awaiting_selection", "target_options": options,
              "current_choices": [{"receipt_sha256": key[0], **deepcopy(value)} for key, value in choices.items()],
              "placements": [], "changed": False, "eligible_for_mapping": False,
              "business_rules_checked": False, "ready_for_submission": False, "handoff_available": False}
    seen_sources, seen_targets = set(), set()
    specs = _specs()
    for placement in request.placements:
        source_key = (placement.receipt_sha256, placement.observation_id)
        choice = choices.get(source_key)
        if choice is None:
            _conflict("mass_selected_receipt_unavailable")
        # The same observation cannot be duplicated through a different receipt.
        source_identity = (choice["candidate_id"], choice["observation_id"])
        target_key = (placement.target_goods_item_number, choice["field"])
        if source_identity in seen_sources or target_key in seen_targets:
            _conflict("mass_placement_duplicate")
        seen_sources.add(source_identity); seen_targets.add(target_key)
        node = nodes.get(placement.target_goods_item_number)
        if node is None:
            _conflict("mass_target_item_unavailable")
        tag = {"net_weight": "netMass", "gross_weight": "grossMass"}.get(choice["field"])
        current = form_preflight._leaf(node, (tag,), "GoodsItem") if tag else None
        assessment = assess_mass_placement(choice, specs.get(tag), current,
            reviewed_mass_unit=placement.reviewed_mass_unit,
            reviewed_correspondence=placement.reviewed_correspondence)
        result["placements"].append({**placement.model_dump(), "source": deepcopy(choice),
                                     "current_value": current, "assessment": assessment})
    if request.placements:
        result["state"] = "blocked" if any(p["assessment"]["status"] == "blocked"
                                           for p in result["placements"]) else "proposed"
    # Refresh both access and all source rows after calculations; never answer
    # with the cached document list or a receipt appended during computation.
    fresh_draft, fresh_lines = line_choices._refresh_lines(db, draft_id, actor_id, lines["line_evidence_fingerprint"])
    fresh_ledger = line_choices._ledger(fresh_draft, client_id)
    if packages._digest(fresh_ledger) != packages._digest(ledger):
        _conflict("mass_proposal_choices_stale")
    if _current_choices(fresh_ledger, fresh_lines) != choices:
        _conflict("mass_proposal_choices_stale")
    fresh = form_preflight.inspect_saved_form_preflight_in_session(db, fresh_draft, client_id, draft_id, record_id, actor_user_id=actor_id)
    if any(fresh[k] != report[k] for k in ("dataset_id", "dataset_sha256", "fingerprint", "catalog_sha256")):
        _conflict("mass_proposal_dataset_stale")
    # The preflight fingerprint does not bind every record editability field
    # (e.g. archive/status); recheck them, particularly on SQLite without row locks.
    _locked_dataset(db, record_id, fresh)
    result["proposal_fingerprint"] = packages._digest(result)
    return result


def preview_mass_proposal(draft_id, actor_id, record_id, **payload):
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        request = MassProposalIn.model_validate(payload)
        return _preview_in_session(db, draft, docs, client_id, draft_id, record_id, request, actor_id)
