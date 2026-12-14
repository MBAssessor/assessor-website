const sha = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const fields = new Set(['quantity', 'unit_price', 'line_amount', 'net_weight', 'gross_weight']);

export function validLineChoiceState(value, fingerprint) {
  return object(value) && sha(fingerprint) && value.line_evidence_fingerprint === fingerprint &&
    Number.isInteger(value.revision) && value.revision >= 0 && value.requires_review === true &&
    value.ready_for_submission === false && value.handoff_available === false && Array.isArray(value.entries) &&
    value.entries.length <= 200 && value.entries.every(entry => object(entry) && ['current', 'stale'].includes(entry.state) &&
      object(entry.receipt) && Array.isArray(entry.receipt.choices) && entry.receipt.choices.length > 0 &&
      entry.receipt.choices.length <= 20 && entry.receipt.choices.every(choice => object(choice) &&
        typeof choice.field === 'string' && fields.has(choice.field) && typeof choice.raw_value === 'string' &&
        choice.raw_value.length <= 1000 && typeof choice.decimal_value === 'string' &&
        /^[0-9]{1,16}(?:\.[0-9]{1,6})?$/.test(choice.decimal_value) &&
        ['integer_exact', 'decimal_dot', 'decimal_comma'].includes(choice.notation) &&
        typeof choice.reason === 'string' && choice.reason.length >= 3 && choice.reason.length <= 1000 &&
        object(choice.source) && Number.isInteger(choice.source.document_id) && choice.source.document_id > 0 &&
        Number.isInteger(choice.column) && choice.column > 0 &&
        (choice.coordinate === undefined || (typeof choice.coordinate === 'string' && choice.coordinate.length <= 32))));
}

export function lineChoicePayload(input, requestId) {
  if (!input || !sha(input.candidateId) || !sha(input.observationId) || !sha(input.fingerprint) ||
      !Number.isInteger(input.revision) || input.revision < 0 || input.reviewed !== true ||
      !['integer_exact', 'decimal_dot', 'decimal_comma'].includes(input.notation) ||
      typeof input.reason !== 'string' || input.reason.trim().length < 3 || input.reason.trim().length > 1000 ||
      /[\u0000-\u001f\u007f\ud800-\udfff]/u.test(input.reason) ||
      typeof requestId !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(requestId)) {
    throw new Error('line_choice_review_required');
  }
  return {request_id: requestId, expected_revision: input.revision,
    expected_line_evidence_fingerprint: input.fingerprint, reviewed_values: true,
    selections: [{candidate_id: input.candidateId, observation_id: input.observationId,
      notation: input.notation, reason: input.reason.trim()}]};
}
