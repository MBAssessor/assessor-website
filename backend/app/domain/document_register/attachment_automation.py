"""Pure, explicit attachment proposals, not official customs obligations or AI transport.

No network/DB/storage/routes. The default engine is rule_based. An optional
caller-owned model callback proposes decisions only for policy-unknown documents;
the adapter identity is supplied by trusted configuration, not model text.
Strict document schema: document_id,source_id,source_sha256,document_type,pages,
provenance (nonempty JSON dict), registry_revision (strict nonnegative int),
registry_fingerprint (SHA256). All documents share one registry context.
Pages are ascending 1-based unique ints <=20.
Strict policy schema: policy_id,version,authority='operator_workflow_only',
allow_ai_proposals:bool,rules:[{document_type,action,reason}]. Actions are selected,
excluded,unknown. These mean preparation proposals, never confirmation or legal
necessity. Missing rules and ambiguous page overlaps remain unknown.

The model callback receives a deep-copied JSON context and must return exactly
{identity,input_sha256,decisions}; each decision has document_id,source_id,
source_sha256,pages,provenance_sha256,action,reason. IDs and evidence must exactly
match its supplied context. Extra keys, duplicate/unknown IDs or stale bindings
invalidate all model proposals. Missing decisions remain unknown.

Preparation needs caller-authenticated CURRENT CLEAN receipts. The supplied
is_current flag is not independently authenticated here: the application adapter
must verify its live tenant-bound receipt before calling. No flag in model output
can establish CLEAN, confirmation, access or permission to send.
"""
from copy import deepcopy
import hashlib
import json
import re
import time

_ACTIONS = {"selected", "excluded", "unknown"}
_SHA = re.compile(r"[0-9a-f]{64}\Z")
MAX_OUTPUT_BYTES = 35 * 1024 * 1024
BATCH_WALL_SECONDS = 90


def _canonical(value):
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > 12:
            raise ValueError("json_depth")
        if type(item) is dict:
            if any(type(k) is not str for k in item):
                raise ValueError("json_keys")
            stack.extend((v, depth + 1) for v in item.values())
        elif type(item) is list:
            stack.extend((v, depth + 1) for v in item)
        elif item is not None and type(item) not in (str, int, bool):
            raise ValueError("json_types")
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    if len(text.encode("utf-8")) > 1_000_000:
        raise ValueError("json_size")
    return text


def _hash(value):
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _text(value, minimum=1, maximum=128):
    return (type(value) is str and minimum <= len(value) <= maximum and value == value.strip()
            and all(ord(c) >= 32 and not 127 <= ord(c) <= 159 for c in value))


def _pages(value):
    return (type(value) is list and 1 <= len(value) <= 20 and
            all(type(p) is int and 1 <= p <= 20 for p in value) and value == sorted(set(value)))


def _documents(documents):
    _canonical(documents)
    if type(documents) is not list or not 1 <= len(documents) <= 60:
        raise ValueError("document_budget")
    ids, sources, contexts = set(), {}, set()
    for doc in documents:
        if type(doc) is not dict or set(doc) != {"document_id", "source_id", "source_sha256", "document_type", "pages", "provenance", "registry_revision", "registry_fingerprint"}:
            raise ValueError("document_schema")
        if any(not _text(doc[k]) for k in ("document_id", "source_id", "document_type")) or doc["document_id"] in ids:
            raise ValueError("document_identity")
        if (type(doc["source_sha256"]) is not str or not _SHA.fullmatch(doc["source_sha256"]) or
                not _pages(doc["pages"]) or type(doc["provenance"]) is not dict or not doc["provenance"]):
            raise ValueError("document_evidence")
        if (type(doc["registry_revision"]) is not int or not 0 <= doc["registry_revision"] <= 1_000_000
                or type(doc["registry_fingerprint"]) is not str or not _SHA.fullmatch(doc["registry_fingerprint"])):
            raise ValueError("registry_context_invalid")
        contexts.add((doc["registry_revision"], doc["registry_fingerprint"]))
        ids.add(doc["document_id"])
        if doc["source_id"] in sources and sources[doc["source_id"]] != doc["source_sha256"]:
            raise ValueError("source_identity_ambiguous")
        sources[doc["source_id"]] = doc["source_sha256"]
    if len(contexts) != 1:
        raise ValueError("registry_context_mismatch")
    if len(sources) > 30:
        raise ValueError("source_budget")


