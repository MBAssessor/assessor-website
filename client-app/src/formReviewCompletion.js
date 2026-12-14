import { exactJson, isSha256 } from './descriptionReview.js';

export const formReviewScope = 'local_saved_form_review_completion';
const id = x => Number.isSafeInteger(x) && x > 0;
const uuid = x => typeof x === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(x);
const reason = x => typeof x === 'string' && x === x.trim() && Array.from(x).length >= 3 &&
  Array.from(x).length <= 500 && !/[\u0000\uD800-\uDFFF]/u.test(x);
const flags = v => v && ['business_rules_checked', 'ready_for_submission', 'handoff_available'].every(k => v[k] === false) &&
  !['approved', 'handoff'].some(k => v[k] === true);
const proofKeys = ['request_id', 'intent_sha256', 'draft_id', 'source_dataset_id', 'source_dataset_sha256',
  'source_version_no', 'source_context', 'questions_sha256', 'preflight_fingerprint', 'catalog_sha256',
  'dependencies_sha256', 'context_fingerprint', 'reviewed_by', 'reviewed_at', 'reason'];
const receiptKeys = [...proofKeys, 'scope', 'client_id', 'record_id', 'result_dataset_id', 'result_version_no', 'result_dataset_sha256'];
function validReceipt(r, draftId, recordId) {
  return r && exactJson(Object.keys(r).sort(), [...receiptKeys].sort()) && r.scope === formReviewScope &&
    r.draft_id === draftId && r.record_id === recordId && id(r.client_id) && id(r.reviewed_by) && uuid(r.request_id) &&
    ['source_dataset_id', 'source_version_no', 'result_dataset_id', 'result_version_no'].every(k => id(r[k])) &&
    r.result_dataset_id > r.source_dataset_id && r.result_version_no === r.source_version_no + 1 &&
    ['intent_sha256', 'source_dataset_sha256', 'result_dataset_sha256', 'source_context', 'questions_sha256',
      'preflight_fingerprint', 'catalog_sha256', 'dependencies_sha256', 'context_fingerprint'].every(k => isSha256(r[k])) &&
    reason(r.reason) && typeof r.reviewed_at === 'string' && Number.isFinite(Date.parse(r.reviewed_at));
}
export const completionBlockers = {
  form_not_editable: 'Šios versijos redaguoti nebegalima.',
  form_record_closed: 'Byla archyvuota, uždaryta arba jau turi muitinės numerį.',
  canonical_form_issues: 'Formoje yra neištaisytų klaidų arba trūkstamų privalomų duomenų.',
  goods_projection_mismatch: 'Formos ir bendro prekių sąrašo duomenys nesutampa.',
  goods_projection_source_changed: 'Reikia patikrinti ir atnaujinti bendrą prekių sąrašą.',
  dataset_validation_failed: 'Bendra duomenų patikra nepraeita.',
  initial_sources_require_review: 'Pradinių duomenų šaltinių peržiūra neaktuali.',
  attachment_presence_requires_review: 'Priedų nuorodas reikia sutikrinti su dokumentais.',
  mass_sources_require_review: 'Masių duomenų kilmę reikia peržiūrėti.',
  unanswered_or_stale_questions: 'Yra neatsakytų, neperžiūrėtų ar pasenusių klausimų.'
};
export function validCompletionState(v, draftId, preflight) {
  const stateKeys = ['scope', 'enabled', 'draft_id', 'client_id', 'record_id', 'dataset_id', 'dataset_sha256',
    'preflight_fingerprint', 'context_fingerprint', 'blockers', 'can_complete', 'form_review_completed',
    'receipt', 'replayed', 'history', 'remaining_preparation_blockers', 'business_rules_checked', 'ready_for_submission', 'handoff_available'];
  if (!v || !flags(v) || !exactJson(Object.keys(v).sort(), stateKeys.sort()) || v.scope !== formReviewScope || v.draft_id !== draftId || !id(v.client_id) || v.record_id !== preflight.record_id ||
      v.dataset_id !== preflight.dataset_id || v.dataset_sha256 !== preflight.dataset_sha256 ||
      v.preflight_fingerprint !== preflight.fingerprint || !isSha256(v.context_fingerprint) ||
      typeof v.enabled !== 'boolean' || typeof v.can_complete !== 'boolean' || typeof v.form_review_completed !== 'boolean' ||
      v.receipt !== null || v.replayed !== false || !Array.isArray(v.blockers) ||
      v.blockers.some(b => !Object.hasOwn(completionBlockers, b)) || new Set(v.blockers).size !== v.blockers.length ||
      !Array.isArray(v.remaining_preparation_blockers) || v.remaining_preparation_blockers.some(b => typeof b !== 'string') ||
      !Array.isArray(v.history) || v.history.length > 100 || v.history.some(e =>
        !e || !exactJson(Object.keys(e).sort(), ['current', 'receipt', 'sha256']) || !isSha256(e.sha256) ||
        typeof e.current !== 'boolean' || !validReceipt(e.receipt, draftId, preflight.record_id) || e.receipt.client_id !== v.client_id)) return false;
  const current = v.history.filter(e => e.current);
  return new Set(v.history.map(e => e.receipt.request_id)).size === v.history.length &&
    (v.can_complete ? v.enabled && !v.blockers.length && !v.form_review_completed : true) &&
    (v.form_review_completed ? current.length === 1 && current[0].receipt.result_dataset_id === v.dataset_id &&
      current[0].receipt.result_dataset_sha256 === v.dataset_sha256 && v.blockers.every(b => b === 'form_not_editable') : current.length === 0);
}
export function buildCompletionRequest(requestId, state, draftId, preflight, reviewed, explanation) {
  if (!uuid(requestId) || !validCompletionState(state, draftId, preflight) || !state.can_complete ||
      reviewed !== true || !reason(explanation.trim())) throw new Error('form_review_required');
  return { request_id: requestId, expected_dataset_id: state.dataset_id, expected_dataset_sha256: state.dataset_sha256,
    expected_preflight_fingerprint: state.preflight_fingerprint, expected_context_fingerprint: state.context_fingerprint,
    reviewed_snapshot: true, reason: explanation.trim() };
}
export function validCompletionAck(v, pending) {
  const r = v?.receipt, p = pending?.payload;
  return flags(v) && exactJson(Object.keys(v).sort(), ['business_rules_checked', 'handoff_available', 'ready_for_submission', 'receipt', 'replayed', 'scope']) &&
    v.scope === formReviewScope && typeof v.replayed === 'boolean' && p &&
    validReceipt(r, pending.draftId, pending.recordId) && r.request_id === p.request_id &&
    r.reviewed_by === pending.actorId && r.client_id === pending.clientId &&
    r.source_dataset_id === p.expected_dataset_id && r.source_dataset_sha256 === p.expected_dataset_sha256 &&
    r.preflight_fingerprint === p.expected_preflight_fingerprint && r.context_fingerprint === p.expected_context_fingerprint && r.reason === p.reason;
}
