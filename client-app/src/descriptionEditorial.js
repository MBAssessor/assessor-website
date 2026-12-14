// Fail-closed client contracts for editorial claim previews. Server checks remain authoritative.
import { exactJson, isSha256, validateLedger, validateTargets } from './descriptionReview.js';

const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const id = value => Number.isSafeInteger(value) && value > 0;
const printable = value => typeof value === 'string' && value.trim().length > 0 &&
  !/[\p{C}\p{Zl}\p{Zp}]/u.test(value);
const falseFlags = ['protection_verified', 'source_change_history_verified',
  'context_change_history_verified', 'same_item_verified', 'source_role_verified',
  'semantic_fact_verified', 'source_evidence_verified', 'description_sufficiency_assessed',
  'complete', 'approved', 'eligible_for_mapping', 'business_rules_checked',
  'ready_for_submission', 'handoff_available'];
const allFalse = value => object(value) && falseFlags.every(key => value[key] === false);
const slotKey = (property, attribute) => `${property}:${attribute === null ? '' : attribute}`;
const exactIds = (left, right) => Array.isArray(left) && Array.isArray(right) &&
  left.length === right.length && left.every((value, index) => value === right[index]);
const propertyOrder = ['name', 'article', 'model', 'material', 'composition',
  'specification', 'purpose', 'packaging'];
const compareCodepoints = (left, right) => {
  const a = Array.from(left || '', char => char.codePointAt(0));
  const b = Array.from(right || '', char => char.codePointAt(0));
  for (let index = 0; index < Math.min(a.length, b.length); index++) {
    if (a[index] !== b[index]) return a[index] - b[index];
  }
  return a.length - b.length;
};
export const compareSlots = (left, right) => !left || !right ? 0 :
  propertyOrder.indexOf(left.property) - propertyOrder.indexOf(right.property) ||
  compareCodepoints(left.attribute, right.attribute);
const sourceKinds = new Set(['invoice', 'manufacturer_spec', 'packing']);
const exactKeys = (value, keys) => object(value) &&
  Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
export function validVerifiedLocation(value) {
  if (!object(value)) return false;
  if (value.kind === 'extraction_text')
    return exactKeys(value, ['kind', 'start', 'end']) &&
      Number.isSafeInteger(value.start) && Number.isSafeInteger(value.end) &&
      value.start >= 0 && value.end > value.start && value.end <= 100000;
  if (value.kind !== 'cell' || !object(value.source) ||
      !Number.isSafeInteger(value.column) || value.column < 1 || value.column > 40)
    return false;
  const source = value.source;
  if (source.kind === 'xlsx')
    return exactKeys(value, ['kind', 'source', 'column', 'coordinate']) &&
      exactKeys(source, ['kind', 'sheet', 'row']) && printable(source.sheet) &&
      source.sheet.length <= 255 && Number.isSafeInteger(source.row) &&
      source.row >= 1 && source.row <= 1048576 &&
      typeof value.coordinate === 'string' &&
      /^[A-Z]{1,3}[1-9][0-9]{0,6}$/.test(value.coordinate);
  if (source.kind === 'docx')
    return exactKeys(value, ['kind', 'source', 'column']) &&
      exactKeys(source, ['kind', 'part', 'table', 'row']) &&
      typeof source.part === 'string' &&
      /^word\/(?:document|header[0-9]+|footer[0-9]+)\.xml$/.test(source.part) &&
      Number.isSafeInteger(source.table) && source.table >= 1 && source.table <= 20000 &&
      Number.isSafeInteger(source.row) && source.row >= 1 && source.row <= 20000;
  return false;
}

export function availableReviews(ledger, recordId, targetNumber) {
  if (!object(ledger) || !Array.isArray(ledger.entries)) return [];
  return ledger.entries.filter(entry => entry.record_id === recordId &&
    entry.request?.link?.target_goods_item_number === targetNumber);
}

export function validateEditorialTargets(targets, preflight) {
  return validateTargets(targets, preflight) && targets.targets.every(target =>
    typeof target.description === 'string' && Array.from(target.description).length <= 512 &&
    !/[\p{C}\p{Zl}\p{Zp}]/u.test(target.description));
}

