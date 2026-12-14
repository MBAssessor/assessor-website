// Pure, fail-closed helpers for the staff's scoped description review.
const sha = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const id = value => Number.isSafeInteger(value) && value > 0;
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const falseFlags = (value, keys) => object(value) && keys.every(key => value[key] === false);
const commonFlags = ['changed', 'approved', 'ready_for_submission'];
const reviewFlags = ['approved', 'eligible_for_mapping', 'business_rules_checked', 'ready_for_submission', 'handoff_available', 'source_change_history_verified', 'context_change_history_verified', 'protection_verified'];
const previewFlags = ['changed', 'same_item_verified', 'source_role_verified', 'semantic_fact_verified', 'source_evidence_verified', ...reviewFlags];
const contentFlags = ['source_role_verified', 'same_item_verified', 'semantic_fact_verified', 'source_evidence_verified',
  'approved', 'changed', 'eligible_for_mapping', 'business_rules_checked', 'ready_for_submission', 'handoff_available'];
const printable = value => typeof value === 'string' && value.trim().length > 0 && !/[\u0000-\u001f\u007f-\u009f]/u.test(value) && !/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/u.test(value);

export const DESCRIPTION_PROPERTIES = ['name', 'article', 'model', 'material', 'composition', 'specification', 'purpose', 'packaging'];
export const DESCRIPTION_SOURCE_ROLES = ['invoice', 'manufacturer_spec', 'packing'];
export const isSha256 = sha;
export function canRetryPending(pending, draftId, recordId) {
  return object(pending) && pending.draftId === draftId && pending.recordId === recordId &&
    object(pending.payload) && typeof pending.payload.request_id === 'string';
}
const definiteConflicts = new Set([
  'description_context_review_ledger_invalid', 'description_context_review_schema_invalid',
  'description_context_review_isolation_unavailable', 'description_context_review_request_reused',
  'description_context_review_revision_changed', 'description_context_review_link_stale',
  'description_context_review_link_invalid', 'description_context_link_isolation_unavailable',
  'description_context_link_source_stale', 'description_context_link_ingest_stale',
  'description_context_link_context_stale', 'description_context_link_dataset_stale',
  'description_link_dataset_stale', 'description_link_target_stale', 'description_link_content_stale',
  'description_link_changed_during_preview',
]);
export function isDefiniteReviewRejection(error) {
  if (!object(error)) return false;
  if ([400, 403, 404, 422].includes(error.status)) return true;
  return error.status === 409 && typeof error.detail?.detail === 'string' &&
    definiteConflicts.has(error.detail.detail);
}
export function exactJson(a, b) {
  const normalize = value => Array.isArray(value) ? value.map(normalize) : object(value)
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, normalize(value[key])])) : value;
  try { return JSON.stringify(normalize(a)) === JSON.stringify(normalize(b)); }
  catch { return false; }
}

export function validateDocuments(value) {
  if (!object(value) || value.contract_version !== 3 || value.scope !== 'description_verified_text_documents' ||
      !Array.isArray(value.documents) || value.documents.length > 30 || !sha(value.documents_sha256) ||
      value.requires_reverification !== true || !falseFlags(value, ['changed', 'approved', 'source_evidence_verified', 'business_rules_checked', 'ready_for_submission', 'handoff_available'])) return false;
  let total = 0;
  const seen = new Set();
  return value.documents.every(doc => {
    if (!object(doc) || !id(doc.document_id) || seen.has(doc.document_id) ||
        !printable(doc.filename) || doc.filename.length > 255 || typeof doc.available !== 'boolean' ||
        doc.content_verified !== doc.available) return false;
    seen.add(doc.document_id);
    if (!doc.available) return doc.unavailable_reason === 'document_text_unavailable' &&
      ['original_sha256', 'extraction_sha256', 'method', 'text', 'has_extraction_warnings'].every(key => doc[key] === null);
    total += Array.from(doc.text || '').length;
    return sha(doc.original_sha256) && sha(doc.extraction_sha256) && typeof doc.method === 'string' &&
      typeof doc.text === 'string' && Array.from(doc.text).length <= 100000 && total <= 200000 &&
      typeof doc.has_extraction_warnings === 'boolean' && doc.unavailable_reason === null;
  });
}

