import test from 'node:test';
import assert from 'node:assert/strict';
import { buildFinalRequest, checkFinalAuthority, checkFinalAcknowledgement, findFinalAcknowledgement,
  retainFinalPending, validFinalActor } from '../src/finalAuthorityReview.js';

const id = i => `123e4567-e89b-42d3-a456-${String(i).padStart(12, '0')}`;
const hash = c => c.repeat(64);
const scope = { draftId: 1, clientId: 1, me: { id: 1, client_id: 1, is_active: true, email: 'test@example.invalid', role_name: 'admin' } };
const copy = v => structuredClone(v);
function projection() {
  return {contract_version: '1', scope: 'final_preparation_prerequisites', state: 'read_only_approval_prerequisites',
    draft_id: 1, record_id: 11, dataset_id: 12, binding_fingerprint: hash('a'), report_fingerprint: hash('b'),
    report_sha256: hash('c'), assessment_ledger_revision: 0, assessment_ledger_sha256: hash('d'),
    counts: { total: 0, registered_positive: 0, failed: 0, unresolved: 0, unassessed: 0 }, gaps: [],
    hard_blockers: ['business_rule_coverage_incomplete'],
    prerequisites: ['authoritative_obligation_inventory_required', 'case_applicability_review_required'],
    can_approve: false, approved: false, complete: false, business_rules_checked: false,
    ready_for_submission: false, handoff: false, handoff_available: false, fingerprint: hash('e')};
}
function state() {
  return {scope: 'case_named_final_preparation_authority', capability: 'preparation.final_approve', draft_id: 1, client_id: 1,
    enabled: true, revision: 0, active_for_actor: false, grant_revision: null, can_record_request: false,
    approval_prerequisites: projection(), projection_issue: null, events: [], affirmative_writer_available: false,
    can_approve: false, approved: false, business_rules_checked: false, ready_for_submission: false, handoff: false, handoff_available: false};
}
function receipt(kind, revision, extra = {}) {
  const request = kind === 'approval_blocked'
    ? {request_id: id(revision), expected_revision: revision-1, reason: 'Reviewed synthetic version', record_id: 11,
      dataset_id: 12, expected_grant_revision: 1, expected_binding_fingerprint: hash('a'),
      expected_report_fingerprint: hash('b'), expected_prerequisites_fingerprint: hash('e'), reviewed_current_version: true}
    : {request_id: id(revision), expected_revision: revision-1, reason: 'Explicit synthetic decision', target_user_id: 1};
  return {version: 1, kind, draft_id: 1, client_id: 1, revision, request_id: id(revision), actor_id: 1, target_user_id: 1,
    recorded_at: '2026-10-21T01:00:00+00:00', intent_sha256: hash('f'), request,
    ...(kind === 'approval_blocked' ? {outcome: 'blocked', approved: false, grant_revision: 1,
      prerequisites_fingerprint: hash('e'), record_id: 11, dataset_id: 12, binding_fingerprint: hash('a'),
      report_fingerprint: hash('b'), blockers: [...projection().hard_blockers, ...projection().prerequisites, 'affirmative_final_approval_writer_unavailable']} : {}), ...extra};
}
function granted() {
  return {...state(), revision: 1, grant_revision: 1, active_for_actor: true, can_record_request: true,
    events: [{receipt: receipt('grant', 1), historical_request_current: false, approved: false}]};
}

