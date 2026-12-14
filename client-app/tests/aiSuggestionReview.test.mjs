import test from 'node:test';
import assert from 'node:assert/strict';
import {canApplyAiSuggestions, createAiApplyPayload, validAiSuggestions} from '../src/aiSuggestionReview.js';

function suggestion() {
  return {draft_id: 7, context_fingerprint: 'a'.repeat(64), requires_review: true,
    ready_for_submission: false, handoff_available: false,
    suggested_summary_patch: {invoice: {currency: 'EUR'}},
    suggested_doc_code_overrides: [], notes: 'Sintetinis pasiūlymas.', warnings: ['source_review_required']};
}

test('only explicit review creates an isolated payload with the original source fingerprint', () => {
  const value = suggestion(), before = structuredClone(value);
  assert.equal(validAiSuggestions(value, 7), true);
  for (const reviewed of [false, undefined, null, 0, 1, 'true', [], {}]) {
    assert.equal(canApplyAiSuggestions(value, 7, reviewed), false);
    assert.throws(() => createAiApplyPayload(value, 7, reviewed), /ai_review_required/);
  }
  const payload = createAiApplyPayload(value, 7, true);
  assert.deepEqual(payload, {apply: {summary_patch: value.suggested_summary_patch},
    expected_context_fingerprint: value.context_fingerprint, reviewed: true});
  payload.apply.summary_patch.invoice.currency = 'USD';
  assert.deepEqual(value, before);
});

test('foreign or old unbound proposals cannot be applied', () => {
  const value = suggestion();
  assert.equal(validAiSuggestions(value, 8), false);
  assert.throws(() => createAiApplyPayload(value, 8, true));
  delete value.context_fingerprint;
  assert.equal(validAiSuggestions(value, 7), false);
  assert.throws(() => createAiApplyPayload(value, 7, true));
});

test('empty valid proposal remains displayable but has nothing to Apply', () => {
  const value = {...suggestion(), suggested_summary_patch: {}};
  assert.equal(validAiSuggestions(value, 7), true);
  assert.equal(canApplyAiSuggestions(value, 7, true), false);
  assert.throws(() => createAiApplyPayload(value, 7, true));
});

const changes = [
  value => {value.ready_for_submission = true;},
  value => {value.handoff_available = true;},
  value => {value.requires_review = false;},
  value => {value.context_fingerprint = ['a'.repeat(64)];},
  value => {value.suggested_doc_code_overrides = [{code: 'N380'}];},
  value => {value.suggested_summary_patch = {parties: {name: 'invented'}};},
  value => {value.suggested_summary_patch = {invoice: {procedure: '10'}};},
  value => {value.suggested_summary_patch = {invoice: {currency: {toString: 'x'}}};},
  value => {value.suggested_summary_patch = {invoice: {currency: null}};},
  value => {value.suggested_summary_patch = {invoice: {currency: ' '}};},
  value => {value.suggested_summary_patch = {invoice: {currency: 'EUR\n'}};},
  value => {value.warnings = [{toString: 'x'}];},
  value => {value.notes = {};},
];

test('unsafe types, invented fields and readiness claims fail before request construction', () => {
  for (const mutate of changes) {
    const value = suggestion(); mutate(value);
    assert.equal(validAiSuggestions(value, 7), false);
    assert.equal(canApplyAiSuggestions(value, 7, true), false);
    assert.throws(() => createAiApplyPayload(value, 7, true), /ai_review_required/);
  }
});