export function validateTargets(value, preflight) {
  if (!object(value) || !object(preflight) || !id(value.record_id) || value.record_id !== preflight.record_id ||
      !id(value.dataset_id) || value.dataset_id !== preflight.dataset_id ||
      !sha(value.dataset_sha256) || value.dataset_sha256 !== preflight.dataset_sha256 ||
      !sha(value.preflight_fingerprint) || value.preflight_fingerprint !== preflight.fingerprint ||
      !falseFlags(value, commonFlags) || !Array.isArray(value.targets) || value.targets.length > 99999) return false;
  const seen = new Set();
  return value.targets.every(target => {
    if (!object(target) || !id(target.goods_item_number) || target.goods_item_number > 99999 ||
        seen.has(target.goods_item_number) || !sha(target.target_sha256) ||
        typeof target.path !== 'string' || !target.path) return false;
    seen.add(target.goods_item_number);
    return true;
  });
}

export function captureTextSelection(text, utf16Start, utf16End, literal) {
  const displayed = typeof text === 'string' ? text.replace(/\r\n?/gu, '\n') : '';
  if (typeof text !== 'string' || !Number.isInteger(utf16Start) || !Number.isInteger(utf16End) ||
      utf16Start < 0 || utf16End > displayed.length || utf16End <= utf16Start ||
      typeof literal !== 'string' || !printable(literal) || Array.from(literal).length > 512) throw new Error('invalid_selection');
  const rawOffset = position => {
    let visual = 0;
    for (let raw = 0; raw < text.length; raw++) {
      if (visual === position) return raw;
      if (text[raw] === '\r' && text[raw + 1] === '\n') raw++;
      visual++;
    }
    if (visual === position) return text.length;
    throw new Error('invalid_selection');
  };
  const rawStart = rawOffset(utf16Start);
  const rawEnd = rawOffset(utf16End);
  const start = Array.from(text.slice(0, rawStart)).length;
  const end = Array.from(text.slice(0, rawEnd)).length;
  const quote = Array.from(text).slice(start, end).join('');
  if (!printable(quote) || Array.from(quote).length > 2000 || !quote.includes(literal) ||
      text.slice(rawStart, rawEnd) !== quote) throw new Error('invalid_selection');
  return { start, end, quote, literal };
}

export function captureUniqueLiteralLine(text, literal) {
  if (typeof text !== 'string' || typeof literal !== 'string' || !literal.trim() || /[\r\n]/u.test(literal)) throw new Error('invalid_literal');
  const displayed = text.replace(/\r\n?/gu, '\n');
  const at = displayed.indexOf(literal);
  if (at < 0 || displayed.indexOf(literal, at + 1) >= 0) throw new Error('ambiguous_literal');
  const start = displayed.lastIndexOf('\n', at - 1) + 1;
  const newline = displayed.indexOf('\n', at + literal.length);
  return captureTextSelection(text, start, newline < 0 ? displayed.length : newline, literal);
}

export function buildTextEvidence(document, selection) {
  if (!object(document) || document.available !== true || !id(document.document_id) ||
      !sha(document.original_sha256) || !sha(document.extraction_sha256) ||
      !object(selection) || !Number.isInteger(selection.start) || !Number.isInteger(selection.end) ||
      selection.start < 0 || selection.end <= selection.start || selection.end > 100000 ||
      !printable(selection.quote) || !printable(selection.literal) ||
      Array.from(selection.quote).length !== selection.end - selection.start ||
      Array.from(selection.quote).length > 2000 || Array.from(selection.literal).length > 512 ||
      !selection.quote.includes(selection.literal) ||
      Array.from(document.text || '').slice(selection.start, selection.end).join('') !== selection.quote) throw new Error('invalid_evidence');
  return { kind: 'text', request: { document_id: document.document_id,
    expected_original_sha256: document.original_sha256,
    expected_extraction_sha256: document.extraction_sha256,
    start: selection.start, end: selection.end, quote: selection.quote, literal: selection.literal } };
}

