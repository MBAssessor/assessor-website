import test from 'node:test';
import assert from 'node:assert/strict';
import {
  captureTextSelection, captureUniqueLiteralLine, buildTextEvidence, buildDescriptionLink, buildReviewRequest,
  validateDocuments, validateTargets, validateEvidence, validatePreview, validateLedger,
  validateFreshness, canRetryPending, isDefiniteReviewRejection,
} from '../src/descriptionReview.js';

const H = 'a'.repeat(64);
const I = 'b'.repeat(64);
const J = 'c'.repeat(64);
const K = 'd'.repeat(64);
const preflight = { record_id: 7, dataset_id: 9, dataset_sha256: H, fingerprint: I };
const document = { document_id: 3, filename: 'invoice.pdf', available: true, unavailable_reason: null,
  original_sha256: H, extraction_sha256: I, method: 'pdf_text', text: 'A😀B prekė',
  has_extraction_warnings: false, content_verified: true };
const documents = { contract_version: 3, scope: 'description_verified_text_documents', documents: [document],
  documents_sha256: J, changed: false, approved: false, source_evidence_verified: false,
  business_rules_checked: false, ready_for_submission: false, handoff_available: false, requires_reverification: true };
const target = { goods_item_number: 1, path: 'GoodsItem[1]', target_sha256: J };
const targets = { record_id: 7, dataset_id: 9, dataset_sha256: H, preflight_fingerprint: I,
  targets: [target], changed: false, approved: false, ready_for_submission: false };
const flags = { changed: false, same_item_verified: false, source_role_verified: false,
  semantic_fact_verified: false, source_evidence_verified: false, source_change_history_verified: false,
  context_change_history_verified: false, protection_verified: false, approved: false,
  eligible_for_mapping: false, business_rules_checked: false, ready_for_submission: false,
  handoff_available: false };
const selection = captureTextSelection(document.text, 1, 4, '😀B');
const evidence = buildTextEvidence(document, selection);
const content = { contract_version: 1, receipt_sha256: K, draft_id: 2, client_id: 4, ingest_id: 5,
  document_id: 3, original_sha256: H, extraction_sha256: I, document_context_sha256: J,
  method: 'pdf_text', has_extraction_warnings: false, quote: '😀B', literal: '😀B',
  location: { kind: 'extraction_text', start: 1, end: 3 }, content_verified: true,
  changed: false, same_item_verified: false, source_role_verified: false, semantic_fact_verified: false,
  source_evidence_verified: false, approved: false, eligible_for_mapping: false,
  business_rules_checked: false, ready_for_submission: false, handoff_available: false };
const observed = { contract_version: 3, scope: 'description_ingest_context_evidence_observation',
  content, content_revision: { contract_version: 1, scope: 'content_with_observed_ingest_revision_only',
    content, requires_reverification: true, protection_verified: false,
    source_change_history_verified: false, approved: false, eligible_for_mapping: false }, content_revision_sha256: H,
  content_context: { contract_version: 1, scope: 'content_with_observed_document_context_only',
    content, requires_reverification: true, protection_verified: false, source_change_history_verified: false,
    context_change_history_verified: false, approved: false, eligible_for_mapping: false }, content_context_sha256: I,
  requires_reverification: true, ...flags };
const link = buildDescriptionLink(targets, target, evidence, observed, 'model', null, 'invoice');
const preview = { contract_version: 3, scope: 'saved_item_ingest_context_description_link_preview',
  state: 'awaiting_review_with_observed_ingest_and_context', draft_id: 2, record_id: 7,
  dataset_id: 9, dataset_sha256: H, preflight_fingerprint: I, target, property: 'model',
  attribute: null, claimed_source_kind: 'invoice', content,
  content_revision: observed.content_revision, content_context: observed.content_context,
  content_revision_sha256: H, content_context_sha256: I, fingerprint: J,
  requires_reverification: true, ...flags };
const ledger = { contract_version: 3, scope: 'description_ingest_context_correspondence_role_property_review_only',
  revision: 0, entries: [], requires_freshness_check: true, approved: false,
  source_change_history_verified: false, context_change_history_verified: false,
  protection_verified: false, eligible_for_mapping: false, business_rules_checked: false,
  ready_for_submission: false, handoff_available: false };

