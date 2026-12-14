import { exactJson, isSha256 } from './descriptionReview.js';
import { validateChoiceFreshness, validateEditorialTargets } from './descriptionEditorial.js';

const scope = 'saved_draft_description_editorial_apply_only';
const id = v => Number.isSafeInteger(v) && v > 0;
const uuid = v => typeof v === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(v);
const safe = v => typeof v === 'string' && v.trim().length >= 3 && Array.from(v).length <= 1000 && !/[\p{C}\p{Zl}\p{Zp}]/u.test(v);
const flags = v => v && ['approved', 'business_rules_checked', 'ready_for_submission', 'handoff_available'].every(k => v[k] === false);
const requestKeys = ['contract_version', 'request_id', 'expected_revision', 'expected_choice_receipt_sha256',
  'expected_composition_sha256', 'expected_dataset_id', 'expected_dataset_sha256',
  'expected_preflight_fingerprint', 'target_goods_item_number', 'expected_target_sha256', 'reviewed_overwrite', 'reason'];
export function validApplyRequest(v) {
  return v && exactJson(Object.keys(v).sort(), [...requestKeys].sort()) && v.contract_version === 1 && uuid(v.request_id) &&
    Number.isInteger(v.expected_revision) && v.expected_revision >= 0 && v.expected_revision < 20 &&
    id(v.expected_dataset_id) && id(v.target_goods_item_number) && v.target_goods_item_number <= 99999 &&
    requestKeys.filter(k => k.endsWith('sha256') || k === 'expected_preflight_fingerprint').every(k => isSha256(v[k])) &&
    v.reviewed_overwrite === true && safe(v.reason);
}
export function validateApplyLedger(v, draftId) {
  return v && v.contract_version === 1 && v.scope === scope && v.state === 'historical_untrusted' &&
    v.requires_reverification === true && flags(v) && v.proposed_wording === null && v.approved_final_text === null &&
    Number.isInteger(v.revision) && v.revision >= 0 && v.revision <= 20 && Array.isArray(v.entries) && v.entries.length === v.revision &&
    v.entries.every((e, i) => e.contract_version === 1 && e.scope === scope && e.draft_id === draftId &&
      id(e.record_id) && id(e.actor_id) && e.revision === i + 1 && validApplyRequest(e.request) && e.request.expected_revision === i &&
      isSha256(e.receipt_sha256) && isSha256(e.intent_sha256) && id(e.result?.dataset_id) && id(e.result?.version_no) &&
      isSha256(e.result?.dataset_sha256) && isSha256(e.result?.preflight_fingerprint));
}
export function buildApplyRequest(requestId, ledger, draftId, preflight, targets, choice, freshness, reviewed, reason) {
  const o = choice?.observation;
  const target = targets?.targets?.find(t => t.goods_item_number === o?.target_goods_item_number);
  if (!uuid(requestId) || !validateApplyLedger(ledger, draftId) || ledger.revision >= 20 ||
      !validateEditorialTargets(targets, preflight) || choice?.draft_id !== draftId || choice?.record_id !== preflight.record_id ||
      !validateChoiceFreshness(freshness, choice.receipt_sha256) || freshness.state !== 'current_editorial_candidate_requires_review' ||
      !target || o.dataset_id !== preflight.dataset_id || o.dataset_sha256 !== preflight.dataset_sha256 ||
      o.preflight_fingerprint !== preflight.fingerprint || o.target_sha256 !== target.target_sha256 ||
      typeof target.description !== 'string' || target.description === freshness.proposed_wording || reviewed !== true || !safe(reason))
    throw new Error('description_apply_review_required');
  const result = { contract_version: 1, request_id: requestId, expected_revision: ledger.revision,
    expected_choice_receipt_sha256: choice.receipt_sha256, expected_composition_sha256: o.composition_result_sha256,
    expected_dataset_id: preflight.dataset_id, expected_dataset_sha256: preflight.dataset_sha256,
    expected_preflight_fingerprint: preflight.fingerprint, target_goods_item_number: o.target_goods_item_number,
    expected_target_sha256: target.target_sha256, reviewed_overwrite: true, reason };
  if (!validApplyRequest(result)) throw new Error('invalid_apply_request');
  return result;
}
export function validateApplyAck(v, pending) {
  return v && validApplyRequest(pending?.payload) && exactJson(v.request, pending.payload) &&
    v.contract_version === 1 && v.scope === scope && v.state === 'historical_apply_acknowledgement_only' &&
    v.record_id === pending.recordId && v.source_dataset_id === pending.payload.expected_dataset_id &&
    v.revision === pending.payload.expected_revision + 1 && isSha256(v.receipt_sha256) &&
    id(v.dataset_id) && id(v.version_no) && isSha256(v.dataset_sha256) && isSha256(v.preflight_fingerprint) &&
    typeof v.changed === 'boolean' && typeof v.replayed === 'boolean' && v.changed !== v.replayed &&
    v.template_review_required === true && v.proposed_wording === null && v.approved_final_text === null && flags(v);
}
export function findPendingApply(ledger, pending) {
  return ledger.entries.find(e => e.record_id === pending.recordId && exactJson(e.request, pending.payload));
}
export function definiteApplyRejection(error) {
  // A later rejection never resolves an earlier ambiguous attempt.
  return [400, 401, 403, 404, 422].includes(error?.status) || error?.status === 409;
}
