import test from 'node:test';
import assert from 'node:assert/strict';
import { makeEditorialFixtures } from './descriptionEditorial.fixture.mjs';
import { validateLedger, validateTargets } from '../src/descriptionReview.js';
import {
  availableReviews, buildChoiceRequest, buildCompositionRequest, buildReviewSelection,
  canRetryPendingChoice, compareSlots, isDefiniteChoiceRejection, slotKey,
  validateChoiceFreshness, validateChoiceLedger, validateComposition,
  validateEditorialTargets, validateFactPolicy, validVerifiedLocation,
} from '../src/descriptionEditorial.js';

const clone = value => structuredClone(value);

test('synthetic saved target and explicit receipt selection preserve actual context', () => {
  const f = makeEditorialFixtures();
  assert.equal(validateLedger(f.ledger, f.draftId), true);
  assert.equal(validateTargets(f.targets, f.preflight), true);
  assert.equal(validateEditorialTargets(f.targets, f.preflight), true);
  assert.equal(validateEditorialTargets({ ...f.targets, targets: [{ ...f.targets.targets[0],
    description: { bad: true } }] }, f.preflight), false);
  assert.equal(availableReviews(f.ledger, 7, 1).length, 1);
  assert.deepEqual(buildReviewSelection(f.ledger, f.targets, f.draftId, 7, 1,
    [f.ledger.entries[0].receipt_sha256]), f.selection);
  assert.throws(() => buildReviewSelection(f.ledger, f.targets, f.draftId, 7, 1, []));
  assert.throws(() => buildReviewSelection(f.ledger, f.targets, f.draftId, 7, 1,
    [f.ledger.entries[0].receipt_sha256, f.ledger.entries[0].receipt_sha256]));
  assert.throws(() => buildReviewSelection(f.ledger, { ...f.targets, dataset_sha256: '0'.repeat(64) },
    f.draftId, 7, 1, [f.ledger.entries[0].receipt_sha256]));
});

test('facts and composition expose only current explicit candidate and no final text', () => {
  const f = makeEditorialFixtures();
  assert.equal(validateFactPolicy(f.facts, f.selection, f.draftId, 7), true);
  const choice = { [slotKey('name', null)]: f.facts.policy_report.candidates[0].fact_id };
  const reasons = { [slotKey('name', null)]: 'Explicit name selection' };
  const request = buildCompositionRequest(f.facts, f.selection, choice, reasons, {}, {});
  assert.deepEqual(request, f.compositionRequest);
  assert.throws(() => buildCompositionRequest(f.facts, f.selection, choice,
    { [slotKey('name', null)]: 'ab' }, {}, {}));
  assert.equal(validateComposition(f.composition, request, f.facts), true);
  assert.equal(f.composition.approved_final_text, null);
  assert.equal(f.composition.review_policy_preview.proposed_wording, null);
  const blocked = { ...f.composition, state: 'blocked', proposed_wording: null,
    blockers: ['review_selection_incomplete'] };
  assert.equal(validateComposition(blocked, request, f.facts), true);
  assert.equal(validateComposition({ ...blocked, proposed_wording: 'hidden inner text' }, request, f.facts), false);
  assert.equal(validateComposition({ ...f.composition, approved: true }, request, f.facts), false);
  const nestedBlocked = clone(f.composition);
  nestedBlocked.claim_composition.blockers = ['missing_name'];
  assert.equal(validateComposition(nestedBlocked, request, f.facts), false);
  const identityBlocked = clone(f.composition);
  identityBlocked.review_policy_preview.identity_conflicts = [{ kind: 'model_mismatch' }];
  assert.equal(validateComposition(identityBlocked, request,
    identityBlocked.review_policy_preview), false);
  identityBlocked.state = 'blocked';
  identityBlocked.proposed_wording = null;
  identityBlocked.blockers = ['identity_claims_require_review'];
  assert.equal(validateComposition(identityBlocked, request,
    identityBlocked.review_policy_preview), true);
  const omittedBlocked = clone(f.composition);
  omittedBlocked.review_policy_preview.review_bundle.unselected_matching_receipt_sha256s = ['0'.repeat(64)];
  assert.equal(validateComposition(omittedBlocked, request,
    omittedBlocked.review_policy_preview), false);
  omittedBlocked.state = 'blocked';
  omittedBlocked.proposed_wording = null;
  omittedBlocked.blockers = ['review_selection_incomplete'];
  assert.equal(validateComposition(omittedBlocked, request,
    omittedBlocked.review_policy_preview), true);
});

