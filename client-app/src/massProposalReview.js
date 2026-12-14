const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const sha = v => typeof v === 'string' && /^[a-f0-9]{64}$/.test(v);
const positive = v => Number.isSafeInteger(v) && v > 0;
const text = v => typeof v === 'string' && v.length <= 1000;
const numeric = new Set(['quantity','unit_price','line_amount','net_weight','gross_weight']);
const canonical = v => Array.isArray(v) ? v.map(canonical) : object(v) ?
  Object.fromEntries(Object.keys(v).sort().map(k => [k,canonical(v[k])])) : v;
export const massChoiceKey = c => `${c.receipt_sha256}:${c.observation_id}`;

function validChoice(c) {
  return object(c) && sha(c.receipt_sha256) && sha(c.observation_id) && sha(c.candidate_id) &&
    typeof c.field === 'string' && numeric.has(c.field) && c.cell_kind === 'literal' &&
    text(c.raw_value) && typeof c.decimal_value === 'string' && /^[0-9]{1,16}(?:\.[0-9]{1,6})?$/.test(c.decimal_value) &&
    ['integer_exact','decimal_dot','decimal_comma'].includes(c.notation) &&
    object(c.context) && (c.context.mass_unit === null || text(c.context.mass_unit)) &&
    object(c.source) && positive(c.source.document_id) && sha(c.source.original_sha256) && sha(c.source.artifact_sha256) &&
    object(c.source.location) && ['xlsx','xls','docx'].includes(c.source.location.kind) &&
    positive(c.source.location.row) && (c.source.location.sheet === undefined || text(c.source.location.sheet)) &&
    (c.coordinate === undefined || text(c.coordinate));
}

export function massProposalPayload(preflight, journal, placement) {
  if (!object(preflight) || !positive(preflight.record_id) || !positive(preflight.dataset_id) ||
      !sha(preflight.dataset_sha256) || !sha(preflight.fingerprint) || !object(journal) ||
      !sha(journal.line_evidence_fingerprint) || !Number.isSafeInteger(journal.revision) || journal.revision < 0) {
    throw new Error('mass_context_invalid');
  }
  const placements = [];
  if (placement !== undefined) {
    if (!object(placement) || !sha(placement.receipt_sha256) || !sha(placement.observation_id) ||
        !positive(placement.target_goods_item_number) || placement.target_goods_item_number > 99999 ||
        placement.reviewed_mass_unit !== true || placement.reviewed_correspondence !== true ||
        !text(placement.reason) || placement.reason.trim().length < 3 ||
        /[\u0000-\u001f\u007f-\u009f\ud800-\udfff]/u.test(placement.reason)) {
      throw new Error('mass_review_required');
    }
    placements.push({receipt_sha256:placement.receipt_sha256, observation_id:placement.observation_id,
      target_goods_item_number:placement.target_goods_item_number, reviewed_mass_unit:true,
      reviewed_correspondence:true, reason:placement.reason.trim()});
  }
  return {expected_dataset_id:preflight.dataset_id, expected_dataset_sha256:preflight.dataset_sha256,
    expected_preflight_fingerprint:preflight.fingerprint,
    expected_line_evidence_fingerprint:journal.line_evidence_fingerprint,
    expected_line_choices_revision:journal.revision, placements};
}

export function validMassProposal(v, preflight, journal, placement) {
  if (!object(v) || v.contract_version !== 1 || v.scope !== 'saved_draft_goods_mass_proposal' ||
      v.record_id !== preflight.record_id || v.dataset_id !== preflight.dataset_id ||
      v.dataset_sha256 !== preflight.dataset_sha256 || v.preflight_fingerprint !== preflight.fingerprint ||
      v.line_evidence_fingerprint !== journal.line_evidence_fingerprint || v.line_choices_revision !== journal.revision ||
      !sha(v.proposal_fingerprint) || !sha(v.catalog_sha256) ||
      !['awaiting_selection','proposed','blocked'].includes(v.state) ||
      !['changed','eligible_for_mapping','business_rules_checked','ready_for_submission','handoff_available'].every(k => v[k] === false) ||
      !Array.isArray(v.target_options) || v.target_options.length > 1000 ||
      !v.target_options.every(t => object(t) && positive(t.goods_item_number) && t.goods_item_number <= 99999 &&
        typeof t.path === 'string' && /^\/Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9][0-9]*\]$/.test(t.path) && typeof t.description === 'string') ||
      new Set(v.target_options.map(t => t.goods_item_number)).size !== v.target_options.length ||
      !Array.isArray(v.current_choices) || v.current_choices.length > 4000 || !v.current_choices.every(validChoice) ||
      new Set(v.current_choices.map(massChoiceKey)).size !== v.current_choices.length || !Array.isArray(v.placements)) return false;
  if (!placement) return v.state === 'awaiting_selection' && v.placements.length === 0;
  if (v.placements.length !== 1 || !['proposed','blocked'].includes(v.state)) return false;
  const p = v.placements[0], a = p?.assessment;
  return object(p) && p.receipt_sha256 === placement.receipt_sha256 && p.observation_id === placement.observation_id &&
    p.target_goods_item_number === placement.target_goods_item_number && p.reason === placement.reason.trim() &&
    p.reviewed_mass_unit === true && p.reviewed_correspondence === true &&
    validChoice({...p.source,receipt_sha256:p.receipt_sha256}) &&
    ['net_weight','gross_weight'].includes(p.source.field) &&
    p.source.observation_id === placement.observation_id &&
    v.current_choices.some(c => massChoiceKey(c) === massChoiceKey(p) && JSON.stringify(canonical(c)) === JSON.stringify(canonical({...p.source,receipt_sha256:p.receipt_sha256}))) &&
    v.target_options.some(t => t.goods_item_number === placement.target_goods_item_number) &&
    (p.current_value === null || typeof p.current_value === 'string') && object(a) &&
    ['proposed','already_present','blocked'].includes(a.status) && Array.isArray(a.diagnostics) && a.diagnostics.every(d => typeof d === 'string') &&
    a.eligible_for_mapping === false && a.ready_for_submission === false && a.handoff_available === false &&
    (v.state === 'blocked' ? a.status === 'blocked' && a.proposed_value === null :
      a.status !== 'blocked' && a.proposed_value === p.source.decimal_value && a.unit === 'kg' &&
      p.source.context.mass_unit === 'kg' && a.target_path === `IE515.Declaration.GoodsShipment.GoodsItem.${p.source.field === 'net_weight' ? 'netMass' : 'grossMass'}`);
}
