import test from 'node:test';
import assert from 'node:assert/strict';
import { attachmentJobsUrl, attachmentCopyUrl, attachmentJobRequest, attachmentJobsResponse,
  attachmentJobPending, attachmentJobAttempt, attachmentJobFailure, attachmentJobAcknowledged,
  attachmentAssessment,attachmentJobGroups,attachmentSelectionLabel } from '../src/documentAttachmentJobs.js';
const id = '12345678-1234-4234-8234-123456789abc';
const otherId = '12345678-1234-4234-8234-123456789abd';
function fixture() { return { contract_version: 1, draft_id: 19, source_fingerprint: 'a'.repeat(64), registry_revision: 0,
  operation_receipt: null, operation_receipts: [],
  enabled: true, requires_review: true, can_send: false, jobs: [{ job_id: id, document_id: 40, candidate_id: 'b'.repeat(64),
    document_kind: 'invoice', pages: [1, 2], state: 'needs_review', reason: 'technical_copy_requires_human_review',
    source_current: true, copy_available: true, output_sha256: 'c'.repeat(64), output_size: 500,
    requires_review: true, can_send: false }] }; }
function acknowledged() {
  const value = fixture();
  const receipt = { request_id: id, job_ids: [id], receipt_sha256: 'd'.repeat(64) };
  value.operation_receipts = [receipt];
  value.operation_receipt = { ...structuredClone(receipt), intent_sha256: 'e'.repeat(64) };
  return value;
}
const pending = () => attachmentJobAttempt(attachmentJobPending(19, id, 'a'.repeat(64)));
const assessment=()=>({scope:'attachment_preparation_proposals',adapter_status:'validated_proposals',response_validated:true,
  model_identity:{provider:'llama.cpp_local',model:'4B',version:'pinned'},policy_id:'technical_review_only',policy_version:'1',
  selection_status:'workflow_policy_missing',document_types_without_rule:['invoice'],evidence_scope:'excerpt_only',
  legal_obligations_verified:false,requires_review:true,can_send:false});

test('validated unknown response explains missing policy, never promotes legal selection or current model health',()=>{
 const v=fixture();v.jobs[0].ai_assessment=assessment();v.jobs[0].selection_proposal='unknown';
 assert.equal(attachmentJobsResponse(v,19),v);
 assert.match(attachmentSelectionLabel(v.jobs[0]),/taisyklės dar nesusietos/);
 for(const change of [a=>a.can_send=true,a=>a.legal_obligations_verified=true,a=>a.response_validated=false,
   a=>a.selection_status='approved',a=>a.model_identity.model=42,a=>a.evidence_scope='full_OCR_verified']){
   const bad=structuredClone(v);change(bad.jobs[0].ai_assessment);assert.throws(()=>attachmentJobsResponse(bad,19));
 }
 assert.equal(attachmentAssessment({}),null);
});