export function validateEvidence(value, evidence, draftId = null) {
  if (!object(value) || value.contract_version !== 3 || value.scope !== 'description_ingest_context_evidence_observation' ||
      !object(evidence) || evidence.kind !== 'text' || !object(value.content) ||
      !object(value.content_revision) || !object(value.content_context) ||
      !sha(value.content.receipt_sha256) || !sha(value.content_revision_sha256) || !sha(value.content_context_sha256) ||
      !exactJson(value.content_revision.content, value.content) ||
      !exactJson(value.content_context.content, value.content) ||
      value.content.document_id !== evidence.request.document_id ||
      value.content.original_sha256 !== evidence.request.expected_original_sha256 ||
      value.content.extraction_sha256 !== evidence.request.expected_extraction_sha256 ||
      value.content.quote !== evidence.request.quote || value.content.literal !== evidence.request.literal ||
      value.content.location?.kind !== 'extraction_text' ||
      value.content.location?.start !== evidence.request.start || value.content.location?.end !== evidence.request.end ||
      value.content.contract_version !== 1 || !id(value.content.client_id) || !id(value.content.draft_id) ||
      (draftId !== null && value.content.draft_id !== draftId) ||
      !id(value.content.ingest_id) || !sha(value.content.document_context_sha256) ||
      typeof value.content.method !== 'string' || typeof value.content.has_extraction_warnings !== 'boolean' ||
      !falseFlags(value.content, contentFlags) || value.content.content_verified !== true ||
      value.content_revision.contract_version !== 1 ||
      value.content_revision.scope !== 'content_with_observed_ingest_revision_only' ||
      value.content_revision.requires_reverification !== true ||
      !falseFlags(value.content_revision, ['protection_verified', 'source_change_history_verified', 'approved', 'eligible_for_mapping']) ||
      value.content_context.contract_version !== 1 ||
      value.content_context.scope !== 'content_with_observed_document_context_only' ||
      value.content_context.requires_reverification !== true ||
      !falseFlags(value.content_context, ['protection_verified', 'source_change_history_verified', 'context_change_history_verified', 'approved', 'eligible_for_mapping']) ||
      value.requires_reverification !== true ||
      !falseFlags(value, previewFlags)) return false;
  return true;
}

export function buildDescriptionLink(targets, target, evidence, observed, property, attribute, sourceRole) {
  if (!validateTargets(targets, { record_id: targets?.record_id, dataset_id: targets?.dataset_id,
      dataset_sha256: targets?.dataset_sha256, fingerprint: targets?.preflight_fingerprint }) ||
      !targets.targets.some(item => item.goods_item_number === target?.goods_item_number && item.target_sha256 === target.target_sha256) ||
      !validateEvidence(observed, evidence) || !DESCRIPTION_PROPERTIES.includes(property) ||
      !DESCRIPTION_SOURCE_ROLES.includes(sourceRole) ||
      (property === 'specification' ? !printable(attribute) || Array.from(attribute).length > 128 : attribute !== null)) throw new Error('invalid_link');
  return { contract_version: 3, expected_dataset_id: targets.dataset_id,
    expected_dataset_sha256: targets.dataset_sha256,
    expected_preflight_fingerprint: targets.preflight_fingerprint,
    target_goods_item_number: target.goods_item_number, expected_target_sha256: target.target_sha256,
    expected_content_receipt_sha256: observed.content.receipt_sha256,
    expected_revision_receipt_sha256: observed.content_revision_sha256,
    expected_context_receipt_sha256: observed.content_context_sha256,
    property, attribute, claimed_source_kind: sourceRole, evidence };
}

