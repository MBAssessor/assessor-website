import test from 'node:test';
import assert from 'node:assert/strict';
import { orderRegisterDocuments } from '../src/documentRegisterOrder.js';

test('all transports, invoices and packing lists stay stable before certificates; other kinds stay visible', () => {
  const kinds = ['quality_certificate', 'invoice', 'cmr', 'packing_list', 'invoice', 'awb', 'packing_list', 'origin_certificate', 'other', 'proforma_invoice', 'statement', 'letter', 'cmr'];
  const rows = kinds.map((document_kind, i) => Object.freeze({ document_kind, logical_id: `id${i}`, page_start: i + 1, page_end: i + 2, confirmed: true, issuer: `issuer${i}` }));
  const before = structuredClone(rows);
  const sorted = orderRegisterDocuments(Object.freeze(rows));
  assert.deepEqual(sorted.map(row => row.logical_id), [2,5,12,1,4,3,6,0,7,8,9,10,11].map(i => `id${i}`));
  assert.deepEqual(rows, before);
  assert.equal(new Set(sorted.map(row => row.logical_id)).size, rows.length);
  for (const row of sorted) assert.equal(row, rows.find(item => item.logical_id === row.logical_id));
  assert.deepEqual(orderRegisterDocuments(sorted), sorted);
});

test('empty and unknown lists preserve all source references without an implicit classification', () => {
  assert.deepEqual(orderRegisterDocuments([]), []);
  const rows = [{ document_kind: 'future_waybill', document_id: 4, page_start: 2, page_end: 3 }, { document_kind: 'letter', document_id: 5 }];
  assert.deepEqual(orderRegisterDocuments(rows), rows);
});