export function buildReviewSelection(ledger, targets, draftId, recordId, targetNumber, selectedIds) {
  if (!validateLedger(ledger, draftId) ||
      !validateEditorialTargets(targets, { record_id: targets?.record_id, dataset_id: targets?.dataset_id,
        dataset_sha256: targets?.dataset_sha256, fingerprint: targets?.preflight_fingerprint }) ||
      targets.record_id !== recordId || !Array.isArray(selectedIds) ||
      selectedIds.length < 1 || selectedIds.length > 20 ||
      selectedIds.some(value => !isSha256(value)) || new Set(selectedIds).size !== selectedIds.length)
    throw new Error('invalid_review_selection');
  const target = targets.targets.find(item => item.goods_item_number === targetNumber);
  const matching = availableReviews(ledger, recordId, targetNumber);
  const chosen = matching.filter(entry => selectedIds.includes(entry.receipt_sha256));
  if (!target || chosen.length !== selectedIds.length || matching.some(entry =>
      entry.request.link.expected_dataset_id !== targets.dataset_id ||
      entry.request.link.expected_dataset_sha256 !== targets.dataset_sha256 ||
      entry.request.link.expected_preflight_fingerprint !== targets.preflight_fingerprint ||
      entry.request.link.expected_target_sha256 !== target.target_sha256))
    throw new Error('stale_review_selection');
  return { expected_ledger_revision: ledger.revision, expected_dataset_id: targets.dataset_id,
    expected_dataset_sha256: targets.dataset_sha256,
    expected_preflight_fingerprint: targets.preflight_fingerprint,
    target_goods_item_number: targetNumber, expected_target_sha256: target.target_sha256,
    receipt_sha256s: chosen.map(entry => entry.receipt_sha256) };
}