export function validatePreview(value, link, draftId, recordId) {
  return object(value) && value.contract_version === 3 && value.scope === 'saved_item_ingest_context_description_link_preview' &&
    value.state === 'awaiting_review_with_observed_ingest_and_context' && value.requires_reverification === true &&
    value.draft_id === draftId && value.record_id === recordId && value.dataset_id === link.expected_dataset_id &&
    value.dataset_sha256 === link.expected_dataset_sha256 && value.preflight_fingerprint === link.expected_preflight_fingerprint &&
    value.target?.goods_item_number === link.target_goods_item_number && value.target?.target_sha256 === link.expected_target_sha256 &&
    value.property === link.property && value.attribute === link.attribute && value.claimed_source_kind === link.claimed_source_kind &&
    value.content?.receipt_sha256 === link.expected_content_receipt_sha256 &&
    value.content?.quote === link.evidence?.request?.quote && value.content?.literal === link.evidence?.request?.literal &&
    value.content?.document_id === link.evidence?.request?.document_id &&
    value.content?.location?.kind === 'extraction_text' &&
    value.content?.location?.start === link.evidence?.request?.start && value.content?.location?.end === link.evidence?.request?.end &&
    falseFlags(value.content, contentFlags) && value.content.content_verified === true && value.content.draft_id === draftId &&
    value.content.document_context_sha256 && sha(value.content.document_context_sha256) &&
    exactJson(value.content_revision?.content, value.content) && exactJson(value.content_context?.content, value.content) &&
    value.content_revision?.contract_version === 1 && value.content_revision?.scope === 'content_with_observed_ingest_revision_only' &&
    value.content_revision?.requires_reverification === true &&
    falseFlags(value.content_revision, ['protection_verified', 'source_change_history_verified', 'approved', 'eligible_for_mapping']) &&
    value.content_context?.contract_version === 1 && value.content_context?.scope === 'content_with_observed_document_context_only' &&
    value.content_context?.requires_reverification === true &&
    falseFlags(value.content_context, ['protection_verified', 'source_change_history_verified', 'context_change_history_verified', 'approved', 'eligible_for_mapping']) &&
    value.content_revision_sha256 === link.expected_revision_receipt_sha256 && value.content_context_sha256 === link.expected_context_receipt_sha256 &&
    sha(value.fingerprint) && falseFlags(value, previewFlags);
}

export function validateLedger(value, draftId) {
  return object(value) && value.contract_version === 3 && value.scope === 'description_ingest_context_correspondence_role_property_review_only' &&
    Number.isInteger(value.revision) && value.revision >= 0 && value.revision <= 100 &&
    Array.isArray(value.entries) && value.entries.length === value.revision &&
    value.requires_freshness_check === true && falseFlags(value, reviewFlags) &&
    value.entries.every((entry, index) => {
      const request = entry?.request;
      const link = request?.link;
      const evidence = link?.evidence;
      return object(entry) && entry.scope === value.scope && entry.draft_id === draftId &&
        id(entry.record_id) && id(entry.actor_id) && id(entry.client_id) &&
        entry.revision === index + 1 && sha(entry.receipt_sha256) && sha(entry.link_receipt_sha256) &&
        typeof entry.recorded_at === 'string' && Number.isFinite(Date.parse(entry.recorded_at)) &&
        object(request) && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(request.request_id) &&
        request.expected_revision === index && sha(request.expected_link_fingerprint) &&
        request.reviewed_correspondence === true && request.reviewed_source_role === true && request.reviewed_property === true &&
        ['correspondence_reason', 'source_role_reason', 'property_reason'].every(key =>
          printable(request[key]) && Array.from(request[key]).length >= 3 && Array.from(request[key]).length <= 1000) &&
        object(link) && link.contract_version === 3 && id(link.expected_dataset_id) &&
        sha(link.expected_dataset_sha256) && sha(link.expected_preflight_fingerprint) &&
        id(link.target_goods_item_number) && sha(link.expected_target_sha256) &&
        sha(link.expected_content_receipt_sha256) && sha(link.expected_revision_receipt_sha256) &&
        sha(link.expected_context_receipt_sha256) && DESCRIPTION_PROPERTIES.includes(link.property) &&
        DESCRIPTION_SOURCE_ROLES.includes(link.claimed_source_kind) &&
        (link.property === 'specification' ? printable(link.attribute) : link.attribute === null) &&
        object(evidence) && ['text', 'cell'].includes(evidence.kind) && object(evidence.request) &&
        id(evidence.request.document_id) && sha(evidence.request.expected_original_sha256) &&
        sha(evidence.request.expected_extraction_sha256) &&
        printable(evidence.request.quote) && printable(evidence.request.literal) &&
        Array.from(evidence.request.quote).length <= 2048 && Array.from(evidence.request.literal).length <= 512 &&
        evidence.request.quote.includes(evidence.request.literal) &&
        (evidence.kind === 'text'
          ? Number.isInteger(evidence.request.start) && Number.isInteger(evidence.request.end) &&
            evidence.request.start >= 0 && evidence.request.end > evidence.request.start && evidence.request.end <= 100000 &&
            evidence.request.end - evidence.request.start === Array.from(evidence.request.quote).length
          : Number.isInteger(evidence.request.column) && evidence.request.column >= 1 && evidence.request.column <= 40 &&
            object(evidence.request.source) &&
            (evidence.request.source.kind === 'xlsx'
              ? printable(evidence.request.source.sheet) && evidence.request.source.sheet.length <= 255 &&
                Number.isInteger(evidence.request.source.row) && evidence.request.source.row >= 1 && evidence.request.source.row <= 1048576
              : evidence.request.source.kind === 'docx' &&
                typeof evidence.request.source.part === 'string' &&
                /^word\/(?:document|header[0-9]+|footer[0-9]+)\.xml$/.test(evidence.request.source.part) &&
                Number.isInteger(evidence.request.source.table) && evidence.request.source.table >= 1 && evidence.request.source.table <= 20000 &&
                Number.isInteger(evidence.request.source.row) && evidence.request.source.row >= 1 && evidence.request.source.row <= 20000)) &&
        object(entry.link_receipt) && entry.link_receipt.contract_version === 3 &&
        entry.link_receipt.scope === 'saved_item_ingest_context_description_link_preview' &&
        entry.link_receipt.fingerprint === request.expected_link_fingerprint &&
        entry.link_receipt.draft_id === draftId && entry.link_receipt.record_id === entry.record_id &&
        entry.link_receipt.property === link.property && entry.link_receipt.attribute === link.attribute &&
        entry.link_receipt.claimed_source_kind === link.claimed_source_kind &&
        entry.link_receipt.target?.goods_item_number === link.target_goods_item_number &&
        entry.link_receipt.target?.target_sha256 === link.expected_target_sha256 &&
        entry.link_receipt.content?.document_id === evidence.request.document_id &&
        entry.link_receipt.content?.quote === evidence.request.quote &&
        entry.link_receipt.content?.literal === evidence.request.literal &&
        entry.link_receipt.content?.receipt_sha256 === link.expected_content_receipt_sha256 &&
        entry.link_receipt.content_revision_sha256 === link.expected_revision_receipt_sha256 &&
        entry.link_receipt.content_context_sha256 === link.expected_context_receipt_sha256 &&
        falseFlags(entry.link_receipt.content, contentFlags) &&
        falseFlags(entry.link_receipt, previewFlags);
    });
}

