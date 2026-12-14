import test from 'node:test';
import assert from 'node:assert/strict';
import { validApprovalPrerequisites } from '../src/approvalPrerequisites.js';

function fixture() {
  const report = { fingerprint: 'a'.repeat(64), binding_fingerprint: 'b'.repeat(64), hard_blockers: ['business_rule_coverage_incomplete', 'future_blocker'],
    gaps: [{ gap_id: 'c'.repeat(64), kind: 'pending_condition', item_sha256: 'f'.repeat(64), rules: ['R1'] }] };
  const history = { draft_id: 1, record_id: 2, dataset_id: 3, report_fingerprint: report.fingerprint,
    binding_fingerprint: report.binding_fingerprint, hard_blockers: ['business_rule_coverage_incomplete', 'future_blocker'],
    items: [{ state: 'current', receipt: { draft_id: 1, record_id: 2, dataset_id: 3,
      binding_fingerprint: report.binding_fingerprint, report_fingerprint: report.fingerprint,
      gap_item_sha256: report.gaps[0].item_sha256, gap_kind: report.gaps[0].kind, gap_rules: ['R1'],
      gap_id: report.gaps[0].gap_id, request_id: '123e4567-e89b-42d3-a456-426614174000', request: {
        result: 'satisfied', request_id: '123e4567-e89b-42d3-a456-426614174000', gap_id: report.gaps[0].gap_id,
        expected_binding_fingerprint: report.binding_fingerprint, expected_report_fingerprint: report.fingerprint, reviewed_gap: true } } }] };
  const gate = { contract_version: '1', scope: 'final_preparation_prerequisites', state: 'read_only_approval_prerequisites',
    draft_id: 1, record_id: 2, dataset_id: 3, report_fingerprint: report.fingerprint, binding_fingerprint: report.binding_fingerprint,
    assessment_ledger_revision: 1, assessment_ledger_sha256: 'd'.repeat(64), fingerprint: 'e'.repeat(64),
    can_approve: false, approved: false, complete: false, business_rules_checked: false, ready_for_submission: false, handoff: false, handoff_available: false,
    prerequisites: ['authoritative_obligation_inventory_required', 'case_applicability_review_required'],
    hard_blockers: [...history.hard_blockers], counts: { total: 1, registered_positive: 1, failed: 0, unresolved: 0, unassessed: 0 },
    gaps: [{ ...report.gaps[0], assessment_state: 'registered_positive', request_id: history.items[0].receipt.request_id }] };
  return { report, history, gate };
}

test('positive registered result stays blocked; stale, superseded, failed and unresolved stay distinct', () => {
  for (const result of ['satisfied', 'not_applicable', 'failed', 'unresolved']) {
    const { gate, history, report } = fixture();
    history.items[0].receipt.request.result = result;
    const state = ['satisfied', 'not_applicable'].includes(result) ? 'registered_positive' : result;
    gate.gaps[0].assessment_state = state;
    gate.counts.registered_positive = 0; gate.counts[state] = 1;
    assert.equal(validApprovalPrerequisites(gate, history, report), true);
    assert.equal(gate.can_approve, false);
  }
  for (const state of ['stale', 'superseded']) {
    const { gate, history, report } = fixture(); history.items[0].state = state;
    assert.equal(validApprovalPrerequisites(gate, history, report), false);
    gate.gaps[0].assessment_state = 'unassessed'; gate.gaps[0].request_id = null;
    gate.counts.registered_positive = 0; gate.counts.unassessed = 1;
    assert.equal(validApprovalPrerequisites(gate, history, report), true);
  }
});

test('rejects approval flags, stale binding, dropped blockers and inconsistent assessment counts', () => {
  const mutations = [
    ...['can_approve', 'approved', 'complete', 'business_rules_checked', 'ready_for_submission', 'handoff', 'handoff_available'].map(key => g => { g[key] = true; }),
    g => { g.dataset_id = true; }, g => { g.report_fingerprint = 'f'.repeat(64); },
    g => { g.binding_fingerprint = 'f'.repeat(64); }, g => { g.assessment_ledger_revision = 0; },
    g => { g.hard_blockers.pop(); }, g => { g.prerequisites.pop(); }, g => { g.prerequisites = [g.prerequisites[0],g.prerequisites[0]]; },
    g => { g.gaps[0].request_id = 'other'; }, g => { g.counts.registered_positive = true; },
    g => { g.counts.registered_positive = 0; }, g => { g.gaps.push(g.gaps[0]); },
    g => { g.gaps[0].kind = 'classifier_unavailable'; }, g => { g.gaps[0].assessment_state = 'approved'; },
  ];
  for (const mutate of mutations) {
    const { gate, history, report } = fixture(); mutate(gate);
    assert.equal(validApprovalPrerequisites(gate, history, report), false);
  }
  const { gate, history, report } = fixture(); history.items.push(history.items[0]); gate.assessment_ledger_revision = 2;
  assert.equal(validApprovalPrerequisites(gate, history, report), false);
  for (const value of [null, [], {}, true, undefined]) assert.equal(validApprovalPrerequisites(value, history, report), false);
});

test('rejects historical receipt relabeled current despite matching projection and top-level identity', () => {
  const mutations = [
    r => { r.dataset_id++; }, r => { r.record_id++; }, r => { r.draft_id++; },
    r => { r.binding_fingerprint = '0'.repeat(64); }, r => { r.report_fingerprint = '0'.repeat(64); },
    r => { r.gap_item_sha256 = '0'.repeat(64); }, r => { r.gap_kind = 'classifier_unavailable'; },
    r => { r.gap_rules = ['OTHER']; }, r => { r.request.reviewed_gap = false; },
    r => { r.request.expected_binding_fingerprint = '0'.repeat(64); },
    r => { r.request.expected_report_fingerprint = '0'.repeat(64); },
    r => { r.request.gap_id = '0'.repeat(64); }, r => { r.request.request_id = 'other'; },
    r => { r.request.result = 'approved'; },
    r => { r.request.result = 'registered_positive'; }, r => { r.request.result = 'unassessed'; },
  ];
  for (const mutate of mutations) {
    const { gate, history, report } = fixture(); mutate(history.items[0].receipt);
    assert.equal(validApprovalPrerequisites(gate, history, report), false);
  }
});
