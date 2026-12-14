import test from 'node:test';
import assert from 'node:assert/strict';
import { documentOcrReview } from '../src/documentOcrReview.js';

const sha = 'a'.repeat(64);
function fixture() {
  return { sha256: sha, extracted_fields: { _source: { sha256: sha, review: {
    version: 1, source_sha256: sha, text: 'Sąskaita 😀\nSuma 12 EUR', requires_review: true, complete: true,
    pages: [
      { page: 1, start: 0, end: 10, method: 'tesseract_local', mean_confidence: 88,
        minimum_confidence: 30, uncertain: true, text_available: true },
      { page: 2, start: 11, end: 22, method: 'pdf_text', mean_confidence: null,
        minimum_confidence: null, uncertain: false, text_available: true },
    ],
  } } } };
}

test('Python code-point page offsets preserve non-BMP characters and original evidence', () => {
  const doc = fixture(), before = structuredClone(doc);
  const result = documentOcrReview(doc);
  assert.equal(result.pages[0].text, 'Sąskaita 😀');
  assert.equal(result.pages[1].text, 'Suma 12 EUR');
  assert.equal(result.pages[0].uncertain, true);
  assert.equal(result.pages[0].minimumConfidence, 30);
  assert.deepEqual(doc, before);
  assert.equal('apply' in result, false);
});

test('source mismatch, unsupported versions and claims of automatic trust cannot display review', () => {
  for (const change of [
    value => { value.source_sha256 = 'b'.repeat(64); },
    value => { value.source_sha256 = 'A'.repeat(64); },
    value => { value.version = 2; },
    value => { value.requires_review = false; },
    value => { value.complete = 'true'; },
  ]) {
    const doc = fixture(); change(doc.extracted_fields._source.review);
    assert.equal(documentOcrReview(doc), null);
  }
  for (const currentSha of [undefined, null, 'b'.repeat(64)]) {
    const doc = fixture(); doc.sha256 = currentSha;
    assert.equal(documentOcrReview(doc), null);
  }
});

test('missing pages remain visible, incomplete and explicitly uncertain', () => {
  const doc = fixture(), review = doc.extracted_fields._source.review;
  review.text = 'Sąskaita 😀\n'; review.complete = false;
  Object.assign(review.pages[1], { start: 11, end: 11, method: 'tesseract_local', uncertain: true, text_available: false });
  const result = documentOcrReview(doc);
  assert.equal(result.complete, false);
  assert.equal(result.pages[1].available, false);
  assert.equal(result.pages[1].text, '');
  review.complete = true;
  assert.equal(documentOcrReview(doc), null);
});

test('Python whitespace-only missing pages do not discard readable pages', () => {
  for (const whitespace of ['  ', '\u001c\u0085', '\u2000\u3000']) {
    const doc = fixture(), review = doc.extracted_fields._source.review;
    review.text = `Sąskaita 😀\n${whitespace}`; review.complete = false;
    Object.assign(review.pages[1], { start: 11, end: 11 + Array.from(whitespace).length,
      method: 'tesseract_local', uncertain: true, text_available: false });
    const result = documentOcrReview(doc);
    assert.equal(result.pages[0].text, 'Sąskaita 😀');
    assert.equal(result.pages[1].available, false);
  }
});

test('native and OCR confidence claims must match the backend trust invariants', () => {
  for (const patch of [
    { method: 'pdf_text' }, { uncertain: false },
    { mean_confidence: 84, minimum_confidence: 70, uncertain: false },
    { mean_confidence: 90, minimum_confidence: null, uncertain: false },
  ]) {
    const doc = fixture(); Object.assign(doc.extracted_fields._source.review.pages[0], patch);
    assert.equal(documentOcrReview(doc), null);
  }
  const doc = fixture();
  Object.assign(doc.extracted_fields._source.review.pages[0], { mean_confidence: 85,
    minimum_confidence: 70, uncertain: false });
  assert.equal(documentOcrReview(doc).pages[0].uncertain, false);
});

test('malformed page ranges, duplicated pages and invalid confidence fail closed', () => {
  for (const patch of [
    { start: -1 }, { end: 1000 }, { start: 2.5 }, { page: 2 }, { method: 'html' },
    { mean_confidence: NaN }, { minimum_confidence: 101 }, { uncertain: 'true' },
    { text_available: false },
  ]) {
    const doc = fixture(); Object.assign(doc.extracted_fields._source.review.pages[0], patch);
    assert.equal(documentOcrReview(doc), null);
  }
  const doc = fixture(); doc.extracted_fields._source.review.pages[1].start = 5;
  assert.equal(documentOcrReview(doc), null);
  const omitted = fixture(); omitted.extracted_fields._source.review.pages[1].start = 12;
  assert.equal(documentOcrReview(omitted), null);
});

test('bounded content does not silently truncate or split HTML-like source text', () => {
  const doc = fixture(), review = doc.extracted_fields._source.review;
  const text = '<script>alert("example")</script>';
  review.text = text; review.pages = [{ ...review.pages[0], start: 0, end: text.length }];
  assert.equal(documentOcrReview(doc).pages[0].text, text);
  review.text = 'a'.repeat(100001); review.pages[0].end = 100001;
  assert.equal(documentOcrReview(doc), null);
  review.text = 'a'; review.pages = Array.from({ length: 21 }, (_, index) =>
    ({ ...review.pages[0], page: index + 1, start: 0, end: 1 }));
  assert.equal(documentOcrReview(doc), null);
});
