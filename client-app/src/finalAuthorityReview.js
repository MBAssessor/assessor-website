// A receipt acknowledges a request; no supported response can approve a declaration.
const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const keys = (v, expected) => object(v) && Object.keys(v).length === expected.length && expected.every(k => Object.hasOwn(v, k));
const positive = v => Number.isSafeInteger(v) && v > 0;
const revision = v => Number.isSafeInteger(v) && v >= 0 && v <= 500;
const sha = v => typeof v === 'string' && /^[a-f0-9]{64}$/.test(v);
const uuid = v => typeof v === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(v);
const text = (v, min = 3, max = 1000) => typeof v === 'string' && [...v].length <= max && v.trim().length >= min && !/[\p{C}\u2028\u2029]/u.test(v);
const codes = (v, max) => Array.isArray(v) && v.length <= max && v.every(c => typeof c === 'string' && /^[a-z][a-z0-9_]{0,99}$/.test(c)) && new Set(v).size === v.length;
const equal = (a, b) => JSON.stringify(canonical(a)) === JSON.stringify(canonical(b));
function canonical(v) {
  if (Array.isArray(v)) return v.map(canonical);
  return object(v) ? Object.fromEntries(Object.keys(v).sort().map(k => [k, canonical(v[k])])) : v;
}
export const finalRequestPath = kind => kind === 'approval_blocked' ? 'final_approval_requests' : `final_authority/${kind}`;
export function validFinalActor(me, clientId) {
  return object(me) && positive(me.id) && positive(clientId) && me.client_id === clientId && me.is_active === true &&
    ['admin', 'manager'].includes(me.role_name) && text(me.email, 3, 320);
}
const baseRequest = ['request_id', 'expected_revision', 'reason'];
const bindingRequest = ['record_id', 'dataset_id', 'expected_grant_revision', 'expected_binding_fingerprint',
  'expected_report_fingerprint', 'expected_prerequisites_fingerprint', 'reviewed_current_version'];
export function validFinalRequest(kind, v) {
  if (!['grant', 'revoke', 'approval_blocked'].includes(kind) ||
      !keys(v, [...baseRequest, ...(kind === 'approval_blocked' ? bindingRequest : ['target_user_id'])]) ||
      !uuid(v.request_id) || !revision(v.expected_revision) || !text(v.reason)) return false;
  if (kind !== 'approval_blocked') return positive(v.target_user_id);
  return positive(v.record_id) && positive(v.dataset_id) && positive(v.expected_grant_revision) && revision(v.expected_grant_revision) &&
    ['expected_binding_fingerprint', 'expected_report_fingerprint', 'expected_prerequisites_fingerprint'].every(k => sha(v[k])) && v.reviewed_current_version === true;
}
const receiptBase = ['version', 'kind', 'draft_id', 'client_id', 'revision', 'request_id', 'actor_id',
  'target_user_id', 'recorded_at', 'intent_sha256', 'request'];
const receiptReview = ['outcome', 'approved', 'grant_revision', 'prerequisites_fingerprint', 'record_id',
  'dataset_id', 'binding_fingerprint', 'report_fingerprint', 'blockers'];
function validReceipt(v, scope) {
  if (!object(v) || !keys(v, [...receiptBase, ...(v.kind === 'approval_blocked' ? receiptReview : [])]) ||
      v.version !== 1 || v.draft_id !== scope.draftId || v.client_id !== scope.clientId ||
      !positive(v.actor_id) || !positive(v.target_user_id) || !positive(v.revision) || !revision(v.revision) ||
      !uuid(v.request_id) || !sha(v.intent_sha256) || !validFinalRequest(v.kind, v.request) ||
      v.request.request_id !== v.request_id || v.request.expected_revision !== v.revision - 1 ||
      typeof v.recorded_at !== 'string' || !/T.*(?:\+00:00|Z)$/.test(v.recorded_at) || !Number.isFinite(Date.parse(v.recorded_at))) return false;
  if (v.kind !== 'approval_blocked') return v.target_user_id === v.request.target_user_id;
  return v.target_user_id === v.actor_id && v.outcome === 'blocked' && v.approved === false &&
    v.grant_revision === v.request.expected_grant_revision &&
    ['record_id', 'dataset_id'].every(k => v[k] === v.request[k]) &&
    v.binding_fingerprint === v.request.expected_binding_fingerprint &&
    v.report_fingerprint === v.request.expected_report_fingerprint &&
    v.prerequisites_fingerprint === v.request.expected_prerequisites_fingerprint && codes(v.blockers, 103) &&
    v.blockers.includes('affirmative_final_approval_writer_unavailable');
}
const projectionKeys = ['contract_version', 'scope', 'state', 'draft_id', 'record_id', 'dataset_id',
  'binding_fingerprint', 'report_fingerprint', 'report_sha256', 'assessment_ledger_revision', 'assessment_ledger_sha256',
  'counts', 'gaps', 'hard_blockers', 'prerequisites', 'can_approve', 'approved', 'complete', 'business_rules_checked',
  'ready_for_submission', 'handoff', 'handoff_available', 'fingerprint'];