test('OFF and current grant are explicit; opening/read validation never creates a request', () => {
  const off = {...state(), enabled: false, approval_prerequisites: null, projection_issue: 'final_authority_disabled'};
  assert.equal(checkFinalAuthority(off, scope), off);
  assert.throws(() => buildFinalRequest('grant', off, scope, 'Reason', true, id(1)));
  const value = state(); const before = copy(value);
  checkFinalAuthority(value, scope); assert.deepEqual(value, before);
  const request = buildFinalRequest('grant', value, scope, 'Reason', true, id(1));
  assert.equal(request.target_user_id, scope.me.id);
  assert.throws(() => buildFinalRequest('grant', value, scope, 'Reason', false, id(1)));
});
test('named grant and actor/tenant limits reject inconsistent API claims', () => {
  for (const delta of [{active_for_actor: true}, {approved: true}, {extra: true}, {revision: true}, {client_id: 2}])
    assert.throws(() => checkFinalAuthority({...state(), ...delta}, scope));
  assert.equal(validFinalActor({...scope.me, is_active: false}, 1), false);
  assert.equal(validFinalActor({...scope.me, role_name: 'viewer'}, 1), false);
  assert.equal(validFinalActor(scope.me, 2), false);
  assert.throws(() => buildFinalRequest('grant', state(), {...scope, me: {...scope.me, role_name: 'manager'}}, 'Reason', true, id(1)));
});
test('version request binds current dataset/grant and never contains approval override', () => {
  const s = granted(); checkFinalAuthority(s, scope);
  const request = buildFinalRequest('approval_blocked', s, scope, 'Version checked', true, id(2));
  assert.equal(request.expected_grant_revision, 1);
  assert.equal(request.expected_prerequisites_fingerprint, s.approval_prerequisites.fingerprint);
  assert.equal(Object.hasOwn(request, 'approved'), false);
  assert.throws(() => buildFinalRequest('grant', s, scope, 'Reason', true, id(2)));
});
test('stale projection and revoked authority cannot enable a new review', () => {
  const s = {...granted(), approval_prerequisites: null, projection_issue: 'final_review_not_current', can_record_request: false};
  checkFinalAuthority(s, scope);
  assert.throws(() => buildFinalRequest('approval_blocked', s, scope, 'Reason', true, id(2)));
  const revoked = {...granted(), revision: 2, grant_revision: 2, active_for_actor: false, can_record_request: false,
    events: [...granted().events, {receipt: receipt('revoke', 2), historical_request_current: false, approved: false}]};
  checkFinalAuthority(revoked, scope);
  assert.throws(() => buildFinalRequest('approval_blocked', revoked, scope, 'Reason', true, id(3)));
});
test('receipt chain rejects duplicate IDs, false currentness and wrong subject', () => {
  const s = {...granted(), revision: 2, events: [...granted().events, {receipt: receipt('approval_blocked', 2), historical_request_current: true, approved: false}]};
  checkFinalAuthority(s, scope);
  for (const edit of [v => v.events[1].historical_request_current = false,
    v => v.events[1].receipt.client_id = 2, v => v.events[1].receipt.request_id = id(1),
    v => v.events[1].receipt.dataset_id = 99, v => v.events[1].receipt.blockers = ['affirmative_final_approval_writer_unavailable']]) {
    const value = copy(s); edit(value); assert.throws(() => checkFinalAuthority(value, scope));
  }
});
test('HTTP200 must contain exact matching blocked receipt; malformed/positive success rejected', () => {
  const r = receipt('approval_blocked', 2), pending = {kind: 'approval_blocked', payload: r.request};
  const value = {receipt: r, replayed: false, changed: true, historical_acknowledgement: false,
    approved: false, ready_for_submission: false, handoff: false};
  assert.equal(checkFinalAcknowledgement(value, pending, scope), r);
  for (const edit of [v => v.approved = true, v => v.receipt.request.reason = 'Changed body',
    v => v.receipt.actor_id = 2, v => v.receipt.kind = 'grant', v => v.historical_acknowledgement = true,
    v => v.extra = true]) {
    const changed = copy(value); edit(changed); assert.throws(() => checkFinalAcknowledgement(changed, pending, scope));
  }
});
test('unknown completion retains original UUID/body even after later409/403', () => {
  const pending = {kind: 'grant', payload: receipt('grant', 1).request, uncertain: false};
  assert.equal(retainFinalPending(pending, {status: 409}), false);
  assert.equal(retainFinalPending(pending, {status: 500}), true);
  const unknown = {...pending, uncertain: true}; const original = copy(unknown.payload);
  for (const error of [{status: 409}, {status: 403}, {status: 422}, new Error('bad acknowledgement')])
    assert.equal(retainFinalPending(unknown, error), true);
  assert.deepEqual(unknown.payload, original);
});
test('history can acknowledge old request after revoke without granting currentness', () => {
  const requestReceipt = receipt('approval_blocked', 2);
  const s = {...granted(), revision: 3, grant_revision: 3, active_for_actor: false, can_record_request: false,
    events: [...granted().events, {receipt: requestReceipt, historical_request_current: false, approved: false},
      {receipt: receipt('revoke', 3), historical_request_current: false, approved: false}]};
  const waiting = {kind: 'approval_blocked', payload: requestReceipt.request, uncertain: true};
  assert.equal(findFinalAcknowledgement(s, waiting, scope), requestReceipt);
  assert.equal(s.active_for_actor, false);
  assert.equal(s.events[1].historical_request_current, false);
  assert.throws(() => findFinalAcknowledgement(s, {...waiting, payload: {...waiting.payload, reason: 'Different intent'}}, scope));
});
test('incomplete projection counts and injected control flags fail closed', () => {
  for (const edit of [v => v.approval_prerequisites.complete = true, v => v.approval_prerequisites.counts.failed = 1,
    v => v.approval_prerequisites.prerequisites = [], v => v.events = null, v => v.approval_prerequisites.extra = 1]) {
    const s = state(); edit(s); assert.throws(() => checkFinalAuthority(s, scope));
  }
});