export function validateFactPolicy(value, selection, draftId, recordId) {
  const bundle = value?.review_bundle;
  const policy = value?.policy_report;
  if (!object(value) || value.contract_version !== 1 ||
      value.scope !== 'selected_review_claims_policy_preview_only' ||
      !isSha256(value.result_sha256) || value.requires_reverification !== true ||
      value.proposed_wording !== null || value.approved_final_text !== null ||
      value.changed !== false || !allFalse(value) || !object(bundle) ||
      bundle.contract_version !== 1 ||
      bundle.scope !== 'selected_v3_description_review_current_observations_only' ||
      bundle.draft_id !== draftId || bundle.record_id !== recordId ||
      bundle.dataset_id !== selection?.expected_dataset_id ||
      bundle.dataset_sha256 !== selection.expected_dataset_sha256 ||
      bundle.preflight_fingerprint !== selection.expected_preflight_fingerprint ||
      bundle.target?.goods_item_number !== selection.target_goods_item_number ||
      bundle.target?.target_sha256 !== selection.expected_target_sha256 ||
      bundle.ledger_revision !== selection.expected_ledger_revision ||
      !isSha256(bundle.ledger_sha256) || !isSha256(bundle.result_sha256) ||
      !Array.isArray(bundle.selected_entries) || bundle.selected_entries.length > 20 ||
      bundle.selected_entries.some(entry => !object(entry) || !isSha256(entry.receipt_sha256)) ||
      !exactIds(bundle.selected_entries.map(entry => entry.receipt_sha256),
                selection.receipt_sha256s) ||
      !Array.isArray(bundle.unselected_matching_receipt_sha256s) ||
      bundle.unselected_matching_receipt_sha256s.some(id => !isSha256(id)) ||
      !object(policy) || policy.contract_version !== 1 || policy.policy_version !== 2 ||
      policy.scope !== 'unverified_description_fact_claims' ||
      !isSha256(policy.result_fingerprint) || !Array.isArray(policy.candidates) ||
      policy.candidates.length > 200 || !Array.isArray(policy.properties) ||
      policy.properties.length > 200 || !object(value.fact_provenance) ||
      !Array.isArray(value.identity_conflicts) || !Array.isArray(value.identity_observations)) return false;
  const ids = new Set();
  const candidatesValid = policy.candidates.every(candidate => {
    const source = candidate?.source;
    const location = source?.location;
    const proof = value.fact_provenance[candidate?.fact_id];
    if (!object(candidate) || !isSha256(candidate.fact_id) || ids.has(candidate.fact_id) ||
        !propertyOrder.includes(candidate.property) ||
        !(candidate.attribute === null || printable(candidate.attribute) && candidate.attribute.length <= 128) ||
        (candidate.property === 'specification') !== (candidate.attribute !== null) ||
        !printable(candidate.literal) || Array.from(candidate.literal).length > 512 ||
        !['candidate_requires_review', 'excluded'].includes(candidate.policy_state) ||
        !Array.isArray(candidate.policy_reasons) || candidate.policy_reasons.some(
          reason => !printable(reason) || reason.length > 128) ||
        !object(source) || !sourceKinds.has(source.kind) ||
        !isSha256(source.original_sha256) || !isSha256(source.extraction_sha256) ||
        !printable(source.quote) || source.quote.length > 2048 ||
        !object(location) || !['extraction_text', 'cell'].includes(location.kind) ||
        !printable(location.locator) || location.locator.length > 256 ||
        location.page !== null || !object(proof) || !id(proof.document_id) ||
        !id(proof.review_actor_id) || !isSha256(proof.review_receipt_sha256) ||
        !isSha256(proof.link_receipt_sha256) ||
        !validVerifiedLocation(proof.verified_content_location_observation) ||
        typeof proof.review_recorded_at !== 'string' ||
        !Number.isFinite(Date.parse(proof.review_recorded_at)) ||
        ['correspondence_reason', 'source_role_reason', 'property_reason'].some(
          key => !printable(proof[key]) || proof[key].length > 1000)) return false;
    ids.add(candidate.fact_id);
    return true;
  });
  const seenSlots = new Set();
  const represented = new Set();
  const slotsValid = candidatesValid && policy.properties.every(slot => {
    if (!object(slot) || !propertyOrder.includes(slot.property) ||
        !Array.isArray(slot.candidate_fact_ids) || !Array.isArray(slot.excluded_fact_ids) ||
        !(slot.attribute === null || printable(slot.attribute) && slot.attribute.length <= 128)) return false;
    const key = slotKey(slot.property, slot.attribute);
    if (seenSlots.has(key)) return false;
    seenSlots.add(key);
    const combined = [...slot.candidate_fact_ids, ...slot.excluded_fact_ids];
    if (new Set(combined).size !== combined.length ||
        combined.some(id => represented.has(id))) return false;
    combined.forEach(id => represented.add(id));
    return (
    ['missing', 'observed_requires_review', 'differing_literals_require_review'].includes(slot.state) &&
    Array.isArray(slot.candidate_fact_ids) && Array.isArray(slot.excluded_fact_ids) &&
    slot.candidate_fact_ids.every(id => ids.has(id) &&
      policy.candidates.find(candidate => candidate.fact_id === id)?.policy_state === 'candidate_requires_review' &&
      policy.candidates.find(candidate => candidate.fact_id === id)?.property === slot.property &&
      policy.candidates.find(candidate => candidate.fact_id === id)?.attribute === slot.attribute) &&
    slot.excluded_fact_ids.every(id => ids.has(id) &&
      policy.candidates.find(candidate => candidate.fact_id === id)?.policy_state === 'excluded' &&
      policy.candidates.find(candidate => candidate.fact_id === id)?.property === slot.property &&
      policy.candidates.find(candidate => candidate.fact_id === id)?.attribute === slot.attribute));
  });
  return slotsValid && represented.size === ids.size;
}

