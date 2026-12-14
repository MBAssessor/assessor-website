"""Bounded, read-only history/source evidence for saved mass placements.

Current means retained structural correspondence and source bytes, never that
the original human correspondence decision or business rules are correct.
"""
from copy import deepcopy
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages

MAX_VERSIONS = 512
MAX_HISTORY_CHARS = 12_000_000
MAX_ITEM_COMPARISONS = 10_000
_ITEM_METADATA = ("goods_identity_v1", "mif_item_invoice_v1", "mif_non_insurance_costs_v1")


class _Problem(Exception):
    pass


def _history(db, record_id, row):
    from app.domain.preparation.form_preflight import _dataset
    size = db.execute(text("SELECT COUNT(*),COALESCE(SUM(LENGTH(dataset_json)),0),MAX(version_no) "
                           "FROM record_datasets WHERE record_id=:rid"), {"rid":record_id}).one()
    if (size[0] > MAX_VERSIONS or size[1] > MAX_HISTORY_CHARS or size[2] != row["version_no"]
            or size[0] != row["version_no"]):
        raise _Problem("mass_history_limit_or_version")
    rows = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256 FROM record_datasets "
                           "WHERE record_id=:rid ORDER BY version_no"), {"rid":record_id}).mappings().all()
    result = {}
    for entry in rows:
        if type(entry["version_no"]) is not int or entry["version_no"] in result:
            raise _Problem("mass_history_ambiguous")
        snapshot = _dataset(entry["dataset_json"],entry["dataset_sha256"])
        if type(snapshot.get("metadata")) is not dict:
            raise _Problem("mass_history_metadata_invalid")
        result[entry["version_no"]] = (entry, snapshot)
    if sorted(result) != list(range(1,row["version_no"]+1)):
        raise _Problem("mass_history_missing_versions")
    if row["version_no"] not in result or result[row["version_no"]][0]["id"] != row["id"]:
        raise _Problem("mass_history_current_missing")
    return result


def _item_context(data, number, cache):
    from app.domain.preparation.mass_proposal import _targets
    key=id(data)
    if key not in cache:
        nodes, options = _targets(data["metadata"]["declaration_template"])
        meta_sha=packages._digest({k:data["metadata"].get(k) for k in _ITEM_METADATA})
        paths={o['goods_item_number']:o['path'] for o in options}
        contexts={}
        for n,node in nodes.items():
            body=deepcopy(node)
            body['children']=[c for c in body['children'] if c['tag'] not in {'netMass','grossMass'}]
            contexts[n]=(packages._digest({'path':paths[n],'item':body,'metadata_sha256':meta_sha}),node)
        cache[key]=contexts
    contexts=cache[key]
    if number not in contexts:
        raise _Problem("mass_item_missing")
    return contexts[number]