test('current jobs shown first and complete historical rows retained without mutation',()=>{
 const jobs=[{job_id:'old',source_current:false},{job_id:'now',source_current:true},{job_id:'old2',source_current:false}];
 const before=structuredClone(jobs),g=attachmentJobGroups(jobs);
 assert.deepEqual(g.current.map(j=>j.job_id),['now']);assert.deepEqual(g.history.map(j=>j.job_id),['old','old2']);
 assert.deepEqual(jobs,before);assert.equal(g.current.length+g.history.length,jobs.length);
});
test('technical copy stays source bound and review only without mutating profiles or original data', () => {
  const value = fixture(), before = structuredClone(value);
  assert.deepEqual(attachmentJobsResponse(value, 19), before); assert.deepEqual(value, before);
});
test('a real running job with no terminal reason remains pollable and has no copy link', () => {
  const value = fixture();
  Object.assign(value.jobs[0], { state: 'running', reason: null, copy_available: false });
  assert.equal(attachmentJobsResponse(value, 19).jobs[0].state, 'running');
});
test('stale, incomplete, tampered and authority-bearing copies fail closed', () => {
  for (const change of [v => v.can_send = true, v => v.draft_id = 18,
    v => v.jobs[0].source_current = false, v => v.jobs[0].state = 'running',
    v => v.jobs[0].output_sha256 = 'bad', v => v.jobs[0].pages = [1, 3],
    v => v.jobs[0].can_send = true, v => v.jobs.push(v.jobs[0]), v => v.jobs[0] = null]) {
    const value = fixture(); change(value); assert.throws(() => attachmentJobsResponse(value, 19));
  }
});
test('fixed same-origin URLs reject forged paths and invalid draft identities', () => {
  assert.equal(attachmentCopyUrl(19, id), `/api/admin/order_drafts/19/document_register/attachment_jobs/${id}/copy`);
  for (const bad of ['../original', 'https://external', '', 'not-a-uuid']) assert.throws(() => attachmentCopyUrl(19, bad));
  for (const bad of [0, -1, true, '19', Infinity]) assert.throws(() => attachmentJobsUrl(bad));
});
test('unknown outcome retry preserves exactly the original UUID and source intent', () => {
  const body = attachmentJobRequest(id, 'a'.repeat(64)), again = attachmentJobRequest(body.request_id, body.expected_source_fingerprint);
  assert.deepEqual(again, body);
  assert.throws(() => attachmentJobRequest(id.toUpperCase(), body.expected_source_fingerprint));
  assert.throws(() => attachmentJobRequest(id, 'bad'));
});
test('POST acknowledgement requires this request and a consistent complete receipt', () => {
  assert.equal(attachmentJobAcknowledged(pending(), acknowledged(), true), true);
  for (const mutate of [v => v.operation_receipt = null,
    v => { v.operation_receipt.request_id = otherId; v.operation_receipts[0].request_id = otherId; },
    v => v.operation_receipt.receipt_sha256 = 'f'.repeat(64),
    v => v.operation_receipt.intent_sha256 = 'invalid',
    v => v.operation_receipt.job_ids = [], v => v.operation_receipt.job_ids = [otherId],
    v => v.operation_receipt.job_ids.push(id), v => delete v.operation_receipt.receipt_sha256,
    v => v.operation_receipt.extra = true, v => v.operation_receipts = [], v => v.draft_id = 20]) {
    const value = acknowledged(); mutate(value);
    assert.equal(attachmentJobAcknowledged(pending(), value, true), false);
  }
});
test('receipt histories reject malformed hashes, duplicate requests and foreign or duplicate jobs', () => {
  for (const mutate of [v => v.operation_receipts = undefined,
    v => v.operation_receipts[0].receipt_sha256 = 'invalid',
    v => v.operation_receipts[0].request_id = 'invalid',
    v => v.operation_receipts.push(structuredClone(v.operation_receipts[0])),
    v => v.operation_receipts[0].job_ids = [otherId],
    v => v.operation_receipts[0].job_ids = [id, id],
    v => v.operation_receipts[0].job_ids = [], v => v.operation_receipts[0] = null]) {
    const value = acknowledged(); value.operation_receipt = null; mutate(value);
    assert.throws(() => attachmentJobsResponse(value, 19));
  }
});
test('POST receipt job IDs must match the recorded sequence, not just existing jobs', () => {
  const value = acknowledged();
  value.jobs.push({ ...value.jobs[0], job_id: otherId });
  value.operation_receipts[0].job_ids = [id, otherId];
  value.operation_receipt.job_ids = [otherId, id];
  assert.equal(attachmentJobAcknowledged(pending(), value, true), false);
});
test('GET history reconciles an unknown outcome even after the source changes', () => {
  const request = attachmentJobFailure(pending(), new TypeError('Lost connection'));
  const value = acknowledged();
  value.operation_receipt = null; value.source_fingerprint = 'f'.repeat(64);
  value.jobs[0].source_current = false; value.jobs[0].copy_available = false;
  assert.equal(attachmentJobAcknowledged(request, value), true);
  assert.equal(attachmentJobAcknowledged(request, value, true), false);
  value.operation_receipts[0].request_id = otherId;
  assert.equal(attachmentJobAcknowledged(request, value), false);
});
test('first explicit prewrite rejection can release the request for a fresh intent', () => {
  for (const cause of [{ status: 401 }, { status: 403 },
    { status: 409, detail: 'document_register_source_changed' },
    { status: 422, detail: 'document_register_validation_failed' }, { status: 422, detail: [{ type: 'missing' }] }]) {
    assert.equal(attachmentJobFailure(pending(), cause), null);
  }
  assert.notEqual(attachmentJobFailure(pending(), { status: 409, detail: 'document_register_conflict' }), null);
  assert.notEqual(attachmentJobFailure(pending(), { status: 422, detail: 'unexpected' }), null);
});
test('network, server, malformed acknowledgement and abort taint every later rejection', () => {
  const later = [{ status: 401 }, { status: 403 }, { status: 409, detail: 'document_register_source_changed' },
    { status: 422, detail: 'document_register_validation_failed' }];
  for (const first of [new TypeError('network'), { status: 500 }, { status: 503 },
    new Error('receipt mismatch'), { name: 'AbortError' }, { name: 'TimeoutError' }]) {
    const original = pending();
    let frozen = attachmentJobFailure(original, first);
    for (const cause of later) {
      frozen = attachmentJobFailure(attachmentJobAttempt(frozen), cause);
      assert.equal(frozen.uncertain, true);
      assert.equal(frozen.requestId, original.requestId);
      assert.equal(frozen.body, original.body);
      assert.equal(Object.isFrozen(frozen), true);
    }
  }
});
test('a second invocation taints synchronously before a response or abort can race it', () => {
  const first = pending(), second = attachmentJobAttempt(first);
  assert.equal(second.uncertain, true);
  assert.equal(second.body, first.body);
  assert.equal(attachmentJobFailure(second, { status: 403 }).requestId, id);
  assert.throws(() => { second.body = '{}'; }, TypeError);
});