export function buildCompositionRequest(facts, reviewSelection, choices, reasons,
                                        resolutionReasons, rejectedReasons) {
  if (!validateFactPolicy(facts, reviewSelection, facts?.review_bundle?.draft_id,
                          facts?.review_bundle?.record_id) || !object(choices) ||
      !object(reasons) || !object(resolutionReasons) || !object(rejectedReasons))
    throw new Error('invalid_claim_choices');
  const candidates = new Map(facts.policy_report.candidates.map(item => [item.fact_id, item]));
  const selections = [];
  const conflict_resolutions = [];
  const orderedSlots = [...facts.policy_report.properties].sort(compareSlots);
  for (const slot of orderedSlots) {
    const key = slotKey(slot.property, slot.attribute);
    const chosenId = choices[key];
    if (chosenId === undefined || chosenId === '') continue;
    const chosen = candidates.get(chosenId);
    if (!chosen || !slot.candidate_fact_ids.includes(chosenId) ||
        chosen.policy_state !== 'candidate_requires_review' ||
        !printable(reasons[key]) || reasons[key].length < 3 || reasons[key].length > 256)
      throw new Error('invalid_claim_choice');
    selections.push({ fact_id: chosenId, reason: reasons[key] });
    if (slot.state === 'differing_literals_require_review') {
      const rejected = slot.candidate_fact_ids.filter(id => id !== chosenId).map(id => ({
        fact_id: id, reason: rejectedReasons[`${key}:${id}`],
      }));
      if (!printable(resolutionReasons[key]) || resolutionReasons[key].length > 256 ||
          rejected.some(item => !printable(item.reason) || item.reason.length > 256 ||
            item.reason.length < 3) || resolutionReasons[key].length < 3)
        throw new Error('conflict_reasons_required');
      conflict_resolutions.push({ property: slot.property, attribute: slot.attribute,
        selected_fact_id: chosenId, reason: resolutionReasons[key], rejected });
    }
  }
  return { review_selection: reviewSelection,
    expected_review_policy_sha256: facts.result_sha256,
    expected_policy_result_fingerprint: facts.policy_report.result_fingerprint,
    selections, conflict_resolutions };
}

export function validateComposition(value, request, facts) {
  const candidates = new Map((facts?.policy_report?.candidates || []).map(item =>
    [item.fact_id, item]));
  const expectedSelections = [...(request?.selections || [])].sort((a, b) =>
    compareSlots(candidates.get(a.fact_id), candidates.get(b.fact_id)));
  const expectedResolutions = [...(request?.conflict_resolutions || [])].map(item => ({
    ...item, scope: 'acknowledged_claim_alternatives_only',
    rejected: [...item.rejected].sort((a, b) => a.fact_id.localeCompare(b.fact_id)),
  })).sort(compareSlots);
  if (!object(value) || value.contract_version !== 1 ||
      value.scope !== 'current_selected_review_claims_editorial_preview_only' ||
      value.display_contract !== 'top_level_proposed_wording_only' ||
      !['blocked', 'editorial_candidate_requires_review'].includes(value.state) ||
      !isSha256(value.result_sha256) || value.requires_reverification !== true ||
      value.approved_final_text !== null || value.changed !== false || !allFalse(value) ||
      !Array.isArray(value.blockers) || !Array.isArray(value.original_name_claims) ||
      !object(value.review_policy_preview) ||
      value.review_policy_preview.result_sha256 !== facts?.result_sha256 ||
      !exactJson(value.review_policy_preview, facts) ||
      !object(value.claim_composition) ||
      !Array.isArray(value.claim_composition.blockers) ||
      value.claim_composition.approved_final_text !== null ||
      !exactJson(value.claim_composition.selections, expectedSelections) ||
      !exactJson(value.claim_composition.conflict_resolutions, expectedResolutions))
    return false;
  if ((facts.identity_conflicts.length > 0 &&
        !value.blockers.includes('identity_claims_require_review')) ||
      (facts.review_bundle.unselected_matching_receipt_sha256s.length > 0 &&
        !value.blockers.includes('review_selection_incomplete'))) return false;
  if (value.blockers.some(blocker => !printable(blocker) || blocker.length > 128) ||
      value.original_name_claims.some(item => !object(item) || !isSha256(item.fact_id) ||
        !printable(item.literal) || !object(item.source) || !sourceKinds.has(item.source.kind) ||
        !['candidate_requires_review', 'excluded'].includes(item.policy_state) ||
        !Array.isArray(item.policy_reasons) || item.policy_reasons.some(reason => !printable(reason))))
    return false;
  return value.state === 'blocked' ? value.proposed_wording === null &&
    value.blockers.length > 0 : value.blockers.length === 0 &&
    facts.identity_conflicts.length === 0 &&
    facts.review_bundle.unselected_matching_receipt_sha256s.length === 0 &&
    value.claim_composition.blockers.length === 0 &&
    value.claim_composition.proposed_wording === value.proposed_wording &&
    printable(value.proposed_wording) && Array.from(value.proposed_wording).length <= 512;
}