def _policy(policy):
    _canonical(policy)
    if (type(policy) is not dict or set(policy) != {"policy_id", "version", "authority", "allow_ai_proposals", "rules"}
            or not _text(policy["policy_id"]) or not _text(policy["version"])
            or policy["authority"] != "operator_workflow_only" or type(policy["allow_ai_proposals"]) is not bool
            or type(policy["rules"]) is not list or len(policy["rules"]) > 60):
        raise ValueError("policy_schema_or_authority")
    rules = {}
    for rule in policy["rules"]:
        if (type(rule) is not dict or set(rule) != {"document_type", "action", "reason"}
                or not _text(rule["document_type"]) or type(rule["action"]) is not str or rule["action"] not in _ACTIONS
                or not _text(rule["reason"], 3, 1000) or rule["document_type"] in rules):
            raise ValueError("policy_rule")
        rules[rule["document_type"]] = rule
    return rules


def plan_attachments(documents, policy, *, ai_adapter=None, ai_identity=None):
    """Produce a replay-stable hashed manifest with explicit per-document reasons."""
    _documents(documents)
    rules = _policy(policy)
    decisions, ambiguous = [], set()
    for i, doc in enumerate(documents):
        for other in documents[i + 1:]:
            if doc["source_sha256"] == other["source_sha256"] and set(doc["pages"]) & set(other["pages"]):
                ambiguous.update((doc["document_id"], other["document_id"]))
    for doc in documents:
        rule = rules.get(doc["document_type"])
        action, reason = (rule["action"], rule["reason"]) if rule else ("unknown", "No explicit policy rule")
        if doc["document_id"] in ambiguous:
            action, reason = "unknown", "Overlapping source pages require human resolution"
        decisions.append({**deepcopy(doc), "action": action, "reason": reason,
                          "decision_engine": "rule_based", "confirmed": False})
    engine, identity, adapter_status = "rule_based", None, "not_requested"
    pending = [d for d in decisions if d["action"] == "unknown" and d["document_id"] not in ambiguous]
    if ai_adapter is not None:
        if (not callable(ai_adapter) or policy["allow_ai_proposals"] is not True or type(ai_identity) is not dict
                or set(ai_identity) != {"provider", "model", "version"}
                or any(not _text(v) for v in ai_identity.values())):
            raise ValueError("ai_adapter_policy_or_identity")
        identity, adapter_status = deepcopy(ai_identity), "no_eligible_documents"
        if pending:
            engine = "ai_assisted"
            context = {"contract_version": 1, "registry_revision": documents[0]["registry_revision"],
                       "registry_fingerprint": documents[0]["registry_fingerprint"],
                       "policy": deepcopy(policy), "policy_sha256": _hash(policy),
                       "documents": [{k: deepcopy(d[k]) for k in ("document_id", "source_id", "source_sha256", "pages")} |
                                     {"provenance_sha256": _hash(d["provenance"]),
                                      "evidence": deepcopy(d["provenance"]),
                                      "document_type": d["document_type"]} for d in pending]}
            binding = _hash(context)
            try:
                response = ai_adapter(deepcopy({**context, "input_sha256": binding}))
                _canonical(response)
                if (type(response) is not dict or set(response) != {"identity", "input_sha256", "decisions"}
                        or response["identity"] != ai_identity or response["input_sha256"] != binding
                        or type(response["decisions"]) is not list or len(response["decisions"]) > len(pending)):
                    raise ValueError("ai_response_schema")
                supplied, by_id = {}, {d["document_id"]: d for d in pending}
                for entry in response["decisions"]:
                    if type(entry) is not dict or set(entry) != {"document_id", "source_id", "source_sha256", "pages", "provenance_sha256", "action", "reason"}:
                        raise ValueError("ai_decision_schema")
                    key = entry["document_id"]
                    if type(key) is not str or key not in by_id or key in supplied:
                        raise ValueError("ai_decision_identity")
                    expected = by_id[key]
                    if (any(entry[k] != expected[k] for k in ("source_id", "source_sha256", "pages"))
                            or not _pages(entry["pages"]) or entry["provenance_sha256"] != _hash(expected["provenance"])
                            or type(entry["action"]) is not str or entry["action"] not in _ACTIONS
                            or not _text(entry["reason"], 3, 1000)):
                        raise ValueError("ai_decision_binding")
                    supplied[key] = entry
                for doc in pending:
                    entry = supplied.get(doc["document_id"])
                    if entry:
                        doc.update(action=entry["action"], reason=entry["reason"], decision_engine="ai_assisted")
                    else:
                        doc["reason"] = "Model omitted document; human review required"
                adapter_status = "validated_proposals"
            except Exception:
                adapter_status = "invalid_or_failed_proposals"
                for doc in pending:
                    doc.update(action="unknown", reason="Model response invalid or unavailable; human review required")
    plan = {"contract_version": 1, "scope": "attachment_preparation_proposals", "engine": engine,
            "ai_identity": identity, "adapter_status": adapter_status, "policy": deepcopy(policy),
            "policy_sha256": _hash(policy), "registry_revision": documents[0]["registry_revision"],
            "registry_fingerprint": documents[0]["registry_fingerprint"],
            "documents": decisions, "legal_obligations_verified": False,
            "can_send": False, "confirmed": False, "requires_review": True}
    from app.domain.document_register.rule_context import binding
    plan['rules_context'] = binding('document_assessment')
    plan["plan_sha256"] = _hash(plan)
    return plan


