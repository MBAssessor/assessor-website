import test from 'node:test';
import assert from 'node:assert/strict';
import { documentRegisterPreview, documentRegisterDownloadUrl, documentKindLabel, documentRegisterSourceKey } from '../src/documentRegisterPreview.js';

test('proforma invoice has a distinct Lithuanian label',()=>{assert.equal(documentKindLabel('proforma_invoice'),'Išankstinė sąskaita / Proforma');assert.notEqual(documentKindLabel('proforma_invoice'),documentKindLabel('invoice'));});
test('statements and letters have explicit Lithuanian labels',()=>{assert.equal(documentKindLabel('statement'),'Pažyma');assert.equal(documentKindLabel('letter'),'Raštas');});

function fixture() {
  return { contract_version: 1, scope: 'document_register_preview', draft_id: 19, source_fingerprint: 'a'.repeat(64),
    requires_review: true, can_apply: false, files: [{ document_id: 40, filename: 'pavyzdys.pdf', sha256: 'b'.repeat(64),
      state: 'available', issues: [], analysis: { unassigned_pages: [{ page: 3, reason: 'document_kind_unknown' }], documents: [{ candidate_id: 'c1',
        page_start: 1, page_end: 2, document_kind: 'invoice', purpose: null, status: 'proposed', uncertainties: ['ocr_uncertain'],
        kind_evidence: [], field_candidates: [{ field_name: 'document_number', raw_value: 'INV 001', normalized_value: '001',
          page: 1, start: 0, end: 7, method: 'rule', uncertainties: [] }] }] } }] };
}
test('read-only proposals retain exact citation, leading zeros and unassigned pages without mutation', () => {
  const input = fixture(), before = structuredClone(input);
  const result = documentRegisterPreview(input, 19);
  assert.deepEqual(result, before);
  assert.equal(result.files[0].analysis.documents[0].field_candidates[0].normalized_value, '001');
  assert.equal(result.can_apply, false);
  assert.deepEqual(input, before);
});
test('another draft, write-enabled or incompatible response is rejected', () => {
  for (const change of [v => { v.draft_id = 20; }, v => { v.can_apply = true; }, v => { v.requires_review = false; },
    v => { v.contract_version = 2; }, v => { v.scope = 'other'; }, v => { v.files.push(v.files[0]); }]) {
    const value = fixture(); change(value); assert.equal(documentRegisterPreview(value, 19), null);
  }
});
test('invalid page ranges, stale evidence and malformed SHA fail closed', () => {
  for (const change of [c => { c.page_end = 0; }, c => { c.field_candidates[0].page = 3; },
    c => { c.field_candidates[0].end = -1; }, c => { c.status = 'confirmed'; }]) {
    const value = fixture(); change(value.files[0].analysis.documents[0]);
    assert.equal(documentRegisterPreview(value, 19), null);
  }
  const value = fixture(); value.files[0].sha256 = 'bad'; assert.equal(documentRegisterPreview(value, 19), null);
});
test('download URL is fixed same-origin and accepts only positive IDs', () => {
  assert.equal(documentRegisterDownloadUrl(40), '/api/admin/draft_documents/40/download');
  for (const value of [0, -1, null, '../admin', 'https://other', '40']) assert.equal(documentRegisterDownloadUrl(value), null);
  assert.equal(documentKindLabel('invoice'), 'Sąskaita / INV');
});

test('source identity ignores JSON key/file ordering but detects reprocessed OCR with unchanged file bytes', () => {
  const doc = { id: 40, sha256: 'a'.repeat(64), status: 'classified', extracted_fields: {
    _source: { ingest_id: 17, sha256: 'a'.repeat(64), review: { text: 'Originalas', complete: true,
      pages: [{ page: 1, start: 0, end: 10, uncertain: true }] } } } };
  const other = { id: 41, status: 'pending' };
  const before = structuredClone(doc);
  const key = documentRegisterSourceKey(19, [doc, other]);
  assert.equal(documentRegisterSourceKey(19, [other, { extracted_fields: doc.extracted_fields,
    status: doc.status, sha256: doc.sha256, id: doc.id }]), key);
  assert.deepEqual(doc, before);
  for (const mutate of [d => { d.status = 'pending'; }, d => { d.sha256 = 'b'.repeat(64); },
    d => { d.extracted_fields._source.review.text = 'Pataisytas'; },
    d => { d.extracted_fields._source.review.pages[0].uncertain = false; },
    d => { d.extracted_fields._source.ingest_id = 18; }]) {
    const changed = structuredClone(doc); mutate(changed);
    assert.notEqual(documentRegisterSourceKey(19, [changed, other]), key);
  }
  assert.notEqual(documentRegisterSourceKey(20, [doc, other]), key);
  assert.notEqual(documentRegisterSourceKey(19, [doc]), key);
});
