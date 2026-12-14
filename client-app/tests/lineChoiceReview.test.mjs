import test from 'node:test';
import assert from 'node:assert/strict';
import {lineChoicePayload, validLineChoiceState} from '../src/lineChoiceReview.js';
const uuid = '46ec5439-ef60-46c6-a805-e07d06648265';
function input() { return {candidateId: 'a'.repeat(64), observationId: 'b'.repeat(64), fingerprint: 'c'.repeat(64),
  revision: 0, notation: 'decimal_comma', reason: ' Sutikrinta su langeliu B2 ', reviewed: true}; }
test('explicit reviewed notation produces one source-bound choice without a supplied numeric value', () => {
  const value = input(), before = structuredClone(value), payload = lineChoicePayload(value, uuid);
  assert.deepEqual(payload, {request_id: uuid, expected_revision: 0,
    expected_line_evidence_fingerprint: value.fingerprint, reviewed_values: true,
    selections: [{candidate_id: value.candidateId, observation_id: value.observationId,
      notation: 'decimal_comma', reason: 'Sutikrinta su langeliu B2'}]});
  assert.equal('decimal_value' in payload.selections[0], false);
  assert.deepEqual(value, before);
  assert.deepEqual(lineChoicePayload(value, uuid), payload);
});
test('no implicit review, invented notation, invalid version or malformed text can build a choice', () => {
  const changes = [v => {v.reviewed = 1;}, v => {v.reviewed = false;}, v => {v.revision = -1;},
    v => {v.revision = 1.5;}, v => {v.notation = 'thousands';}, v => {v.candidateId = ['a'.repeat(64)];},
    v => {v.observationId = 'old';}, v => {v.reason = ' ';}, v => {v.reason = 'A\nB';},
    v => {v.reason = '\ud800bad';}, v => {v.reason = 'a'.repeat(1001);}];
  for (const change of changes) {const value = input(); change(value); assert.throws(() => lineChoicePayload(value, uuid));}
  assert.throws(() => lineChoicePayload(input(), 'bad'));
});
function journal() {return {revision: 1, line_evidence_fingerprint: 'c'.repeat(64), requires_review: true,
  ready_for_submission: false, handoff_available: false, entries: [{state: 'current', receipt: {choices: [
    {field: 'quantity', raw_value: '1,25', decimal_value: '1.25', notation: 'decimal_comma',
      reason: 'Originalas B2', column: 2, coordinate: 'B2', source: {document_id: 1}}]}}]};}
test('journal freshness is separate from declaration readiness and malformed receipts fail closed', () => {
  const value = journal(); assert.equal(validLineChoiceState(value, 'c'.repeat(64)), true);
  value.entries[0].state = 'stale'; assert.equal(validLineChoiceState(value, 'c'.repeat(64)), true);
  assert.equal(validLineChoiceState(value, 'd'.repeat(64)), false);
  value.ready_for_submission = true; assert.equal(validLineChoiceState(value, 'c'.repeat(64)), false);
  value.ready_for_submission = false; value.entries[0].receipt.choices[0].raw_value = {};
  assert.equal(validLineChoiceState(value, 'c'.repeat(64)), false);
});
