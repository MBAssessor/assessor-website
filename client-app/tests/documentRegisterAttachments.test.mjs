import test from 'node:test';
import assert from 'node:assert/strict';
import { attachmentSelection, attachmentSelectionUrl } from '../src/documentRegisterAttachments.js';

function fixture() {
  const source = 'a'.repeat(64), plan = 'b'.repeat(64);
  return { contract_version: 1, draft_id: 19, registry_revision: 2, source_fingerprint: source,
    source_current: true, requires_review: true, can_build: false, ready_for_submission: false,
    policy: { version: 1, official_rules_verified: false, basis: 'existing_staff_attachment_plan',
      current: true, reason: 'staff_plan_only_not_customs_approval', plan_fingerprint: plan },
    documents: [{ logical_id: 'doc1', document_id: 40, document_kind: 'invoice', document_number: '001', issue_date: null,
      proposed: 'selected', reason: 'exact_existing_staff_plan_reference', requires_review: true, pages: [1, 2],
      references: [], source_fingerprint: source, registry_revision: 2 }],
    coverage: [{ document_id: 40, page_count: 2, complete: true, pages: [1, 2].map(page => ({ page,
      proposed: 'selected', logical_ids: ['doc1'], reason: 'exact_existing_staff_plan_reference' })) }] };
}

test('submission alias preserves source number and requires selected current plan',()=>{
  const value=fixture();value.documents[0].submission_number='001-1';
  assert.equal(attachmentSelection(value,19).documents[0].document_number,'001');
  assert.equal(attachmentSelection(value,19).documents[0].submission_number,'001-1');
  for (const bad of ['', 'x'.repeat(129), 1, null]) {
    const copy=structuredClone(value);copy.documents[0].submission_number=bad;
    assert.throws(()=>attachmentSelection(copy,19));
  }
  value.documents[0].proposed='unknown';assert.throws(()=>attachmentSelection(value,19));
});

test('code label match cannot claim legal applicability or automatic Apply', () => {
  const v = fixture();
  v.documents[0].code_proposal = {code:'N380',candidate_code:null,state:'code_label_match',authority:'dated_LT_codelist_only',
    review_date:'2026-11-01',applicability_confirmed:false,can_apply:false,reason:'label_match_only'};
  assert.equal(attachmentSelection(v,19).documents[0].code_proposal.code,'N380');
  for (const field of ['applicability_confirmed','can_apply']) {
    const bad=structuredClone(v);bad.documents[0].code_proposal[field]=true;
    assert.throws(()=>attachmentSelection(bad,19));
  }
  v.documents[0].code_proposal={...v.documents[0].code_proposal,code:null,candidate_code:'C657',state:'TODO'};
  assert.equal(attachmentSelection(v,19).documents[0].code_proposal.state,'TODO');
});

test('operator-selected code is tied to the exact current staff plan',()=>{
  const v=fixture();v.documents[0].code_proposal={code:'C657',candidate_code:null,state:'operator_selected',
    authority:'current_staff_attachment_plan',plan_fingerprint:v.policy.plan_fingerprint,review_date:'2026-11-01',
    applicability_confirmed:false,can_apply:false,reason:'selected_in_current_staff_plan'};
  assert.equal(attachmentSelection(v,19).documents[0].code_proposal.state,'operator_selected');
  v.documents[0].code_proposal.plan_fingerprint='f'.repeat(64);
  assert.throws(()=>attachmentSelection(v,19));
});
test('selection remains a proposal and preserves all original pages and leading zero', () => {
  const input = fixture(), before = structuredClone(input);
  assert.deepEqual(attachmentSelection(input, 19), before);
  assert.deepEqual(input, before);
});

test('loading date stays separate and cannot be advertised as issue or validity date',()=>{
  const v=fixture();const row=v.documents[0];row.issue_date=null;row.document_date='2026-10-09';row.document_date_role='loading';
  row.date_policy={source:'iMDAS_3.10_SupportingDocument',validity_date_is_issue_date:false,missing_issue_date_alone_blocks_XML:false,specific_measure_checked:false};
  const result=attachmentSelection(v,19);assert.equal(result.documents[0].issue_date,null);
  assert.equal(result.documents[0].document_date_role,'loading');
  row.date_policy.validity_date_is_issue_date=true;assert.throws(()=>attachmentSelection(v,19));
});
test('stale source, foreign draft and submission authority cannot pass', () => {
  for (const change of [v => v.source_current = false, v => v.policy.current = false,
    v => v.draft_id = 20, v => v.can_build = true, v => v.ready_for_submission = true,
    v => v.policy.official_rules_verified = true, v => v.documents[0].source_fingerprint = 'c'.repeat(64)]) {
    const value = fixture(); change(value); assert.throws(() => attachmentSelection(value, 19));
  }
});
test('gaps, overlaps, duplicated identities and missing page accounting fail closed', () => {
  for (const change of [v => v.documents[0].pages = [1, 3], v => v.documents.push(v.documents[0]),
    v => v.coverage[0].pages.pop(), v => v.coverage[0].pages[1].logical_ids = ['foreign'],
    v => v.coverage[0].pages[1].proposed = 'unknown', v => v.coverage.push(v.coverage[0]),
    v => v.coverage[0].pages[0] = null, v => v.coverage[0] = null]) {
    const value = fixture(); change(value); assert.throws(() => attachmentSelection(value, 19));
  }
});
test('fixed same-origin route rejects strings and unsafe numbers', () => {
  assert.equal(attachmentSelectionUrl(19), '/api/admin/order_drafts/19/document_register/attachment_selection');
  for (const id of [0, -1, '19', '../other', true, Infinity, Number.MAX_SAFE_INTEGER + 1])
    assert.throws(() => attachmentSelectionUrl(id));
});
