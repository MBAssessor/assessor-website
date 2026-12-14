const uuid = value => typeof value === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value);
const sha = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const positive = value => Number.isSafeInteger(value) && value > 0;
const text = (value, min, max) => typeof value === 'string' && value.trim().length >= min && value.length <= max && !/[\p{C}\p{Zl}\p{Zp}]/u.test(value);
const canonical = value => JSON.stringify(value, (_, item) => item && typeof item === 'object' && !Array.isArray(item)
  ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item);

// A prior uncertain write keeps its exact UUID even if a later retry conflicts.
export function retainManualPending(error, previouslyUncertain) {
  return previouslyUncertain || ![409,422].includes(error?.status);
}

export function validManualRequest(value, fields) {
  const keys = ['request_id', 'expected_revision', 'expected_source_fingerprint', 'values', 'knowledge_basis', 'reason', 'attested_known_information'];
  if (!value || Object.keys(value).length !== keys.length || keys.some(key => !Object.hasOwn(value,key)) ||
      !uuid(value.request_id) || !Number.isSafeInteger(value.expected_revision) || value.expected_revision < 0 || value.expected_revision > 1000 ||
      !sha(value.expected_source_fingerprint) || value.attested_known_information !== true ||
      !text(value.knowledge_basis,3,1000) || !text(value.reason,3,1000) ||
      !Array.isArray(fields) || fields.length < 1 || fields.length > 20 || new Set(fields).size !== fields.length ||
      !Array.isArray(value.values) || value.values.length !== fields.length) return false;
  const seen = new Set();
  for (const item of value.values) {
    if (!item || Object.keys(item).length !== 2 || !fields.includes(item.field) || seen.has(item.field) ||
        !text(item.value,1,1000)) return false;
    seen.add(item.field);
  }
  return seen.size === fields.length;
}

export function buildManualRequest(id, revision, fingerprint, fields, values, knowledgeBasis, reason, consent) {
  const request = { request_id:id, expected_revision:revision, expected_source_fingerprint:fingerprint,
    values:fields.map(field => ({field,value:values[field] ?? ''})), knowledge_basis:knowledgeBasis,
    reason, attested_known_information:consent };
  if (!validManualRequest(request, fields)) throw Error('manual_answer_invalid');
  return request;
}

export function findManualAcknowledgement(ledger, request, { draftId, questionId, fields }) {
  if (!validManualRequest(request,fields) || !positive(draftId) || !uuid(questionId) ||
      !ledger || ledger.sent !== false || ledger.applied_to_declaration !== false ||
      !Number.isSafeInteger(ledger.revision) || ledger.revision < 0 || !Array.isArray(ledger.items) || ledger.items.length > 30)
    throw Error('manual_answer_response_invalid');
  let found = null;
  for (const item of ledger.items) {
    if (!item || !Array.isArray(item.answer_history ?? [])) throw Error('manual_answer_response_invalid');
    const answers = [item.answer, ...(item.answer_history ?? []).map(entry => entry?.answer)].filter(Boolean);
    for (const answer of answers) {
      if (answer.request_id !== request.request_id) continue;
      if (found || item.id !== questionId || canonical(item.fields) !== canonical(fields) || answer.question_id !== questionId || answer.draft_id !== draftId ||
          !positive(answer.client_id) || !positive(answer.bound_by) ||
          answer.binding !== 'manual_operator_attestation' || answer.source_kind !== 'manual_operator_attestation' ||
          !sha(answer.answer_sha256) || !sha(answer.intent_sha256) ||
          answer.source_fingerprint !== request.expected_source_fingerprint ||
          canonical(answer.request) !== canonical(request) || canonical(answer.values) !== canonical(request.values) ||
          answer.text !== request.values.map(entry => `${entry.field}: ${entry.value}`).join('\n'))
        throw Error('manual_answer_ack_mismatch');
      found = answer;
    }
  }
  return found;
}