function validProjection(v, scope) {
  const states = ['registered_positive', 'failed', 'unresolved', 'unassessed'];
  if (!keys(v, projectionKeys) || v.contract_version !== '1' || v.scope !== 'final_preparation_prerequisites' ||
      v.state !== 'read_only_approval_prerequisites' || v.draft_id !== scope.draftId || !positive(v.record_id) || !positive(v.dataset_id) ||
      ['binding_fingerprint', 'report_fingerprint', 'report_sha256', 'assessment_ledger_sha256', 'fingerprint'].some(k => !sha(v[k])) ||
      !Number.isSafeInteger(v.assessment_ledger_revision) || v.assessment_ledger_revision < 0 || v.assessment_ledger_revision > 1000 ||
      ['can_approve', 'approved', 'complete', 'business_rules_checked', 'ready_for_submission', 'handoff', 'handoff_available'].some(k => v[k] !== false) ||
      !codes(v.hard_blockers, 100) || !equal(v.prerequisites, ['authoritative_obligation_inventory_required', 'case_applicability_review_required']) ||
      !keys(v.counts, ['total', ...states]) || !Array.isArray(v.gaps) || v.gaps.length > 1000 ||
      v.counts.total !== v.gaps.length || states.some(k => !Number.isSafeInteger(v.counts[k]) || v.counts[k] < 0)) return false;
  const ids = new Set(), totals = Object.fromEntries(states.map(k => [k, 0]));
  for (const row of v.gaps) {
    if (!keys(row, ['gap_id', 'kind', 'assessment_state', 'request_id']) || !sha(row.gap_id) || ids.has(row.gap_id) ||
        !['pending_condition', 'classifier_unavailable'].includes(row.kind) || !states.includes(row.assessment_state) ||
        (row.assessment_state === 'unassessed' ? row.request_id !== null : !uuid(row.request_id))) return false;
    ids.add(row.gap_id); totals[row.assessment_state]++;
  }
  return states.every(k => totals[k] === v.counts[k]);
}
const stateKeys = ['scope', 'capability', 'draft_id', 'client_id', 'enabled', 'revision', 'active_for_actor',
  'grant_revision', 'can_record_request', 'approval_prerequisites', 'projection_issue', 'events', 'affirmative_writer_available',
  'can_approve', 'approved', 'business_rules_checked', 'ready_for_submission', 'handoff', 'handoff_available'];