test('rendered nested provenance, property slots, policy reasons and names fail closed', () => {
  const f = makeEditorialFixtures();
  for (const mutation of [
    value => { value.policy_report.candidates[0].source.kind = {}; },
    value => { value.policy_report.candidates[0].policy_reasons = [{}]; },
    value => { value.policy_report.candidates[0].property = {}; },
    value => { value.fact_provenance[value.policy_report.candidates[0].fact_id].document_id = {}; },
    value => { value.fact_provenance[value.policy_report.candidates[0].fact_id].verified_content_location_observation = {}; },
    value => { value.fact_provenance[value.policy_report.candidates[0].fact_id].verified_content_location_observation.start = { toString: 'x', valueOf: 'x' }; },
    value => { value.fact_provenance[value.policy_report.candidates[0].fact_id].verified_content_location_observation.start = -1; },
    value => { value.fact_provenance[value.policy_report.candidates[0].fact_id].verified_content_location_observation.end = 100001; },
    value => { value.policy_report.properties.push(clone(value.policy_report.properties[0])); },
    value => { value.policy_report.properties[0].candidate_fact_ids = ['0'.repeat(64)]; },
    value => { value.policy_report.properties[0].candidate_fact_ids.push(value.policy_report.properties[0].candidate_fact_ids[0]); },
  ]) {
    const value = clone(f.facts); mutation(value);
    assert.equal(validateFactPolicy(value, f.selection, f.draftId, 7), false);
  }
  const badName = clone(f.composition);
  badName.original_name_claims[0].literal = {};
  assert.equal(validateComposition(badName, f.compositionRequest, f.facts), false);
  assert.equal(validVerifiedLocation({ kind: 'extraction_text', start: 0, end: 5 }), true);
  assert.equal(validVerifiedLocation({ kind: 'cell', source: { kind: 'xlsx', sheet: 'A', row: 2 },
    column: 1, coordinate: 'A2' }), true);
  assert.equal(validVerifiedLocation({ kind: 'cell', source: { kind: 'docx',
    part: 'word/document.xml', table: 1, row: 2 }, column: 1 }), true);
  for (const location of [
    { kind: 'cell', source: { kind: 'xlsx', sheet: {}, row: 2 }, column: 1, coordinate: 'A2' },
    { kind: 'cell', source: { kind: 'xlsx', sheet: 'A', row: -2 }, column: 1, coordinate: 'A2' },
    { kind: 'cell', source: { kind: 'xlsx', sheet: 'A', row: 2 }, column: 41, coordinate: 'A2' },
    { kind: 'cell', source: { kind: 'xlsx', sheet: 'A', row: 2 }, column: 1, coordinate: {} },
    { kind: 'cell', source: { kind: 'docx', part: 'word/document.xml', table: {}, row: 2 }, column: 1 },
  ]) assert.equal(validVerifiedLocation(location), false);
});

