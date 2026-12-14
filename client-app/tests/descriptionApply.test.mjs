import test from 'node:test';
import assert from 'node:assert/strict';
import { makeEditorialFixtures } from './descriptionEditorial.fixture.mjs';
import { buildApplyRequest, validApplyRequest, validateApplyAck, validateApplyLedger, findPendingApply } from '../src/descriptionApply.js';
const fixture = () => {
  const f = makeEditorialFixtures();
  const ledger = { contract_version: 1, scope: 'saved_draft_description_editorial_apply_only', state: 'historical_untrusted',
    revision: 0, entries: [], proposed_wording: null, approved_final_text: null, requires_reverification: true,
    approved: false, business_rules_checked: false, ready_for_submission: false, handoff_available: false };
  const args = ['123e4567-e89b-42d3-a456-426614174003', ledger, f.draftId, f.preflight, f.targets,
    f.choiceLedger.entries[0], f.freshness, true, 'Compared source and saved description'];
  return { f, ledger, args };
};
test('Apply binds explicit choice, current version and exact target without caller wording', () => {
  const {args} = fixture(); const request = buildApplyRequest(...args);
  assert.equal(validApplyRequest(request), true); assert.equal('proposed_wording' in request, false);
  for (const index of [3,4,5,6]) {
    const bad = structuredClone(args);
    if (index === 3) bad[index].dataset_id++;
    if (index === 4) bad[index].targets[0].target_sha256 = '0'.repeat(64);
    if (index === 5) bad[index].record_id++;
    if (index === 6) bad[index].state = 'stale_or_unavailable';
    assert.throws(() => buildApplyRequest(...bad));
  }
  for (const value of [false, undefined, 'true']) { const bad = [...args]; bad[7] = value; assert.throws(() => buildApplyRequest(...bad)); }
  for (const value of ['a', 'abc\n', 'abc\u200b']) { const bad = [...args]; bad[8] = value; assert.throws(() => buildApplyRequest(...bad)); }
});
test('Uncertain acknowledgement needs full intent and restricted result; UUID alone cannot resolve', () => {
  const {f,args,ledger} = fixture(); const payload = buildApplyRequest(...args);
  const pending = {draftId:f.draftId,recordId:f.preflight.record_id,payload};
  const ack = { contract_version:1,scope:ledger.scope,state:'historical_apply_acknowledgement_only',
    request:payload,record_id:pending.recordId,source_dataset_id:payload.expected_dataset_id,
    revision:1,receipt_sha256:'a'.repeat(64),dataset_id:10,version_no:3,dataset_sha256:'b'.repeat(64),
    preflight_fingerprint:'c'.repeat(64),changed:true,replayed:false,template_review_required:true,
    proposed_wording:null,approved_final_text:null,approved:false,business_rules_checked:false,ready_for_submission:false,handoff_available:false };
  assert.equal(validateApplyAck(ack,pending),true);
  const bad=structuredClone(ack); bad.request.reason='Other intent'; assert.equal(validateApplyAck(bad,pending),false);
  for (const key of ['ready_for_submission','business_rules_checked','approved','handoff_available']) {
    assert.equal(validateApplyAck({...ack,[key]:true},pending),false);
  }
  assert.equal(validateApplyLedger(ledger,f.draftId),true);
  assert.equal(findPendingApply({entries:[{record_id:pending.recordId,request:{...payload,reason:'Other'}}]},pending),undefined);
});