test('astral selection uses Unicode code points and preserves exact quote', () => {
  assert.deepEqual(selection, { start: 1, end: 3, quote: '😀B', literal: '😀B' });
  assert.deepEqual(evidence.request, { document_id: 3, expected_original_sha256: H,
    expected_extraction_sha256: I, start: 1, end: 3, quote: '😀B', literal: '😀B' });
  assert.throws(() => captureTextSelection('one\ntwo', 0, 7, 'one'));
  assert.throws(() => captureTextSelection(document.text, 1, 4, 'absent'));
  assert.deepEqual(captureTextSelection('a\r\nsteel', 2, 7, 'steel'),
    { start: 3, end: 8, quote: 'steel', literal: 'steel' });
  assert.deepEqual(captureTextSelection('a\rsteel', 2, 7, 'steel'),
    { start: 2, end: 7, quote: 'steel', literal: 'steel' });
  assert.deepEqual(captureTextSelection('😀\r\nsteel', 3, 8, 'steel'),
    { start: 3, end: 8, quote: 'steel', literal: 'steel' });
});

test('unique literal line preserves exact Unicode and CRLF offsets and rejects ambiguity', () => {
  const text = '😀 header\r\nProduct note: Steel housing grade S\r\nEnd';
  const picked = captureUniqueLiteralLine(text, 'Steel housing grade S');
  assert.deepEqual(picked, { start: 10, end: 45, quote: 'Product note: Steel housing grade S', literal: 'Steel housing grade S' });
  assert.equal(Array.from(text).slice(picked.start, picked.end).join(''), picked.quote);
  assert.deepEqual(captureUniqueLiteralLine('steel', 'steel'), { start: 0, end: 5, quote: 'steel', literal: 'steel' });
  for (const [source, literal] of [['steel\nsteel', 'steel'], ['steel steel', 'steel'], ['aaa', 'aa'], ['steel', ''], ['steel', ' '], ['steel', 'absent'], ['one\ntwo', 'one\ntwo']]) {
    assert.throws(() => captureUniqueLiteralLine(source, literal));
  }
  assert.throws(() => captureUniqueLiteralLine('x'.repeat(2001) + 'steel', 'steel'));
});

test('catalog and target validators fail closed on malformed scope, claims, and stale context', () => {
  assert.equal(validateDocuments(documents), true);
  assert.equal(validateDocuments({ ...documents, approved: true }), false);
  assert.equal(validateDocuments({ ...documents, scope: 'legacy' }), false);
  assert.equal(validateDocuments({ ...documents, documents: [{ ...document, text: 'x'.repeat(100001) }] }), false);
  assert.equal(validateTargets(targets, preflight), true);
  assert.equal(validateTargets(targets, { ...preflight, dataset_id: 10 }), false);
  assert.equal(validateTargets({ ...targets, targets: [{ ...target, target_sha256: 'bad' }] }, preflight), false);
});

test('evidence, link and preview keep exact optimistic receipts', () => {
  assert.equal(validateEvidence(observed, evidence), true);
  assert.equal(validateEvidence({ ...observed, content_context_sha256: 'bad' }, evidence), false);
  assert.equal(validateEvidence({ ...observed, approved: true }, evidence), false);
  assert.equal(validateEvidence({ ...observed, content: { ...content, approved: true } }, evidence), false);
  assert.equal(validateEvidence({ ...observed, content_context: { ...observed.content_context, approved: true } }, evidence), false);
  assert.equal(link.contract_version, 3);
  assert.equal(link.expected_content_receipt_sha256, K);
  assert.equal(link.expected_revision_receipt_sha256, H);
  assert.equal(link.expected_context_receipt_sha256, I);
  assert.throws(() => buildDescriptionLink(targets, { ...target, target_sha256: H }, evidence, observed, 'model', null, 'invoice'));
  assert.throws(() => buildDescriptionLink(targets, target, evidence, observed, 'specification', null, 'invoice'));
  assert.equal(validatePreview(preview, link, 2, 7), true);
  assert.equal(validatePreview({ ...preview, fingerprint: 'bad' }, link, 2, 7), false);
  assert.equal(validatePreview({ ...preview, approved: true }, link, 2, 7), false);
  assert.equal(validatePreview({ ...preview, content: { ...content, approved: true } }, link, 2, 7), false);
  assert.equal(validatePreview({ ...preview, dataset_id: 10 }, link, 2, 7), false);
});

