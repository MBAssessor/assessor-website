// Synthetic contract-shaped responses for focused helper tests and local browser QA.
export function makeEditorialFixtures() {
  const h = value => value.repeat(64);
  const A = h('a'), B = h('b'), C = h('c'), D = h('d'), E = h('e'), F = h('f');
  const draftId = 2, recordId = 7;
  const preflight = { record_id: recordId, dataset_id: 9, dataset_sha256: A,
    fingerprint: B };
  const target = { goods_item_number: 1, path: '/Declaration/GoodsShipment[1]/GoodsItem[1]',
    description: 'Current saved description', target_sha256: C };
  const targets = { record_id: recordId, dataset_id: 9, dataset_sha256: A,
    preflight_fingerprint: B, targets: [target], changed: false, approved: false,
    ready_for_submission: false };
  const contentFlags = { changed: false, same_item_verified: false,
    source_role_verified: false, semantic_fact_verified: false,
    source_evidence_verified: false, approved: false, eligible_for_mapping: false,
    business_rules_checked: false, ready_for_submission: false, handoff_available: false };
  const previewFlags = { ...contentFlags, source_change_history_verified: false,
    context_change_history_verified: false, protection_verified: false };
  const content = { contract_version: 1, receipt_sha256: D, draft_id: draftId,
    client_id: 4, ingest_id: 5, document_id: 3, original_sha256: A,
    extraction_sha256: B, document_context_sha256: C, method: 'utf8_text',
    has_extraction_warnings: false, quote: 'Steel housing', literal: 'Steel housing',
    location: { kind: 'extraction_text', start: 0, end: 13 }, content_verified: true,
    ...contentFlags };
  const evidence = { kind: 'text', request: { document_id: 3,
    expected_original_sha256: A, expected_extraction_sha256: B,
    start: 0, end: 13, quote: 'Steel housing', literal: 'Steel housing' } };
  const link = { contract_version: 3, expected_dataset_id: 9,
    expected_dataset_sha256: A, expected_preflight_fingerprint: B,
    target_goods_item_number: 1, expected_target_sha256: C,
    expected_content_receipt_sha256: D, expected_revision_receipt_sha256: A,
    expected_context_receipt_sha256: B, property: 'name', attribute: null,
    claimed_source_kind: 'invoice', evidence };
  const content_revision = { contract_version: 1,
    scope: 'content_with_observed_ingest_revision_only', content,
    requires_reverification: true, protection_verified: false,
    source_change_history_verified: false, approved: false, eligible_for_mapping: false };
  const content_context = { contract_version: 1,
    scope: 'content_with_observed_document_context_only', content,
    requires_reverification: true, protection_verified: false,
    source_change_history_verified: false, context_change_history_verified: false,
    approved: false, eligible_for_mapping: false };
  const link_receipt = { contract_version: 3,
    scope: 'saved_item_ingest_context_description_link_preview',
    state: 'awaiting_review_with_observed_ingest_and_context', draft_id: draftId,
    record_id: recordId, dataset_id: 9, dataset_sha256: A,
    preflight_fingerprint: B, target, property: 'name', attribute: null,
    claimed_source_kind: 'invoice', content, content_revision, content_context,
    content_revision_sha256: A, content_context_sha256: B, fingerprint: C,
    requires_reverification: true, ...previewFlags };
  const reviewRequest = { request_id: '123e4567-e89b-42d3-a456-426614174001',
    expected_revision: 0, expected_link_fingerprint: C, link,
    reviewed_correspondence: true, correspondence_reason: 'Checked item identity',
    reviewed_source_role: true, source_role_reason: 'Checked invoice role',
    reviewed_property: true, property_reason: 'Checked name literal' };
  const reviewEntry = { scope: 'description_ingest_context_correspondence_role_property_review_only',
    draft_id: draftId, record_id: recordId, actor_id: 8, client_id: 4,
    revision: 1, receipt_sha256: E, link_receipt_sha256: F,
    recorded_at: '2026-10-20T12:00:00+00:00', request: reviewRequest,
    link_receipt };
  const ledger = { contract_version: 3,
    scope: 'description_ingest_context_correspondence_role_property_review_only',
    revision: 1, entries: [reviewEntry], requires_freshness_check: true,
    approved: false, source_change_history_verified: false,
    context_change_history_verified: false, protection_verified: false,
    eligible_for_mapping: false, business_rules_checked: false,
    ready_for_submission: false, handoff_available: false };
  const selection = { expected_ledger_revision: 1, expected_dataset_id: 9,
    expected_dataset_sha256: A, expected_preflight_fingerprint: B,
    target_goods_item_number: 1, expected_target_sha256: C, receipt_sha256s: [E] };
  const trustFlags = { protection_verified: false, source_change_history_verified: false,
    context_change_history_verified: false, same_item_verified: false,
    source_role_verified: false, semantic_fact_verified: false,
    source_evidence_verified: false, description_sufficiency_assessed: false,
    complete: false, approved: false, changed: false, eligible_for_mapping: false,
    business_rules_checked: false, ready_for_submission: false, handoff_available: false };
  const bundle = { contract_version: 1,
    scope: 'selected_v3_description_review_current_observations_only',
    schema: 'synthetic', draft_id: draftId, client_id: 4, record_id: recordId,
    dataset_id: 9, dataset_sha256: A, preflight_fingerprint: B, target,
    ledger_revision: 1, ledger_sha256: A, selected_entries: [reviewEntry],
    observations: [], unselected_matching_receipt_sha256s: [], selection_exhaustive: false,
    result_sha256: B, requires_reverification: true, ...trustFlags };
  const source = { kind: 'invoice', source_key: `doc:3:review:${E}`, version: F,
    original_sha256: A, extraction_sha256: B,
    location: { kind: 'extraction_text', locator: 'unicode:0:13', page: null },
    quote: 'Steel housing', claimed_current: true, article: null, model: null,
    same_item_review_claimed: true, catalogue_identity_review_claimed: false,
    catalogue_freshness_review_claimed: false, question_id: null,
    question_item_key: null, question_property: null, question_attribute: null,
    answer_review_claimed: false };
  const candidate = { fact_id: D, property: 'name', attribute: null,
    literal: 'Steel housing', source, policy_state: 'candidate_requires_review',
    policy_reasons: [], source_evidence_verified: false,
    approved: false, eligible_for_mapping: false };
  const policy_report = { contract_version: 1, policy_version: 2,
    scope: 'unverified_description_fact_claims',
    item: { item_key: 'record:7:dataset:9:goods:1', article: null, model: null },
    candidates: [candidate], properties: [{ property: 'name', attribute: null,
      preferred_source_kind: 'invoice', candidate_fact_ids: [D],
      preferred_fact_ids: [D], excluded_fact_ids: [], distinct_literals: ['Steel housing'],
      state: 'observed_requires_review', selected_fact_id: null, approved: false }],
    warnings: [], input_fingerprint: E, original_name_fact_ids: [D],
    proposed_wording: null, approved_final_text: null, source_evidence_verified: false,
    description_sufficiency_assessed: false, complete: false, approved: false,
    changed: false, eligible_for_mapping: false, business_rules_checked: false,
    ready_for_submission: false, handoff_available: false, result_fingerprint: F };
  const provenance = { review_receipt_sha256: E, link_receipt_sha256: F,
    document_id: 3, verified_content_location_observation: content.location,
    review_actor_id: 8, review_recorded_at: reviewEntry.recorded_at,
    correspondence_reason: reviewRequest.correspondence_reason,
    source_role_reason: reviewRequest.source_role_reason,
    property_reason: reviewRequest.property_reason,
    reviewed_correspondence_claimed: true, reviewed_source_role_claimed: true,
    reviewed_property_claimed: true };
  const facts = { contract_version: 1, scope: 'selected_review_claims_policy_preview_only',
    review_bundle: bundle, policy_input: { item: policy_report.item,
      facts: [{ property: 'name', attribute: null, literal: 'Steel housing', source }] },
    policy_report, fact_provenance: { [D]: provenance }, identity_observations: [],
    identity_conflicts: [], requires_reverification: true, result_sha256: C,
    proposed_wording: null, approved_final_text: null, ...trustFlags };
  const compositionRequest = { review_selection: selection,
    expected_review_policy_sha256: C, expected_policy_result_fingerprint: F,
    selections: [{ fact_id: D, reason: 'Explicit name selection' }],
    conflict_resolutions: [] };
  const claimComposition = { contract_version: 1, composition_version: 2,
    scope: 'acknowledged_claim_alternatives_only', selections: compositionRequest.selections,
    conflict_resolutions: [], blockers: [], proposed_wording: 'Steel housing',
    approved_final_text: null, original_name_claims: [{ fact_id: D,
      literal: 'Steel housing', source, policy_state: 'candidate_requires_review',
      policy_reasons: [] }], formatting_only: { formatter_version: 1 } };
  const composition = { contract_version: 1,
    scope: 'current_selected_review_claims_editorial_preview_only',
    display_contract: 'top_level_proposed_wording_only',
    state: 'editorial_candidate_requires_review', review_policy_preview: facts,
    claim_composition: claimComposition,
    original_name_claims: claimComposition.original_name_claims,
    proposed_wording: 'Steel housing', blockers: [], approved_final_text: null,
    requires_reverification: true, result_sha256: D, ...trustFlags };
  const emptyChoiceLedger = { contract_version: 1,
    scope: 'description_editorial_choice_record_only', state: 'historical_untrusted',
    revision: 0, entries: [], changed: false, replayed: false,
    proposed_wording: null, approved_final_text: null,
    requires_reverification: true, ...trustFlags };
  const choiceRequest = { contract_version: 1,
    request_id: '123e4567-e89b-42d3-a456-426614174002', expected_revision: 0,
    expected_composition_sha256: D, composition: compositionRequest,
    reason: 'Explicit editorial choice' };
  const choiceEntry = { scope: 'description_editorial_choice_record_only',
    schema: 'synthetic', revision: 1, request: choiceRequest,
    record_id: recordId, draft_id: draftId, client_id: 4, actor_id: 8,
    recorded_at: reviewEntry.recorded_at, intent_sha256: A,
    observation: { contract_version: 1, scope: 'current_editorial_candidate_reference_only',
      preview_contract_version: 1,
      preview_scope: 'current_selected_review_claims_editorial_preview_only',
      composer_contract_version: 1, composer_version: 2,
      composer_scope: 'acknowledged_claim_alternatives_only', formatter_version: 1,
      policy_contract_version: 1, policy_version: 2,
      policy_scope: 'unverified_description_fact_claims', dataset_id: 9,
      dataset_sha256: A, preflight_fingerprint: B,
      target_goods_item_number: 1, target_sha256: C,
      review_ledger_revision: 1, review_ledger_sha256: A,
      selected_review_receipt_sha256s: [E], review_bundle_result_sha256: B,
      review_policy_result_sha256: C, policy_result_fingerprint: F,
      composition_result_sha256: D, wording_sha256: B }, observation_sha256: C,
    receipt_sha256: F };
  const choiceLedger = { ...emptyChoiceLedger, revision: 1, entries: [choiceEntry] };
  const freshness = { contract_version: 1,
    scope: 'description_editorial_choice_record_only',
    state: 'current_editorial_candidate_requires_review', receipt_sha256: F,
    historical_choice_recorded: true, proposed_wording: 'Steel housing',
    approved_final_text: null, requires_reverification: true, ...trustFlags };
  return { draftId, preflight, targets, ledger, selection, facts,
    compositionRequest, composition, emptyChoiceLedger, choiceRequest,
    choiceLedger, freshness };
}