def inspect_mass_freshness(db, draft, docs, client_id, record_id, row, data, catalog_sha, *, witness=None):
    # Imports are deliberately lazy: form_preflight is also used by Apply.
    from app.domain.preparation import mass_apply, mass_proposal, line_choices, invoice_lines, form_preflight, saved_forms
    base = {"contract_version":1,"scope":"mass_history_sources_and_structural_correspondence",
            "state":"not_applicable","reasons":[],"items":[],"applies":0,
            "proof_sha256":None,"business_rules_checked":False,"ready_for_submission":False,"handoff_available":False}
    try:
        history = _history(db,record_id,row)
        ledger = mass_apply._ledger(draft,client_id)
        entries = [i for i in ledger["entries"] if i["record_id"] == record_id]
        if witness is not None:
            # Internal transaction-only witness: exactly one provisional append,
            # never a replacement, and never accepted from an HTTP request.
            if type(witness) is not dict or set(witness) != {"scope","request","source_version_no","actor_id","created_at","placements","proof","result"}:
                raise _Problem("mass_witness_invalid")
            mass_apply._operation(witness["scope"])
            request = mass_apply.MassApplyIn.model_validate(witness["request"])
            result = witness["result"]
            if (not saved_forms._positive_int(witness["actor_id"])
                    or not saved_forms._valid_time(witness["created_at"])
                    or request.request_id in {i["request"]["request_id"] for i in ledger["entries"]}
                    or result["dataset_id"] != row["id"] or result["dataset_sha256"] != row["dataset_sha256"]
                    or result["version_no"] != row["version_no"] or result["catalog_sha256"] != catalog_sha
                    or type(witness["placements"]) is not list or len(witness["placements"]) != len(request.placements)):
                raise _Problem("mass_witness_invalid")
            entries.append({**witness,"draft_id":draft.id,"client_id":client_id,"record_id":record_id})
        marked = [v for v,(_,d) in history.items() if mass_apply.PROOF_KEY in d.get("metadata",{})]
        if not entries:
            if marked or mass_apply.PROOF_KEY in data["metadata"]:
                raise _Problem("mass_provenance_missing")
            return base
        versions = [i["result"]["version_no"] for i in entries]
        if (any(type(v) is not int or v > row["version_no"] for v in versions)
                or len(set(versions)) != len(versions) or versions != sorted(versions)):
            raise _Problem("mass_transitions_ambiguous")
        effective = {};context_cache={}
        last = None
        for entry in entries:
            operation = mass_apply._operation(entry["scope"])
            result = entry["result"]
            old, old_data = history[entry["source_version_no"]]
            applied, applied_data = history[result["version_no"]]
            request = mass_apply.MassApplyIn.model_validate(entry["request"])
            if (result["version_no"] != entry["source_version_no"]+1
                    or old["id"] != request.expected_dataset_id or old["dataset_sha256"] != request.expected_dataset_sha256
                    or applied["id"] != result["dataset_id"] or applied["dataset_sha256"] != result["dataset_sha256"]
                    or len(entry["placements"]) != len(request.placements)):
                raise _Problem("mass_transition_invalid")
            expected_proof = mass_apply._proof(draft.id,client_id,record_id,entry["actor_id"],request,old,
                                               {"placements":entry["placements"]},entry["created_at"],operation)
            if packages._digest(expected_proof) != packages._digest(entry["proof"]):
                raise _Problem("mass_proof_invalid")
            expected, changed = mass_apply._candidate(old_data,entry["placements"])
            expected["metadata"].update({"template_review_required":True,mass_apply.PROOF_KEY:expected_proof})
            if ((operation == "apply" and not changed) or (operation == "rebind" and
                    (changed or any(p["assessment"]["status"] != "already_present" for p in entry["placements"])))
                    or packages._digest(expected) != packages._digest(applied_data)):
                raise _Problem("mass_history_reconstruction_failed")
            for p, selected in zip(entry["placements"],request.placements):
                if any(p.get(k) != v for k,v in selected.model_dump().items()):
                    raise _Problem("mass_placement_request_mismatch")
                tag = {"net_weight":"netMass","gross_weight":"grossMass"}[p["source"]["field"]]
                context, node = _item_context(applied_data,p["target_goods_item_number"],context_cache)
                literal = form_preflight._leaf(node,(tag,),"GoodsItem")
                effective[(p["target_goods_item_number"],tag)] = (entry,p,context,literal)
            last = entry
        if packages._digest(data["metadata"].get(mass_apply.PROOF_KEY)) != packages._digest(last["proof"]):
            raise _Problem("mass_latest_proof_missing_or_replaced")
        # All historical proof-bearing Apply result versions must have a receipt;
        # later ordinary versions may carry that exact last proof forward.
        if len(effective)*len(history)>MAX_ITEM_COMPARISONS:
            raise _Problem("mass_history_work_limit")
        active=None;by_version={e['result']['version_no']:e for e in entries}
        for version,(_,snapshot) in sorted(history.items()):
            if version in by_version:active=by_version[version]
            marker=snapshot.get('metadata',{}).get(mass_apply.PROOF_KEY)
            if ((active is None and marker is not None) or
                    (active is not None and packages._digest(marker)!=packages._digest(active['proof']))):
                raise _Problem('mass_history_proof_changed')
        lines = invoice_lines.inspect_invoice_lines_in_session(db,draft,docs,client_id)
        choices = mass_proposal._current_choices(line_choices._ledger(draft,client_id),lines)
        base.update(state="current",applies=len(entries),proof_sha256=packages._digest(last["proof"]))
        for (number,tag),(entry,p,context,literal) in sorted(effective.items()):
            reasons = []
            if entry["result"]["catalog_sha256"] != catalog_sha:
                reasons.append("mass_catalog_changed")
            request = entry["request"]
            if (lines["line_evidence_fingerprint"] != request["expected_line_evidence_fingerprint"]
                    or choices.get((p["receipt_sha256"],p["observation_id"])) != p["source"]):
                reasons.append("mass_source_or_choice_changed")
            for version,(_,later) in history.items():
                if version < entry["result"]["version_no"]:
                    continue
                try:
                    later_context,node = _item_context(later,number,context_cache)
                    actual = form_preflight._leaf(node,(tag,),"GoodsItem")
                    if later_context != context or actual != literal:
                        reasons.append("mass_item_or_literal_changed");break
                except (_Problem,packages.DeclarationAttachmentError):
                    reasons.append("mass_item_or_literal_changed");break
            base["items"].append({"goods_item_number":number,"field":p["source"]["field"],
                "source_dataset_id":entry["request"]["expected_dataset_id"],
                "applied_dataset_id":entry["result"]["dataset_id"],"saved_literal":literal,
                "source_literal":p["source"]["raw_value"],"document_id":p["source"]["source"]["document_id"],
                "state":"stale" if reasons else "current","reasons":reasons})
        if any(i["state"] != "current" for i in base["items"]):
            base["state"]="stale";base["reasons"]=["mass_evidence_requires_review"]
        return base
    except _Problem as exc:
        base.update(state="unavailable",reasons=[str(exc)],items=[])
    except (packages.DeclarationAttachmentError,SQLAlchemyError,HTTPException,ValueError,TypeError,KeyError,
            UnicodeError,RecursionError,OverflowError):
        base.update(state="unavailable",reasons=["mass_evidence_invalid_or_unavailable"],items=[])
    return base