export function checkFinalAuthority(v, scope) {
  const invalid = () => { throw Error('final_authority_response_invalid'); };
  if (!positive(scope.draftId) || !validFinalActor(scope.me, scope.clientId) || !keys(v, stateKeys) ||
      v.scope !== 'case_named_final_preparation_authority' || v.capability !== 'preparation.final_approve' ||
      v.draft_id !== scope.draftId || v.client_id !== scope.clientId || !revision(v.revision) ||
      ['enabled', 'active_for_actor', 'can_record_request'].some(k => typeof v[k] !== 'boolean') ||
      ['affirmative_writer_available', 'can_approve', 'approved', 'business_rules_checked', 'ready_for_submission', 'handoff', 'handoff_available'].some(k => v[k] !== false) ||
      !Array.isArray(v.events) || v.events.length !== v.revision) invalid();
  const grants = new Map(), requests = new Set();
  for (const [index, item] of v.events.entries()) {
    if (!keys(item, ['receipt', 'historical_request_current', 'approved']) || typeof item.historical_request_current !== 'boolean' || item.approved !== false ||
        !validReceipt(item.receipt, scope) || item.receipt.revision !== index + 1 || requests.has(item.receipt.request_id)) invalid();
    const r = item.receipt;
    if (r.kind === 'approval_blocked') {
      const grant = grants.get(r.actor_id);
      if (!grant || grant.kind !== 'grant' || grant.revision !== r.grant_revision) invalid();
    } else grants.set(r.target_user_id, r);
    requests.add(r.request_id);
  }
  const grant = grants.get(scope.me.id);
  const active = !!(v.enabled && v.revision < 500 && grant?.kind === 'grant');
  if (v.active_for_actor !== active || v.grant_revision !== (grant?.revision ?? null)) invalid();
  const p = v.approval_prerequisites;
  if (p === null ? !['final_review_not_current', 'final_authority_disabled'].includes(v.projection_issue) : !validProjection(p, scope) || v.projection_issue !== null) invalid();
  if (!v.enabled && (v.revision !== 0 || p !== null || v.projection_issue !== 'final_authority_disabled')) invalid();
  if (v.enabled && p === null && v.projection_issue !== 'final_review_not_current') invalid();
  if (v.can_record_request !== (active && p !== null)) invalid();
  for (const item of v.events) {
    const r = item.receipt;
    const current = !!(r.kind === 'approval_blocked' && p && r.target_user_id === scope.me.id && active &&
      r.grant_revision === grant.revision && r.prerequisites_fingerprint === p.fingerprint);
    if (item.historical_request_current !== current) invalid();
    if (current && (r.record_id !== p.record_id || r.dataset_id !== p.dataset_id ||
        r.binding_fingerprint !== p.binding_fingerprint || r.report_fingerprint !== p.report_fingerprint ||
        [...p.hard_blockers, ...p.prerequisites].some(code => !r.blockers.includes(code)))) invalid();
  }
  return v;
}
export function checkFinalAcknowledgement(v, pending, scope) {
  if (!keys(v, ['receipt', 'replayed', 'changed', 'historical_acknowledgement', 'approved', 'ready_for_submission', 'handoff']) ||
      ['replayed', 'changed', 'historical_acknowledgement'].some(k => typeof v[k] !== 'boolean') || v.replayed === v.changed ||
      v.historical_acknowledgement !== v.replayed || ['approved', 'ready_for_submission', 'handoff'].some(k => v[k] !== false) ||
      !validReceipt(v.receipt, scope) || v.receipt.actor_id !== scope.me.id || v.receipt.kind !== pending.kind ||
      !equal(v.receipt.request, pending.payload)) throw Error('final_authority_ack_mismatch');
  return v.receipt;
}
export function findFinalAcknowledgement(state, pending, scope) {
  checkFinalAuthority(state, scope);
  const item = state.events.find(e => e.receipt.request_id === pending.payload.request_id);
  if (!item) return null;
  if (item.receipt.actor_id !== scope.me.id || item.receipt.kind !== pending.kind || !equal(item.receipt.request, pending.payload))
    throw Error('final_authority_ack_mismatch');
  return item.receipt;
}
export function retainFinalPending(pending, error) {
  return !!pending && (pending.uncertain === true || ![401, 403, 404, 409, 422, 423].includes(error?.status));
}
export function buildFinalRequest(kind, state, scope, reason, reviewed, id) {
  checkFinalAuthority(state, scope);
  if (!state.enabled || state.revision >= 500 || reviewed !== true) throw Error('final_authority_action_unavailable');
  const payload = { request_id: id, expected_revision: state.revision, reason };
  if (kind === 'approval_blocked') {
    if (!state.can_record_request) throw Error('final_authority_action_unavailable');
    const p = state.approval_prerequisites;
    Object.assign(payload, {record_id: p.record_id, dataset_id: p.dataset_id, expected_grant_revision: state.grant_revision,
      expected_binding_fingerprint: p.binding_fingerprint, expected_report_fingerprint: p.report_fingerprint,
      expected_prerequisites_fingerprint: p.fingerprint, reviewed_current_version: true});
  } else {
    if (scope.me.role_name !== 'admin' || (kind === 'grant') === state.active_for_actor) throw Error('final_authority_action_unavailable');
    payload.target_user_id = scope.me.id; // Only the verified signed-in account; no guessed IDs.
  }
  if (!validFinalRequest(kind, payload)) throw Error('final_authority_request_invalid');
  return payload;
}