const observationKeys = [
  'contract_version', 'scope', 'preview_contract_version', 'preview_scope',
  'composer_contract_version', 'composer_version', 'composer_scope',
  'formatter_version', 'policy_contract_version', 'policy_version', 'policy_scope',
  'dataset_id', 'dataset_sha256', 'preflight_fingerprint',
  'target_goods_item_number', 'target_sha256', 'review_ledger_revision',
  'review_ledger_sha256', 'selected_review_receipt_sha256s',
  'review_bundle_result_sha256', 'review_policy_result_sha256',
  'policy_result_fingerprint', 'composition_result_sha256', 'wording_sha256',
];
const choiceEntryKeys = ['scope', 'schema', 'revision', 'request', 'record_id',
  'draft_id', 'client_id', 'actor_id', 'recorded_at', 'intent_sha256',
  'observation', 'observation_sha256', 'receipt_sha256'];
const choiceRequestKeys = ['contract_version', 'request_id', 'expected_revision',
  'expected_composition_sha256', 'composition', 'reason'];
function validHistoricalObservation(observation, request) {
  const composition = request?.composition;
  const selection = composition?.review_selection;
  const selected = observation?.selected_review_receipt_sha256s;
  return exactKeys(observation, observationKeys) &&
    observation.contract_version === 1 &&
    observation.scope === 'current_editorial_candidate_reference_only' &&
    observation.preview_contract_version === 1 &&
    observation.preview_scope === 'current_selected_review_claims_editorial_preview_only' &&
    observation.composer_contract_version === 1 && observation.composer_version === 2 &&
    observation.composer_scope === 'acknowledged_claim_alternatives_only' &&
    observation.formatter_version === 1 && observation.policy_contract_version === 1 &&
    observation.policy_version === 2 &&
    observation.policy_scope === 'unverified_description_fact_claims' &&
    id(observation.dataset_id) && observation.dataset_id === selection?.expected_dataset_id &&
    isSha256(observation.dataset_sha256) &&
    observation.dataset_sha256 === selection.expected_dataset_sha256 &&
    isSha256(observation.preflight_fingerprint) &&
    observation.preflight_fingerprint === selection.expected_preflight_fingerprint &&
    id(observation.target_goods_item_number) &&
    observation.target_goods_item_number === selection.target_goods_item_number &&
    isSha256(observation.target_sha256) &&
    observation.target_sha256 === selection.expected_target_sha256 &&
    Number.isSafeInteger(observation.review_ledger_revision) &&
    observation.review_ledger_revision === selection.expected_ledger_revision &&
    isSha256(observation.review_ledger_sha256) &&
    Array.isArray(selected) && selected.length >= 1 && selected.length <= 20 &&
    selected.every(isSha256) && new Set(selected).size === selected.length &&
    Array.isArray(selection.receipt_sha256s) &&
    selected.length === selection.receipt_sha256s.length &&
    selected.every(receipt => selection.receipt_sha256s.includes(receipt)) &&
    ['review_bundle_result_sha256', 'review_policy_result_sha256',
      'policy_result_fingerprint', 'composition_result_sha256', 'wording_sha256']
      .every(key => isSha256(observation[key])) &&
    observation.review_policy_result_sha256 === composition.expected_review_policy_sha256 &&
    observation.policy_result_fingerprint === composition.expected_policy_result_fingerprint &&
    observation.composition_result_sha256 === request.expected_composition_sha256;
}