export function buildReviewRequest(uuid, ledger, preview, link, acknowledgements, reasons) {
  if (typeof uuid !== 'string' || !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(uuid) ||
      !object(ledger) || !Number.isInteger(ledger.revision) || ledger.revision < 0 || ledger.revision >= 100 ||
      !sha(preview?.fingerprint) || !object(link) || link.contract_version !== 3 ||
      !object(acknowledgements) || !object(reasons)) throw new Error('invalid_review');
  const reasonKeys = ['correspondence_reason', 'source_role_reason', 'property_reason'];
  if (['reviewed_correspondence', 'reviewed_source_role', 'reviewed_property'].some(key => acknowledgements[key] !== true) ||
      reasonKeys.some(key => !printable(reasons[key]) || Array.from(reasons[key]).length < 3 || Array.from(reasons[key]).length > 1000)) throw new Error('invalid_review');
  return { request_id: uuid, expected_revision: ledger.revision, expected_link_fingerprint: preview.fingerprint,
    link, reviewed_correspondence: true, correspondence_reason: reasons.correspondence_reason,
    reviewed_source_role: true, source_role_reason: reasons.source_role_reason,
    reviewed_property: true, property_reason: reasons.property_reason };
}

export function validateFreshness(value, receipt) {
  return object(value) && value.contract_version === 3 && value.scope === 'description_ingest_context_correspondence_role_property_review_only' &&
    value.receipt_sha256 === receipt && sha(receipt) && value.review_recorded === true &&
    ['snapshot_matches_requires_history_review', 'stale', 'stale_or_unavailable', 'stale_dataset_history', 'history_unavailable'].includes(value.state) &&
    falseFlags(value, ['approved', 'changed', 'eligible_for_mapping', 'business_rules_checked', 'ready_for_submission', 'handoff_available',
      'source_change_history_verified', 'context_change_history_verified', 'protection_verified']);
}