def assessment_summary(plan):
    """Describe retained proposal evidence, never infer live model health/approval.

    Old queue receipts remain immutable. In particular a technically valid model
    response with action=unknown is not a failed inference, and an empty workflow
    policy cannot establish which originals customs requires.
    """
    plan = plan or {}
    policy = plan.get('policy', {})
    documents = plan.get('documents', [])
    ruled_types = {r['document_type'] for r in policy.get('rules', [])}
    unruled = sorted({d['document_type'] for d in documents if d['document_type'] not in ruled_types})
    status = plan.get('adapter_status')
    evidence = [d.get('provenance', {}) for d in documents]
    return {'scope': 'attachment_preparation_proposals',
            'adapter_status': status, 'response_validated': status == 'validated_proposals',
            'model_identity': deepcopy(plan.get('ai_identity')),
            'policy_id': policy.get('policy_id'), 'policy_version': policy.get('version'),
            'selection_status': ('not_assessed' if not documents else 'workflow_policy_missing' if unruled
                                 else 'unknown_proposal' if any(d['action'] == 'unknown' for d in documents)
                                 else 'proposal_only'),
            'document_types_without_rule': unruled,
            'evidence_scope': ('not_assessed' if not evidence else 'excerpt_only'
                               if all(p.get('excerpt_only') is True for p in evidence) else 'retained_provenance'),
            'legal_obligations_verified': False, 'requires_review': True, 'can_send': False}