export function validateChoiceLedger(value, draftId) {
  if (!object(value) || value.contract_version !== 1 ||
      value.scope !== 'description_editorial_choice_record_only' ||
      value.state !== 'historical_untrusted' || !Number.isInteger(value.revision) ||
      value.revision < 0 || value.revision > 20 || !Array.isArray(value.entries) ||
      value.entries.length !== value.revision || value.proposed_wording !== null ||
      value.approved_final_text !== null || value.requires_reverification !== true ||
      (value.changed !== false && value.changed !== true) ||
      typeof value.replayed !== 'boolean' || !allFalse(value)) return false;
  return value.entries.every((entry, index) => exactKeys(entry, choiceEntryKeys) &&
    entry.scope === 'description_editorial_choice_record_only' &&
    typeof entry.schema === 'string' && /^[a-z_][a-z0-9_]{0,62}$/.test(entry.schema) &&
    entry.revision === index + 1 && entry.draft_id === draftId && id(entry.client_id) &&
    id(entry.record_id) && id(entry.actor_id) &&
    typeof entry.recorded_at === 'string' && Number.isFinite(Date.parse(entry.recorded_at)) &&
    isSha256(entry.receipt_sha256) &&
    exactKeys(entry.request, choiceRequestKeys) && entry.request.contract_version === 1 &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(entry.request.request_id) &&
    entry.request.expected_revision === index &&
    isSha256(entry.request.expected_composition_sha256) &&
    printable(entry.request.reason) && entry.request.reason.length >= 3 &&
    entry.request.reason.length <= 1000 &&
    isSha256(entry.intent_sha256) && isSha256(entry.observation_sha256) &&
    validHistoricalObservation(entry.observation, entry.request) &&
    !Object.hasOwn(entry.observation, 'proposed_wording'));
}

export function buildChoiceRequest(uuid, ledger, draftId, compositionRequest, compositionPreview, reason) {
  if (typeof uuid !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(uuid) ||
      !validateChoiceLedger(ledger, draftId) ||
      !validateComposition(compositionPreview, compositionRequest,
                           compositionPreview?.review_policy_preview) ||
      compositionPreview.state !== 'editorial_candidate_requires_review' ||
      !printable(reason) || reason.length < 3 || reason.length > 1000)
    throw new Error('invalid_choice_request');
  return { contract_version: 1, request_id: uuid, expected_revision: ledger.revision,
    expected_composition_sha256: compositionPreview.result_sha256,
    composition: compositionRequest, reason };
}

export function validateChoiceFreshness(value, receipt) {
  if (!object(value) || value.contract_version !== 1 ||
      value.scope !== 'description_editorial_choice_record_only' ||
      value.receipt_sha256 !== receipt || !isSha256(receipt) ||
      value.historical_choice_recorded !== true ||
      !['stale_or_unavailable', 'current_editorial_candidate_requires_review'].includes(value.state) ||
      value.approved_final_text !== null || value.requires_reverification !== true ||
      value.changed !== false || !allFalse(value)) return false;
  return value.state === 'stale_or_unavailable' ? value.proposed_wording === null :
    printable(value.proposed_wording) && Array.from(value.proposed_wording).length <= 512;
}

export function canRetryPendingChoice(pending, draftId, recordId) {
  return object(pending) && pending.draftId === draftId && pending.recordId === recordId &&
    object(pending.payload) && typeof pending.payload.request_id === 'string';
}

const definite = new Set(['description_choice_request_reused', 'description_choice_revision_changed',
  'description_choice_composition_stale', 'description_choice_composition_blocked',
  'description_choice_changed_during_record']);
export function isDefiniteChoiceRejection(error) {
  if (!object(error)) return false;
  if ([400, 403, 404, 422].includes(error.status)) return true;
  return error.status === 409 && typeof error.detail?.detail === 'string' &&
    definite.has(error.detail.detail);
}

export { slotKey };