test('review requires canonical UUID, three explicit checks and distinct valid reasons', () => {
  const uuid = '123e4567-e89b-42d3-a456-426614174000';
  const checks = { reviewed_correspondence: true, reviewed_source_role: true, reviewed_property: true };
  const reasons = { correspondence_reason: 'Ta pati prekė', source_role_reason: 'Sąskaitos antraštė', property_reason: 'Nurodytas modelis' };
  assert.equal(validateLedger(ledger, 2), true);
  const request = buildReviewRequest(uuid, ledger, preview, link, checks, reasons);
  assert.equal(request.request_id, uuid);
  assert.equal(request.expected_revision, 0);
  assert.equal(request.reviewed_property, true);
  assert.throws(() => buildReviewRequest('bad', ledger, preview, link, checks, reasons));
  assert.throws(() => buildReviewRequest(uuid, ledger, preview, link, { ...checks, reviewed_property: false }, reasons));
  assert.throws(() => buildReviewRequest(uuid, ledger, preview, link, checks, { ...reasons, property_reason: 'x' }));
  assert.equal(validateLedger({ ...ledger, approved: true }, 2), false);
  assert.equal(validateLedger({ ...ledger, revision: 1 }, 2), false);
  const entry = { scope: ledger.scope, draft_id: 2, record_id: 7, actor_id: 8, client_id: 4,
    revision: 1, receipt_sha256: H, link_receipt_sha256: I, recorded_at: '2026-10-20T12:00:00Z',
    request, link_receipt: preview };
  assert.equal(validateLedger({ ...ledger, revision: 1, entries: [entry] }, 2), true);
  assert.equal(validateLedger({ ...ledger, revision: 1, entries: [{ ...entry, request: { ...request, link: { ...link, evidence: null } } }] }, 2), false);
  assert.equal(validateLedger({ ...ledger, revision: 1, entries: [{ ...entry, request: { ...request, property_reason: {} } }] }, 2), false);
  const cellEvidence = { kind: 'cell', request: { document_id: 3, expected_original_sha256: H,
    expected_extraction_sha256: I, source: { kind: 'xlsx', sheet: 'Sąskaita', row: 2 },
    column: 1, quote: '😀B', literal: '😀B' } };
  const cellLink = { ...link, evidence: cellEvidence };
  const cellContent = { ...content, location: { kind: 'cell', source: cellEvidence.request.source, column: 1 } };
  const cellPreview = { ...preview, content: cellContent,
    content_revision: { ...preview.content_revision, content: cellContent },
    content_context: { ...preview.content_context, content: cellContent } };
  const cellEntry = { ...entry, request: { ...request, link: cellLink }, link_receipt: cellPreview };
  assert.equal(validateLedger({ ...ledger, revision: 1, entries: [cellEntry] }, 2), true);
  assert.equal(validateLedger({ ...ledger, revision: 1, entries: [{ ...cellEntry,
    request: { ...cellEntry.request, link: { ...cellLink, evidence: { ...cellEvidence,
      request: { ...cellEvidence.request, source: { kind: 'xlsx', sheet: 'Sąskaita', row: 0 } } } } } }] }, 2), false);
});

test('same-record uncertain retry survives preflight changes, while generic errors remain uncertain', () => {
  const pending = { identity: '2:7:9:old', draftId: 2, recordId: 7,
    payload: { request_id: '123e4567-e89b-42d3-a456-426614174000' } };
  assert.equal(canRetryPending(pending, 2, 7), true);
  assert.equal(canRetryPending(pending, 2, 8), false);
  assert.equal(isDefiniteReviewRejection({ status: 409, detail: { detail: 'description_context_review_revision_changed' } }), true);
  assert.equal(isDefiniteReviewRejection({ status: 409, detail: { detail: 'description_unavailable' } }), false);
  assert.equal(isDefiniteReviewRejection({ status: 409, detail: { detail: 'description_context_review_unavailable' } }), false);
  assert.equal(isDefiniteReviewRejection({ status: 503, detail: { detail: 'description_unavailable' } }), false);
});

test('freshness is never treated as approval', () => {
  const result = { contract_version: 3, scope: ledger.scope, receipt_sha256: H,
    state: 'snapshot_matches_requires_history_review', review_recorded: true,
    approved: false, changed: false, eligible_for_mapping: false, business_rules_checked: false,
    ready_for_submission: false, handoff_available: false, source_change_history_verified: false,
    context_change_history_verified: false, protection_verified: false };
  assert.equal(validateFreshness(result, H), true);
  assert.equal(validateFreshness({ ...result, approved: true }, H), false);
  assert.equal(validateFreshness({ ...result, state: 'approved' }, H), false);
});