test('all alternatives need explicit rejected reasons and Unicode slot order is exact', () => {
  const f = makeEditorialFixtures();
  const factId = f.facts.policy_report.candidates[0].fact_id;
  const alternative = clone(f.facts.policy_report.candidates[0]);
  alternative.fact_id = '9'.repeat(64);
  alternative.literal = 'Other housing';
  alternative.source.source_key = 'other-review';
  f.facts.policy_report.candidates.push(alternative);
  f.facts.fact_provenance[alternative.fact_id] = clone(f.facts.fact_provenance[factId]);
  f.facts.policy_report.properties[0].candidate_fact_ids.push(alternative.fact_id);
  f.facts.policy_report.properties[0].state = 'differing_literals_require_review';
  const key = slotKey('name', null);
  assert.throws(() => buildCompositionRequest(f.facts, f.selection,
    { [key]: factId }, { [key]: 'Explicit choice' }, {}, {}));
  const request = buildCompositionRequest(f.facts, f.selection,
    { [key]: factId }, { [key]: 'Explicit choice' },
    { [key]: 'Compared both literal claims' },
    { [`${key}:${alternative.fact_id}`]: 'Rejected after comparison' });
  assert.deepEqual(request.conflict_resolutions[0].rejected,
    [{ fact_id: alternative.fact_id, reason: 'Rejected after comparison' }]);
  assert.ok(compareSlots({ property: 'specification', attribute: 'a😀' },
    { property: 'specification', attribute: 'a😃' }) < 0);
  assert.ok(compareSlots({ property: 'specification', attribute: 'a😀x' },
    { property: 'specification', attribute: 'a😀y' }) < 0);
  assert.ok(compareSlots({ property: 'name', attribute: null },
    { property: 'specification', attribute: 'a' }) < 0);
});

test('choice journal is historical, freshness alone may expose current proposal, retry stays exact', () => {
  const f = makeEditorialFixtures();
  assert.equal(validateChoiceLedger(f.emptyChoiceLedger, f.draftId), true);
  assert.equal(validateChoiceLedger(f.choiceLedger, f.draftId), true);
  assert.deepEqual(buildChoiceRequest(f.choiceRequest.request_id, f.emptyChoiceLedger,
    f.draftId, f.compositionRequest, f.composition, f.choiceRequest.reason), f.choiceRequest);
  assert.equal(validateChoiceFreshness(f.freshness, f.choiceLedger.entries[0].receipt_sha256), true);
  assert.equal(validateChoiceFreshness({ ...f.freshness, state: 'stale_or_unavailable',
    proposed_wording: null }, f.choiceLedger.entries[0].receipt_sha256), true);
  assert.equal(validateChoiceFreshness({ ...f.freshness, state: 'stale_or_unavailable' },
    f.choiceLedger.entries[0].receipt_sha256), false);
  assert.equal(validateChoiceLedger({ ...f.choiceLedger, proposed_wording: 'historical text' }, f.draftId), false);
  for (const mutation of [
    value => { value.entries[0].observation.dataset_sha256 = '0'.repeat(64); },
    value => { value.entries[0].observation.target_sha256 = '0'.repeat(64); },
    value => { value.entries[0].observation.composition_result_sha256 = '0'.repeat(64); },
    value => { value.entries[0].observation.selected_review_receipt_sha256s = ['0'.repeat(64)]; },
    value => { value.entries[0].observation.proposed_wording = 'Historical text'; },
    value => { value.entries[0].proposed_wording = 'Historical text'; },
    value => { value.entries[0].request.proposed_wording = 'Historical text'; },
    value => { value.entries[0].observation.dataset_id = true; },
  ]) {
    const ledger = clone(f.choiceLedger);
    mutation(ledger);
    assert.equal(validateChoiceLedger(ledger, f.draftId), false);
  }
  const pending = { draftId: f.draftId, recordId: 7, payload: f.choiceRequest };
  assert.equal(canRetryPendingChoice(pending, 2, 7), true);
  assert.equal(canRetryPendingChoice(pending, 2, 8), false);
  assert.equal(isDefiniteChoiceRejection({ status: 503 }), false);
  assert.equal(isDefiniteChoiceRejection({ status: 409, detail: { detail: 'description_unknown' } }), false);
  assert.equal(isDefiniteChoiceRejection({ status: 409, detail: { detail: 'description_choice_revision_changed' } }), true);
});
