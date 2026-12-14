const fields = {
  invoice: ['invoice_number', 'invoice_date', 'total_amount', 'currency', 'incoterm'],
  packing: ['net_weight', 'gross_weight', 'package_count'],
  transport: ['cmr_number', 'awb_number', 'n760_number'],
  certificates: ['eur1_number', 'chedpp_number', 'veterinary_cert_number', 'phytosanitary_cert_number',
    'eu001_number', 'x061_number', 'arrival_decl_number'],
};
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);

export function validAiSuggestions(value, draftId) {
  if (!object(value) || !Number.isInteger(draftId) || draftId <= 0 || value.draft_id !== draftId ||
      typeof value.context_fingerprint !== 'string' || !/^[a-f0-9]{64}$/.test(value.context_fingerprint) ||
      value.requires_review !== true || value.ready_for_submission !== false || value.handoff_available !== false ||
      !object(value.suggested_summary_patch) || !Array.isArray(value.suggested_doc_code_overrides) ||
      value.suggested_doc_code_overrides.length !== 0 || typeof value.notes !== 'string' || value.notes.length > 2000 ||
      !Array.isArray(value.warnings) || value.warnings.length > 100 ||
      value.warnings.some(w => typeof w !== 'string' || w.length > 500)) return false;
  const groups = Object.entries(value.suggested_summary_patch);
  return groups.length <= 4 && groups.every(([group, patch]) =>
    Object.hasOwn(fields, group) && object(patch) && Object.entries(patch).every(([field, item]) =>
      fields[group].includes(field) && typeof item === 'string' && item.trim().length > 0 && item.length <= 300 &&
      !/[\u0000-\u001f\u007f]/.test(item)));
}

export function canApplyAiSuggestions(value, draftId, reviewed) {
  return reviewed === true && validAiSuggestions(value, draftId) &&
    Object.values(value.suggested_summary_patch).some(group => Object.keys(group).length > 0);
}

export function createAiApplyPayload(value, draftId, reviewed) {
  if (!canApplyAiSuggestions(value, draftId, reviewed)) throw new Error('ai_review_required');
  return {apply: {summary_patch: structuredClone(value.suggested_summary_patch)},
    expected_context_fingerprint: value.context_fingerprint, reviewed: true};
}
