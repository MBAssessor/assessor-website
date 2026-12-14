import test from 'node:test';
import assert from 'node:assert/strict';
import { buildCompletionRequest, validCompletionState, validCompletionAck, formReviewScope } from '../src/formReviewCompletion.js';
import { definiteApplyRejection } from '../src/descriptionApply.js';
const sha = 'a'.repeat(64), other = 'b'.repeat(64), uuid = '11111111-1111-4111-8111-111111111111';
const preflight = { record_id: 2, dataset_id: 3, dataset_sha256: sha, fingerprint: other };
function state() { return { scope: formReviewScope, enabled: true, draft_id: 1, client_id: 4, record_id: 2,
  dataset_id: 3, dataset_sha256: sha, preflight_fingerprint: other, context_fingerprint: sha,
  blockers: [], can_complete: true, form_review_completed: false, receipt: null, replayed: false, history: [],
  remaining_preparation_blockers: ['business_rule_coverage_incomplete'], business_rules_checked: false,
  ready_for_submission: false, handoff_available: false }; }
function pending() { return { draftId: 1, recordId: 2, actorId: 7, clientId: 4,
  payload: buildCompletionRequest(uuid, state(), 1, preflight, true, 'Reviewed synthetic known values') }; }
function ack() { return { scope: formReviewScope, replayed: false, business_rules_checked: false,
  ready_for_submission: false, handoff_available: false, receipt: { request_id: uuid, intent_sha256: sha,
    draft_id: 1, source_dataset_id: 3, source_dataset_sha256: sha, source_version_no: 2, source_context: sha,
    questions_sha256: sha, preflight_fingerprint: other, catalog_sha256: sha, dependencies_sha256: sha,
    context_fingerprint: sha, reviewed_by: 7, reviewed_at: '2026-10-21T12:00:00+00:00', reason: pending().payload.reason,
    scope: formReviewScope, client_id: 4, record_id: 2, result_dataset_id: 4, result_version_no: 3, result_dataset_sha256: other } }; }
test('separate consent and reason are mandatory; version identity comes from checked state', () => {
  assert(validCompletionState(state(), 1, preflight));
  assert.equal(pending().payload.expected_dataset_id, 3);
  for (const reviewed of [false, 1, 'true']) assert.throws(() => buildCompletionRequest(uuid, state(), 1, preflight, reviewed, 'Reason'));
  for (const reason of [' ', 'aa', 'bad\0text', 'x'.repeat(501)])
    assert.throws(() => buildCompletionRequest(uuid, state(), 1, preflight, true, reason));
});
test('every error and unanswered-question blocker denies a new request', () => {
  for (const blocker of ['canonical_form_issues', 'unanswered_or_stale_questions', 'goods_projection_mismatch', 'form_record_closed']) {
    const blocked = { ...state(), blockers: [blocker], can_complete: false };
    assert(validCompletionState(blocked, 1, preflight));
    assert.throws(() => buildCompletionRequest(uuid, blocked, 1, preflight, true, 'Reason'));
    assert(!validCompletionState({ ...blocked, can_complete: true }, 1, preflight));
  }
});
test('disabled action and stale dataset or fingerprint cannot become completion', () => {
  assert(!validCompletionState({ ...state(), enabled: false }, 1, preflight));
  for (const change of [{ dataset_id: 6 }, { dataset_sha256: other }, { preflight_fingerprint: sha }, { draft_id: 5 }])
    assert(!validCompletionState({ ...state(), ...change }, 1, preflight));
  const off = { ...state(), enabled: false, can_complete: false };
  assert(validCompletionState(off, 1, preflight));
  assert.throws(() => buildCompletionRequest(uuid, off, 1, preflight, true, 'Reason'));
});
test('business approval flags or unknown response shapes are rejected', () => {
  for (const key of ['ready_for_submission', 'handoff_available', 'business_rules_checked', 'approved']) {
    assert(!validCompletionState({ ...state(), [key]: true }, 1, preflight));
    assert(!validCompletionAck({ ...ack(), [key]: true }, pending()));
  }
  assert(!validCompletionState({ ...state(), blockers: ['unknown_control'] }, 1, preflight));
});
test('acknowledgement and historical retry must match exact actor, scope, version, reason and request', () => {
  assert(validCompletionAck(ack(), pending()));
  assert(validCompletionAck({ ...ack(), replayed: true }, pending()));
  for (const change of [{ reviewed_by: 8 }, { client_id: 9 }, { record_id: 8 }, { source_dataset_id: 9 },
    { source_dataset_sha256: other }, { context_fingerprint: other }, { preflight_fingerprint: sha },
    { request_id: '22222222-2222-4222-8222-222222222222' }, { reason: 'Different reason' }, { result_version_no: 2 }])
    assert(!validCompletionAck({ ...ack(), receipt: { ...ack().receipt, ...change } }, pending()));
});
test('completion history must bind the current output and cannot assert two current receipts', () => {
  const done = { ...state(), dataset_id: 4, dataset_sha256: other, can_complete: false, form_review_completed: true,
    history: [{ receipt: ack().receipt, sha256: sha, current: true }] };
  const pf = { ...preflight, dataset_id: 4, dataset_sha256: other };
  assert(validCompletionState(done, 1, pf));
  assert(!validCompletionState({ ...done, dataset_sha256: sha }, 1, { ...pf, dataset_sha256: sha }));
  assert(!validCompletionState({ ...done, history: [...done.history, ...done.history] }, 1, pf));
});
test('only an initial definite rejection can discard the pending intent', () => {
  assert(definiteApplyRejection({ status: 409 }));
  for (const error of [{ status: 500 }, { status: 503 }, new Error('network')]) assert(!definiteApplyRejection(error));
});
