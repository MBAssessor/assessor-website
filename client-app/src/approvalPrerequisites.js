const sha = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const positive = value => Number.isSafeInteger(value) && value > 0;
const count = value => Number.isSafeInteger(value) && value >= 0 && value <= 1000;
const states = ['registered_positive', 'failed', 'unresolved', 'unassessed'];
const prerequisites = ['authoritative_obligation_inventory_required', 'case_applicability_review_required'];

// A registered positive assessment is never presented as approval eligibility.
export function validApprovalPrerequisites(value, history, report) {
  if (!value || typeof value !== 'object' || value.contract_version !== '1' ||
      value.scope !== 'final_preparation_prerequisites' || value.state !== 'read_only_approval_prerequisites' ||
      !history || !report || !Array.isArray(history.items) || !Array.isArray(report.gaps) ||
      !Array.isArray(history.hard_blockers) || !Array.isArray(report.hard_blockers) ||
      history.hard_blockers.length !== report.hard_blockers.length ||
      history.hard_blockers.some((key, index) => key !== report.hard_blockers[index]) ||
      ['draft_id', 'record_id', 'dataset_id'].some(key => !positive(value[key]) || value[key] !== history[key]) ||
      value.report_fingerprint !== report.fingerprint || value.report_fingerprint !== history.report_fingerprint ||
      value.binding_fingerprint !== report.binding_fingerprint || value.binding_fingerprint !== history.binding_fingerprint ||
      ['report_fingerprint', 'binding_fingerprint', 'assessment_ledger_sha256', 'fingerprint'].some(key => !sha(value[key])) ||
      !Number.isSafeInteger(value.assessment_ledger_revision) || value.assessment_ledger_revision !== history.items.length ||
      ['can_approve', 'approved', 'complete', 'business_rules_checked', 'ready_for_submission', 'handoff', 'handoff_available'].some(key => value[key] !== false) ||
      !Array.isArray(value.prerequisites) || value.prerequisites.length !== prerequisites.length ||
      prerequisites.some(key => !value.prerequisites.includes(key)) ||
      !Array.isArray(value.hard_blockers) || value.hard_blockers.length !== history.hard_blockers.length ||
      value.hard_blockers.some((key, index) => typeof key !== 'string' || key !== history.hard_blockers[index]) ||
      !Array.isArray(value.gaps) || value.gaps.length !== report.gaps.length || value.gaps.length > 1000 ||
      !value.counts || !count(value.counts.total) || value.counts.total !== report.gaps.length ||
      states.some(key => !count(value.counts[key]))) return false;
  const ids = new Set();
  const totals = Object.fromEntries(states.map(key => [key, 0]));
  for (const row of value.gaps) {
    if (!row || !sha(row.gap_id) || ids.has(row.gap_id) || !states.includes(row.assessment_state)) return false;
    const gap = report.gaps.find(gap => gap.gap_id === row.gap_id);
    if (!gap || row.kind !== gap.kind) return false;
    const current = history.items.filter(item => item?.state === 'current' && item.receipt?.gap_id === row.gap_id);
    if (current.length > 1) return false;
    const receipt = current[0]?.receipt;
    if (receipt && (
      !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(receipt.request_id) ||
      ['draft_id', 'record_id', 'dataset_id'].some(key => !positive(receipt[key]) || receipt[key] !== history[key]) ||
      receipt.binding_fingerprint !== report.binding_fingerprint || receipt.report_fingerprint !== report.fingerprint ||
      receipt.gap_item_sha256 !== gap.item_sha256 || receipt.gap_kind !== gap.kind ||
      !Array.isArray(receipt.gap_rules) || !Array.isArray(gap.rules) ||
      receipt.gap_rules.length !== gap.rules.length || receipt.gap_rules.some((rule, index) => rule !== gap.rules[index]) ||
      receipt.request?.request_id !== receipt.request_id || receipt.request?.gap_id !== gap.gap_id ||
      receipt.request?.expected_binding_fingerprint !== report.binding_fingerprint ||
      receipt.request?.expected_report_fingerprint !== report.fingerprint || receipt.request?.reviewed_gap !== true
    )) return false;
    const result = receipt?.request?.result;
    if (receipt && !['satisfied', 'not_applicable', 'failed', 'unresolved'].includes(result)) return false;
    const expected = !receipt ? 'unassessed' : ['satisfied', 'not_applicable'].includes(result) ? 'registered_positive' : result;
    if (!states.includes(expected) || row.assessment_state !== expected ||
        row.request_id !== (receipt?.request_id ?? null)) return false;
    ids.add(row.gap_id);
    totals[row.assessment_state]++;
  }
  return states.every(key => totals[key] === value.counts[key]);
}
