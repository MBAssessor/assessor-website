"""Explicit mass placement into a new immutable EX draft version, never submission."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, field_validator, model_validator
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight, line_choices, mass_proposal, saved_forms
from app.domain.preparation.mass_placement import assess_mass_placement
from app.domain.preparation.reference_apply import _unchanged_source_context
from app.domain.preparation.reference_proposal import _locked_dataset

LEDGER_KEY = "_preparation_mass_applies_v1"
PROOF_KEY = "preparation_mass_apply_v1"
MAX_BYTES = 1_000_000
MAX_DATASET_BYTES = 4_000_000


class MassApplyIn(mass_proposal.MassProposalIn):
    placements: list[mass_proposal.MassPlacementIn] = Field(min_length=1, max_length=20)
    request_id: str = Field(strict=True)
    expected_proposal_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    reviewed_placements: bool = Field(strict=True)

    @field_validator("request_id")
    @classmethod
    def canonical_uuid(cls, value):
        if str(UUID(value)) != value:
            raise ValueError("mass_apply_request_id_invalid")
        return value

    @model_validator(mode="after")
    def explicit_review(self):
        if self.reviewed_placements is not True:
            raise ValueError("mass_apply_review_required")
        return self


def _conflict(reason):
    raise packages.DeclarationAttachmentConflictError(reason)


def _hash(value):
    return line_choices._hash(value)


def _operation(scope):
    if scope == "saved_draft_mass_apply":
        return "apply"
    if scope == "saved_draft_mass_rebind":
        return "rebind"
    _conflict("mass_operation_invalid")


def _intent(draft_id, client_id, record_id, actor_id, request, operation="apply"):
    body = {"draft_id": draft_id, "client_id": client_id, "record_id": record_id,
            "actor_id": actor_id, "request": request}
    if operation == "rebind":
        body["operation"] = operation
    return packages._digest(body)


def _ledger(draft, client_id):
    data = draft.extracted_data
    if type(data) is not dict:
        _conflict("mass_apply_ledger_invalid")
    ledger = data.get(LEDGER_KEY, {"contract_version": 1, "entries": []})
    if (type(ledger) is not dict or set(ledger) != {"contract_version", "entries"}
            or type(ledger["contract_version"]) is not int or ledger["contract_version"] != 1
            or type(ledger["entries"]) is not list or len(ledger["entries"]) > 100):
        _conflict("mass_apply_ledger_invalid")
    linked = {i["record_id"] for i in saved_forms._ledger(draft)["items"]}
    seen = set()
    try:
        if len(packages._json(ledger).encode("utf-8")) > MAX_BYTES:
            raise ValueError("limit")
        for item in ledger["entries"]:
            if type(item) is not dict or set(item) != {"contract_version", "scope", "draft_id", "client_id",
                    "record_id", "actor_id", "created_at", "request", "intent_sha256", "source_version_no",
                    "placements", "proof", "result", "receipt_sha256"}:
                raise ValueError("receipt")
            request = MassApplyIn.model_validate(item["request"])
            operation = _operation(item["scope"])
            result = item["result"]
            if (request.model_dump(mode="json") != item["request"]
                    or type(item["contract_version"]) is not int or item["contract_version"] != 1
                    or type(item["draft_id"]) is not int or item["draft_id"] != draft.id
                    or type(item["client_id"]) is not int or item["client_id"] != client_id
                    or not saved_forms._positive_int(item["record_id"]) or item["record_id"] not in linked
                    or not saved_forms._positive_int(item["actor_id"])
                    or not saved_forms._positive_int(item["source_version_no"])
                    or not saved_forms._valid_time(item["created_at"])
                    or request.request_id in seen or type(item["placements"]) is not list
                    or len(item["placements"]) != len(request.placements)
                    or type(item["proof"]) is not dict or type(result) is not dict
                    or set(result) != {"dataset_id", "version_no", "dataset_sha256", "preflight_fingerprint", "catalog_sha256"}
                    or not saved_forms._positive_int(result["dataset_id"])
                    or not saved_forms._positive_int(result["version_no"])
                    or result["version_no"] != item["source_version_no"] + 1
                    or any(not _hash(result[k]) for k in ("dataset_sha256", "preflight_fingerprint", "catalog_sha256"))
                    or item["intent_sha256"] != _intent(draft.id, client_id, item["record_id"], item["actor_id"], item["request"], operation)
                    or item["receipt_sha256"] != packages._digest({k:v for k,v in item.items() if k != "receipt_sha256"})):
                raise ValueError("receipt")
            seen.add(request.request_id)
            for p, selected in zip(item["placements"], request.placements):
                selection = selected.model_dump()
                if (type(p) is not dict or set(p) != {*selection, "source", "current_value", "assessment"}
                        or any(p[k] != selection[k] for k in selection)
                        or type(p["source"]) is not dict or type(p["assessment"]) is not dict
                        or p["source"]["observation_id"] != selected.observation_id
                        or not line_choices._valid_choice(p["source"], {k:p["source"][k] for k in
                                ("candidate_id", "observation_id", "notation", "reason")})
                        or p["assessment"].get("status") not in {"proposed", "already_present"}):
                    raise ValueError("placement")
                if operation == "rebind" and p["assessment"]["status"] != "already_present":
                    raise ValueError("rebind_requires_equal_mass")
            proof = _proof(draft.id, client_id, item["record_id"], item["actor_id"], request,
                {"id":request.expected_dataset_id,"dataset_sha256":request.expected_dataset_sha256,
                 "version_no":item["source_version_no"]}, {"placements":item["placements"]}, item["created_at"], operation)
            if packages._digest(item["proof"]) != packages._digest(proof):
                raise ValueError("proof")
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError, HTTPException) as exc:
        raise packages.DeclarationAttachmentConflictError("mass_apply_ledger_invalid") from exc
    return ledger


def _candidate(source, placements):
    """Reconstruct exact allowed tree changes; preserve existing equal literals."""
    data = deepcopy(source)
    tree = data["metadata"]["declaration_template"]
    nodes, _ = mass_proposal._targets(tree)
    specs = mass_proposal._specs()
    changed = False
    seen_source, seen_target = set(), set()
    for p in placements:
        source_choice = p["source"]
        identity = (source_choice["candidate_id"], source_choice["observation_id"])
        key = (p["target_goods_item_number"], source_choice["field"])
        if identity in seen_source or key in seen_target:
            _conflict("mass_apply_duplicate")
        seen_source.add(identity); seen_target.add(key)
        node = nodes.get(p["target_goods_item_number"])
        if node is None:
            _conflict("mass_apply_target_unavailable")
        tag = {"net_weight": "netMass", "gross_weight": "grossMass"}.get(source_choice["field"])
        if tag is None:
            _conflict("mass_apply_field_unavailable")
        current = form_preflight._leaf(node, (tag,), "GoodsItem")
        assessment = assess_mass_placement(source_choice, specs.get(tag), current,
            reviewed_mass_unit=p["reviewed_mass_unit"], reviewed_correspondence=p["reviewed_correspondence"])
        if assessment != p["assessment"] or p["current_value"] != current or assessment["status"] == "blocked":
            _conflict("mass_apply_placement_stale")
        if assessment["status"] == "proposed":
            leaves = [child for child in node["children"] if child["tag"] == tag]
            if leaves:
                leaves[0]["text"] = assessment["proposed_value"]
            else:
                node["children"].append({"tag": tag, "text": assessment["proposed_value"], "children": []})
            changed = True
    return data, changed


def _proof(draft_id, client_id, record_id, actor_id, request, row, preview, now, operation="apply"):
    scope = "goods_item_mass_provenance_rebind_only" if operation == "rebind" else "goods_item_mass_placement_only"
    return {"contract_version": 1, "scope": scope, "draft_id": draft_id,
            "client_id": client_id, "record_id": record_id, "actor_id": actor_id, "created_at": now,
            "request_id": request.request_id, "source_dataset_id": row["id"],
            "source_dataset_sha256": row["dataset_sha256"], "source_version_no": row["version_no"],
            "proposal_fingerprint": request.expected_proposal_fingerprint,
            "line_evidence_fingerprint": request.expected_line_evidence_fingerprint,
            "line_choices_revision": request.expected_line_choices_revision,
            "placements": deepcopy(preview["placements"]), "business_rules_checked": False,
            "ready_for_submission": False, "handoff_available": False}


def _response(record_id, source_id, row, report, *, changed=False, replayed=False, review_required=True):
    return {"record_id": record_id, "source_dataset_id": source_id, "dataset_id": row["id"],
            "version_no": row["version_no"], "dataset_sha256": row["dataset_sha256"],
            "preflight_fingerprint": report["fingerprint"], "changed": changed, "replayed": replayed,
            "template_review_required": review_required, "business_rules_checked": False,
            "ready_for_submission": False, "handoff_available": False}


def _fresh_sources(db, draft_id, actor_id, client_id, request, placements):
    draft, lines = line_choices._refresh_lines(db, draft_id, actor_id, request.expected_line_evidence_fingerprint)
    ledger = line_choices._ledger(draft, client_id)
    if ledger["revision"] != request.expected_line_choices_revision:
        _conflict("mass_apply_choices_stale")
    choices = mass_proposal._current_choices(ledger, lines)
    for p, selected in zip(placements, request.placements):
        if (any(p.get(k) != selected.model_dump()[k] for k in selected.model_dump())
                or choices.get((selected.receipt_sha256, selected.observation_id)) != p.get("source")):
            _conflict("mass_apply_sources_stale")
    return draft


def apply_mass_proposal(draft_id, actor_id, record_id, **payload):
    return _write_mass_proposal("apply", draft_id, actor_id, record_id, **payload)


def rebind_mass_proposal(draft_id, actor_id, record_id, **payload):
    return _write_mass_proposal("rebind", draft_id, actor_id, record_id, **payload)


def _result_mass_current(report, placements, dataset_id, operation):
    evidence = report["mass_source_freshness"]
    if operation == "apply":
        return evidence["state"] == "current"
    if evidence["state"] not in {"current", "stale"}:
        return False
    items = {(i["goods_item_number"], i["field"]): i for i in evidence["items"]}
    return all((item := items.get((p["target_goods_item_number"], p["source"]["field"]))) is not None
               and item["state"] == "current" and item["applied_dataset_id"] == dataset_id for p in placements)


def _write_mass_proposal(operation, draft_id, actor_id, record_id, **payload):
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        request = MassApplyIn.model_validate(payload)
        normalized = request.model_dump(mode="json")
        report = form_preflight.inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
        _, row, source, _ = _locked_dataset(db, record_id, report)
        ledger = _ledger(draft, client_id)
        intent = _intent(draft_id, client_id, record_id, actor_id, normalized, operation)
        prior = next((i for i in ledger["entries"] if i["request"]["request_id"] == request.request_id), None)
        if prior is not None:
            if prior["intent_sha256"] != intent or _operation(prior["scope"]) != operation:
                _conflict("mass_apply_request_reused")
            result = prior["result"]
            if (row["id"] != result["dataset_id"] or row["version_no"] != result["version_no"]
                    or row["dataset_sha256"] != result["dataset_sha256"]
                    or report["fingerprint"] != result["preflight_fingerprint"]
                    or report["catalog_sha256"] != result["catalog_sha256"]):
                _conflict("mass_apply_replay_stale")
            old = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256 FROM record_datasets WHERE id=:id AND record_id=:rid"),
                {"id": request.expected_dataset_id, "rid": record_id}).mappings().one_or_none()
            if old is None or old["dataset_sha256"] != request.expected_dataset_sha256 or old["version_no"] != prior["source_version_no"]:
                _conflict("mass_apply_replay_stale")
            old_data = form_preflight._dataset(old["dataset_json"], old["dataset_sha256"])
            draft = _fresh_sources(db, draft_id, actor_id, client_id, request, prior["placements"])
            expected, changed = _candidate(old_data, prior["placements"])
            expected["metadata"].update({"template_review_required": True, PROOF_KEY: prior["proof"]})
            if (operation == "apply" and not changed) or (operation == "rebind" and changed) or expected != source:
                _conflict("mass_apply_replay_stale")
            fresh = form_preflight.inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
            _locked_dataset(db, record_id, fresh)
            draft = _fresh_sources(db, draft_id, actor_id, client_id, request, prior["placements"])
            # SQLite replay has no write lock. Source refresh may have observed
            # a newer dataset/archive state, so bind the return after that read.
            fresh = form_preflight.inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id, actor_user_id=actor_id)
            _locked_dataset(db, record_id, fresh)
            if fresh["fingerprint"] != report["fingerprint"] or packages._digest(_ledger(draft, client_id)) != packages._digest(ledger):
                _conflict("mass_apply_replay_stale")
            return _response(record_id, old["id"], row, fresh, replayed=True)
        if len(ledger["entries"]) >= 100:
            _conflict("mass_apply_ledger_limit")
        if operation == "rebind" and report["mass_source_freshness"]["state"] == "unavailable":
            _conflict("mass_rebind_history_unavailable")
        preview_request = mass_proposal.MassProposalIn.model_validate(request.model_dump(exclude={
            "request_id", "expected_proposal_fingerprint", "reviewed_placements"}))
        preview = mass_proposal._preview_in_session(db, draft, docs, client_id, draft_id, record_id, preview_request, actor_id)
        if preview["state"] != "proposed" or preview["proposal_fingerprint"] != request.expected_proposal_fingerprint:
            _conflict("mass_apply_proposal_stale")
        data, changed = _candidate(source, preview["placements"])
        if operation == "rebind" and (changed or any(p["assessment"]["status"] != "already_present" for p in preview["placements"])):
            _conflict("mass_rebind_requires_equal_mass")
        if not changed and operation == "apply":
            return _response(record_id, row["id"], row, report,
                             review_required=source["metadata"].get("template_review_required") is True)
        now = datetime.now(timezone.utc)
        proof = _proof(draft_id, client_id, record_id, actor_id, request, row, preview, now.isoformat(), operation)
        data["metadata"].update({"template_review_required": True, PROOF_KEY: proof})
        encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
        if len(encoded.encode("utf-8")) > MAX_DATASET_BYTES:
            _conflict("mass_apply_dataset_limit")
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        version = row["version_no"] + 1
        new_id = db.execute(text("INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,status,created_at,created_by_user_id) "
            "VALUES(:rid,:v,:data,:sha,'draft',:now,:actor) RETURNING id"),
            {"rid":record_id,"v":version,"data":encoded,"sha":digest,"now":now,"actor":actor_id}).scalar_one()
        db.execute(text("UPDATE records SET updated_at=:now WHERE id=:rid"), {"now":now,"rid":record_id})
        draft = _fresh_sources(db, draft_id, actor_id, client_id, request, preview["placements"])
        if packages._digest(_ledger(draft, client_id)) != packages._digest(ledger):
            _conflict("mass_apply_ledger_changed")
        scope = "saved_draft_mass_rebind" if operation == "rebind" else "saved_draft_mass_apply"
        witness = {"scope":scope,"request":normalized,"source_version_no":row["version_no"],"actor_id":actor_id,
            "created_at":now.isoformat(),"placements":preview["placements"],"proof":proof,
            "result":{"dataset_id":new_id,"version_no":version,"dataset_sha256":digest,
                      "catalog_sha256":preview["catalog_sha256"]}}
        fresh = form_preflight.inspect_saved_form_preflight_in_session(db, draft, client_id, draft_id, record_id,
                                                                      mass_apply_witness=witness, actor_user_id=actor_id)
        _, new_row, new_data, _ = _locked_dataset(db, record_id, fresh)
        if (new_row["id"] != new_id or new_row["dataset_sha256"] != digest or new_row["version_no"] != version
                or new_data != data or fresh["catalog_sha256"] != preview["catalog_sha256"]
                or not _result_mass_current(fresh, preview["placements"], new_id, operation)
                or _unchanged_source_context(fresh) != _unchanged_source_context(report)):
            _conflict("mass_apply_result_stale")
        draft = _fresh_sources(db, draft_id, actor_id, client_id, request, preview["placements"])
        if packages._digest(_ledger(draft, client_id)) != packages._digest(ledger):
            _conflict("mass_apply_ledger_changed")
        receipt = {"contract_version":1,"scope":scope,"draft_id":draft_id,"client_id":client_id,
            "record_id":record_id,"actor_id":actor_id,"created_at":now.isoformat(),"request":normalized,
            "intent_sha256":intent,"source_version_no":row["version_no"],"placements":preview["placements"],"proof":proof,
            "result":{"dataset_id":new_id,"version_no":version,"dataset_sha256":digest,
                      "preflight_fingerprint":fresh["fingerprint"],"catalog_sha256":fresh["catalog_sha256"]}}
        receipt["receipt_sha256"] = packages._digest(receipt)
        updated = {"contract_version":1,"entries":[*ledger["entries"],receipt]}
        if len(packages._json(updated).encode("utf-8")) > MAX_BYTES:
            _conflict("mass_apply_ledger_limit")
        draft.extracted_data = {**draft.extracted_data, LEDGER_KEY: updated}
        _ledger(draft, client_id)
        result = _response(record_id, row["id"], new_row, fresh, changed=True)
        event = "preparation_mass_provenance_rebound" if operation == "rebind" else "preparation_mass_proposal_applied"
        packages.log_event_system(db,event,client_id=client_id,user_id=actor_id,
            meta_dict={"draft_id":draft_id,"record_id":record_id,"source_dataset_id":row["id"],
                       "dataset_id":new_id,"dataset_sha256":digest,"request_id":request.request_id,
                       "proposal_fingerprint":request.expected_proposal_fingerprint,"receipt_sha256":receipt["receipt_sha256"]})
        return result