def prepare_selected_pdfs(plan, sources, clean_receipts, *, prepare_copy=None):
    """Explicit bounded preparation; caller verifies current tenant-bound CLEAN receipts.

    sources maps source_id to immutable PDF bytes. Receipt exact keys are
    source_id,source_sha256,receipt_sha256,status,is_current,registry_revision,
    registry_fingerprint; receipt identity and
    freshness must be independently authenticated by the application caller.
    Results are terminal per document; no unknown/excluded fallback to selection.
    Input bytes are capped at 60 MiB and retained unique output bytes at 35 MiB.
    A 90s cumulative wall deadline is checked before each worker and on return;
    an in-flight worker still has its own 45s hard timeout, so the batch may finish
    after 90s, but late output is discarded and no further work starts. This is a
    deadline for accepting work, not preemption of caller-provided callbacks.
    """
    deadline = time.monotonic() + BATCH_WALL_SECONDS
    from app.domain.declarations.attachment_derivative import prepare_pdf_copy
    if (type(plan) is not dict or "plan_sha256" not in plan or
            plan["plan_sha256"] != _hash({k: v for k, v in plan.items() if k != "plan_sha256"})
            or plan.get("scope") != "attachment_preparation_proposals" or plan.get("can_send") is not False
            or plan.get("confirmed") is not False or plan.get("legal_obligations_verified") is not False):
        raise ValueError("plan_invalid")
    _documents([{k: d[k] for k in ("document_id", "source_id", "source_sha256", "document_type", "pages", "provenance", "registry_revision", "registry_fingerprint")} for d in plan["documents"]])
    _policy(plan["policy"])
    if (plan.get("policy_sha256") != _hash(plan["policy"]) or
            type(plan.get("registry_revision")) is not int or plan["registry_revision"] != plan["documents"][0]["registry_revision"]
            or plan.get("registry_fingerprint") != plan["documents"][0]["registry_fingerprint"]):
        raise ValueError("plan_context_invalid")
    for document in plan["documents"]:
        if (type(document.get("action")) is not str or document["action"] not in _ACTIONS
                or document.get("confirmed") is not False or not _text(document.get("reason"), 3, 1000)
                or document.get("decision_engine") not in ("rule_based", "ai_assisted")):
            raise ValueError("plan_decision_invalid")
    if type(sources) is not dict or len(sources) > 30 or type(clean_receipts) is not dict or len(clean_receipts) > 30:
        raise ValueError("source_or_receipt_budget")
    if (any(type(v) is not bytes for v in sources.values()) or
            sum(len(v) for v in sources.values()) > 60 * 1024 * 1024):
        raise ValueError("total_source_byte_budget")
    sources, clean_receipts = dict(sources), deepcopy(clean_receipts)
    operation = prepare_pdf_copy if prepare_copy is None else prepare_copy
    results, cache, verified, retained = [], {}, {}, {}
    output_bytes, exhausted = 0, None
    for doc in plan["documents"]:
        item = {"document_id": doc["document_id"], "state": "blocked", "can_send": False}
        if exhausted is None and time.monotonic() >= deadline:
            exhausted = "batch_time_budget_exceeded"
        if exhausted:
            results.append({**item, "reason": exhausted})
            continue
        if doc["action"] != "selected":
            results.append({**item, "reason": "document_not_selected"})
            continue
        try:
            receipt, data = clean_receipts.get(doc["source_id"]), sources.get(doc["source_id"])
            if (type(receipt) is not dict or set(receipt) != {"source_id", "source_sha256", "receipt_sha256", "status", "is_current", "registry_revision", "registry_fingerprint"}
                    or receipt["source_id"] != doc["source_id"] or receipt["source_sha256"] != doc["source_sha256"]
                    or type(receipt["registry_revision"]) is not int or receipt["registry_revision"] != doc["registry_revision"]
                    or receipt["registry_fingerprint"] != doc["registry_fingerprint"]
                    or receipt["status"] != "CLEAN" or receipt["is_current"] is not True
                    or type(receipt["receipt_sha256"]) is not str or not _SHA.fullmatch(receipt["receipt_sha256"])
                    or type(data) is not bytes or not 0 < len(data) <= 15 * 1024 * 1024):
                raise ValueError("source_clean_receipt_required")
            source_key = (doc["source_id"], doc["source_sha256"])
            if source_key not in verified:
                verified[source_key] = hashlib.sha256(data).hexdigest() == doc["source_sha256"]
            if not verified[source_key]:
                raise ValueError("source_sha_mismatch")
            key = (doc["source_sha256"], tuple(doc["pages"]))
            if key not in cache:
                if time.monotonic() >= deadline:
                    exhausted = "batch_time_budget_exceeded"
                    results.append({**item, "reason": exhausted})
                    continue
                result = operation(data, doc["source_sha256"], list(doc["pages"]))
                # No unvalidated or late bytes enter the cache/results.
                cache[key] = {"state": "blocked"}
                if time.monotonic() >= deadline:
                    result = None
                    exhausted = "batch_time_budget_exceeded"
                    results.append({**item, "reason": exhausted})
                    continue
            else:
                result = cache[key]
            if type(result) is not dict or result.get("state") != "candidate":
                raise ValueError("derivative_preparation_blocked")
            manifest, output = result.get("manifest"), result.get("data")
            if (type(manifest) is not dict or type(output) is not bytes or not 0 < len(output) <= 15 * 1024 * 1024
                    or manifest.get("source_sha256") != doc["source_sha256"]
                    or manifest.get("output_sha256") != hashlib.sha256(output).hexdigest()
                    or manifest.get("page_map") != [{"source_page": p, "output_page": i} for i, p in enumerate(doc["pages"], 1)]
                    or manifest.get("antivirus_status") != "pending" or manifest.get("can_send") is not False
                    or type(manifest.get("quality")) is not dict
                    or manifest["quality"].get("all_selected_pages_match") is not True):
                raise ValueError("derivative_result_invalid")
            _canonical(manifest)
            if time.monotonic() >= deadline:
                result, output = None, None
                exhausted = "batch_time_budget_exceeded"
                results.append({**item, "reason": exhausted})
                continue
            output_sha = manifest["output_sha256"]
            if output_sha not in retained:
                if output_bytes + len(output) > MAX_OUTPUT_BYTES:
                    result, output = None, None
                    exhausted = "batch_output_budget_exceeded"
                    results.append({**item, "reason": exhausted})
                    continue
                if time.monotonic() >= deadline:
                    result, output = None, None
                    exhausted = "batch_time_budget_exceeded"
                    results.append({**item, "reason": exhausted})
                    continue
                retained[output_sha] = output
                output_bytes += len(output)
            # Reuse the exact immutable object for byte-identical copies; cache
            # and result references do not multiply retained memory accounting.
            output = retained[output_sha]
            cache[key] = {"state": "candidate", "data": output, "manifest": manifest}
            result = cache[key]
            results.append({"document_id": doc["document_id"], "state": "candidate", "data": output,
                            "manifest": deepcopy(manifest), "can_send": False, "legal_obligations_verified": False})
        except Exception:
            results.append({**item, "reason": "trusted_source_or_derivative_check_failed"})
    return {"plan_sha256": plan["plan_sha256"], "results": results, "can_send": False,
            "legal_obligations_verified": False, "antivirus_required_for_candidates": True,
            "retained_output_bytes": output_bytes, "output_byte_limit": MAX_OUTPUT_BYTES,
            "batch_wall_seconds": BATCH_WALL_SECONDS, "budget_exhausted": exhausted}
