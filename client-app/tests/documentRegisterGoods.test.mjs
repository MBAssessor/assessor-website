import test from 'node:test';
import assert from 'node:assert/strict';
import { goodsDecimal, goodsGroup, goodsImportSuggestions, goodsPackages, goodsPending, goodsFailure, goodsReceiptMatches, goodsOriginalUrl, goodsPdfCandidates, newGoodsLine, updateGoodsLine, goodsSaveRequest } from '../src/documentRegisterGoods.js';

const invoice = '00000000-0000-4000-8000-000000000001';
const lineId = '00000000-0000-4000-8000-000000000002';
const requestId = '00000000-0000-4000-8000-000000000003';
const state = { revision: 0, registry_revision: 1, source_fingerprint: 'a'.repeat(64), can_edit: true, confirmed_invoices: [{ logical_id: invoice, document_id: 7 }] };
const row = () => ({ ...newGoodsLine(invoice, () => lineId), description: 'Goods', line_amount: '100.000001', currency: 'EUR' });
const args = () => ({ state, lines: [row()], totals: [{ logical_document_id: invoice, currency: 'EUR', goods_total: '100.000001', field_provenance: null, manual_reason: null }], reviewed: true, reason: 'Patikrinta originale', requestId });

test('Retired unit price never validates or changes historical values during worksheet save', () => {
  const input = args(); input.lines[0].unit_price = 'legacy-not-a-calculation';
  assert.equal(goodsSaveRequest(input).lines[0].unit_price, 'legacy-not-a-calculation');
  assert.equal(goodsSaveRequest(input).lines[0].line_amount, '100.000001');
});

test('New proposals do not import retired prices or create conflicts with a historical price', () => {
  const candidate = {...row(), unit_price:'999', field_provenance:{unit_price:{raw_value:'999'}}};
  const proposal={source_fingerprint:state.source_fingerprint,registry_revision:state.registry_revision,goods_revision:state.revision,lines:[candidate],invoice_totals:[]};
  const fresh=goodsImportSuggestions({state,lines:[],totals:[],proposal});
  assert.equal(fresh.lines[0].unit_price,undefined);
  assert.equal(fresh.lines[0].field_provenance.unit_price,undefined);
  const existing={...row(),unit_price:'0.33'};
  const merged=goodsImportSuggestions({state,lines:[existing],totals:[],proposal});
  assert.equal(merged.lines[0].unit_price,'0.33');
  assert.equal(merged.conflicts,0);
});

test('Decimal lexical bounds reject localization, exponent, numeric JS values and rounding input', () => {
  for (const value of [1.1, '1,2', '1e3', '-1', ' 1', '1 ', '.5', '1.', '12345678901234567', '0.1234567', 'Infinity', '\u0661']) assert.throws(() => goodsDecimal(value));
  assert.equal(goodsDecimal('9999999999999999.999999'), '9999999999999999.999999');
});
test('Optional values remain unknown and decimal strings never round', () => {
  assert.equal(goodsDecimal('', { optional: true }), null);
  assert.equal(goodsDecimal('0.000001'), '0.000001');
  assert.throws(() => goodsDecimal('0.000000', { positive: true }));
  assert.throws(() => goodsDecimal(''));
});
test('Manual worksheet preserves exact amounts and marks reasons without manufacturing citations', () => {
  const input = args(), payload = goodsSaveRequest(input);
  assert.equal(payload.lines[0].line_amount, '100.000001');
  assert.equal(payload.invoice_totals[0].goods_total, '100.000001');
  assert.equal(payload.lines[0].manual_reason, input.reason);
  assert.deepEqual(payload.lines[0].field_provenance, {});
  assert.equal(payload.lines[0].conditions, null);
  assert.equal(payload.invoice_totals[0].field_provenance, null);
  assert.equal(input.lines[0].manual_reason, null);
});
test('Only confirmed invoice IDs may be selected; duplicate rows and totals fail', () => {
  const input = args(); input.lines[0].logical_document_id = requestId;
  assert.throws(() => goodsSaveRequest(input));
  const duplicateRows = args(); duplicateRows.lines.push(row()); assert.throws(() => goodsSaveRequest(duplicateRows));
  const duplicateTotals = args(); duplicateTotals.totals.push({ ...duplicateTotals.totals[0] }); assert.throws(() => goodsSaveRequest(duplicateTotals));
  assert.throws(() => goodsSaveRequest({ ...args(), reviewed: false }));
  assert.throws(() => goodsSaveRequest({ ...args(), state: { ...state, can_edit: false } }));
});
test('Editing invalidates only the changed citation and requires new manual explanation', () => {
  const original = { ...row(), manual_reason: 'Old reason', field_provenance: { description: { page: 1 }, line_amount: { page: 2 } } };
  const changed = updateGoodsLine(original, 'description', 'Other goods');
  assert.equal(changed.manual_reason, null); assert.equal(changed.field_provenance.description, undefined);
  assert.deepEqual(changed.field_provenance.line_amount, { page: 2 });
  assert.equal(original.description, 'Goods');
  const mass = updateGoodsLine(changed, 'net_weight', '1.5'); assert.equal(mass.mass_unit, 'kg');
  assert.equal(updateGoodsLine(mass, 'net_weight', '').mass_unit, null);
  assert.deepEqual(updateGoodsLine(original, 'logical_document_id', requestId).field_provenance, {});
});
test('Unknown result keeps byte-identical pending body and UUID even after a subsequent conflict', () => {
  const payload = goodsSaveRequest(args()), pending = goodsPending(payload), body = pending.body;
  payload.lines[0].description = 'Changed later';
  const uncertain = goodsFailure(pending, { status: 503 });
  assert.equal(uncertain.body, body); assert.equal(uncertain.requestId, requestId);
  assert.equal(goodsFailure(uncertain, { status: 409, detail: 'document_goods_revision_changed' }).body, body);
  assert.equal(goodsFailure(pending, { status: 409, detail: 'document_goods_revision_changed' }), null);
  assert.equal(goodsFailure(pending, { status: 422, detail: 'document_register_validation_failed' }), null);
  assert.equal(goodsFailure(uncertain, { status: 422, detail: 'document_register_validation_failed' }).body, body);
  assert.ok(goodsFailure(pending, { status: 409, detail: 'document_goods_request_reused' }));
  assert.ok(goodsFailure(pending, { status: 422, detail: [] }, true));
});
test('Receipts and original links are strictly bound, never arbitrary URLs', () => {
  const pending = goodsPending(goodsSaveRequest(args()));
  const receipt = { operation_receipt: { request_id: requestId, revision: 1, receipt_sha256: 'b'.repeat(64) } };
  assert.equal(goodsReceiptMatches(pending, receipt), true);
  assert.equal(goodsReceiptMatches(pending, { operation_receipt: { ...receipt.operation_receipt, request_id: invoice } }), false);
  assert.equal(goodsOriginalUrl(7), '/api/admin/draft_documents/7/download');
  for (const value of ['https://example.org', '7', -1, 0, 1.2]) assert.equal(goodsOriginalUrl(value), null);
});

test('Definitive validation refusal clears only a request with no earlier unknown outcome', () => {
  const pending = goodsPending(goodsSaveRequest(args()));
  const rejection = { status: 422, detail: 'document_register_validation_failed' };
  assert.equal(goodsFailure(pending, rejection), null);
  const uncertain = goodsFailure(pending, { status: 500 });
  assert.equal(goodsFailure(uncertain, rejection).body, pending.body);
});

const pdfResponse = () => ({ scope: 'document_register_pdf_table_candidates', registry_revision: 2, source_fingerprint: 'a'.repeat(64), source_current: true,
  complete: false, eligible_for_mapping: false, ready_for_submission: false, warnings: [], candidates: [{ candidate_id: `${invoice}:1:2`, logical_document_id: invoice,
    document_id: 7, page: 1, status: 'proposed', requires_review: true, issues: ['pdf_ocr_table_requires_human_review'],
    fields: [{ field_name: 'description', raw_value: 'Prekė 😀', normalized_value: 'Prekė 😀', source: { document_id: 7, page: 1, start: 20, end: 27, raw_value: 'Prekė 😀' } }] }] });

test('PDF proposals retain exact Unicode source citation and stay review-only', () => {
  const value = pdfResponse(), result = goodsPdfCandidates(value);
  assert.equal(result.candidates[0].fields[0].source.end, 27);
  assert.equal(result.complete, false); assert.equal(result.eligible_for_mapping, false);
  value.candidates[0].fields[0].raw_value = 'Changed';
  assert.equal(result.candidates[0].fields[0].raw_value, 'Prekė 😀');
});
test('PDF source mismatch, fake normalization and trusted-result flags fail closed', () => {
  for (const mutate of [v => { v.candidates[0].fields[0].source.document_id = 8; }, v => { v.candidates[0].fields[0].source.end = 28; },
    v => { v.candidates[0].fields[0].normalized_value = 'Guess'; }, v => { v.eligible_for_mapping = true; }, v => { v.complete = true; }]) {
    const value = pdfResponse(); mutate(value); assert.throws(() => goodsPdfCandidates(value));
  }
});
test('Stale PDF candidates are hidden while the explicit source warning remains available', () => {
  const value = pdfResponse(); value.source_current = false; value.warnings = ['registry_review_required'];
  const result = goodsPdfCandidates(value); assert.deepEqual(result.candidates, []);
  assert.deepEqual(result.warnings, ['registry_review_required']);
});

test('Gross edits keep explicit kg until both masses are unknown; old absent fields stay absent', () => {
  const net = updateGoodsLine(row(), 'net_weight', '1');
  const gross = updateGoodsLine(net, 'gross_weight', '2');
  assert.equal(gross.mass_unit, 'kg');
  const noNet = updateGoodsLine(gross, 'net_weight', ''); assert.equal(noNet.mass_unit, 'kg');
  assert.equal(updateGoodsLine(noNet, 'gross_weight', '').mass_unit, null);
  const oldPayload = goodsSaveRequest(args());
  assert.equal('gross_weight' in oldPayload.lines[0], false);
  assert.equal('packages' in oldPayload.lines[0], false);
  const value = args(); value.lines[0] = gross;
  assert.equal(goodsSaveRequest(value).lines[0].gross_weight, '2');
});

test('Structured package entries use bounded integers, preserve shared IDs and unknown remains null', () => {
  assert.equal(goodsPackages(null), null);
  const p = { package_id: 'PALLET-1', type_code: 'PX', count: '23', marks: '', parent_package_id: '' };
  assert.deepEqual(goodsPackages([p]), [{ package_id: 'PALLET-1', type_code: 'PX', count: 23, marks: null, parent_package_id: null }]);
  for (const change of [{ count: true }, { count: '1.5' }, { count: '0' }, { count: '1000000001' }, { parent_package_id: 'PALLET-1' }, { package_id: 'bad id' }]) assert.throws(() => goodsPackages([{ ...p, ...change }]));
  assert.throws(() => goodsPackages([p, p]));
  const value = args(); value.lines[0].packages = [p];
  assert.equal(goodsSaveRequest(value).lines[0].packages[0].count, 23);
});

test('Grouping is explicit and compatibility includes code origin unit currency and conditions', () => {
  const first = { ...row(), origin: 'LT', hs_code: '02071410', unit: 'kg', conditions: { procedure: '10', previous_procedure: '00' } };
  const second = { ...first, line_id: requestId, conditions: { previous_procedure: '00', procedure: '10' } };
  const input = { groupId: 'group-1', lineIds: [lineId, requestId], lines: [first, second], reason: 'Patikrintos sąlygos', reviewed: true };
  assert.deepEqual(goodsGroup(input).line_ids, [lineId, requestId]);
  for (const change of [{ origin: 'TR' }, { unit: 'pcs' }, { currency: 'USD' }, { hs_code: '99999999' }, { conditions: null }]) assert.throws(() => goodsGroup({ ...input, lines: [first, { ...second, ...change }] }));
  assert.throws(() => goodsGroup({ ...input, reviewed: false }));
  assert.throws(() => goodsGroup({ ...input, lineIds: [lineId, lineId] }));
  const value = { ...args(), lines: [first, second], groups: [goodsGroup(input)] };
  assert.equal(goodsSaveRequest(value).groups.length, 1);
  assert.throws(() => goodsSaveRequest({ ...value, groups: [value.groups[0], { ...value.groups[0], group_id: 'another' }] }));
  assert.throws(() => goodsSaveRequest({ ...value, lines: [first] }));
});

test('Cross-document imports only fill blanks and preserve existing decisions amounts and groups', () => {
  const original = { ...row(), manual_reason: 'Confirmed previously', field_provenance: { description: { document_id: 7, raw_value: 'Goods' } } };
  const candidate = { ...row(), description: 'Different', net_weight: '10', mass_unit: 'kg', field_provenance: { net_weight: { document_id: 8, raw_value: '10' } } };
  const input = args(); input.lines = [original];
  const proposal = { source_fingerprint: state.source_fingerprint, registry_revision: 1, goods_revision: 0,
    lines: [candidate], invoice_totals: [{ ...input.totals[0], goods_total: '999' }] };
  const result = goodsImportSuggestions({ ...input, proposal });
  assert.equal(result.lines[0].description, 'Goods'); assert.equal(result.lines[0].net_weight, null);
  // Preserve the reviewed row entirely; its old reason cannot approve new facts.
  assert.equal(result.lines[0].manual_reason, 'Confirmed previously');
  assert.equal(original.manual_reason, 'Confirmed previously');
  assert.deepEqual(result.lines[0].field_provenance.description, original.field_provenance.description);
  assert.equal(result.lines[0].field_provenance.net_weight, undefined);
  assert.equal(result.totals[0].goods_total, '100.000001'); assert.equal(result.conflicts, 2);
  assert.equal(original.net_weight, null);
  for (const change of [{ source_fingerprint: 'b'.repeat(64) }, { registry_revision: 2 }, { goods_revision: 1 }, { lines: [candidate, candidate] }]) assert.throws(() => goodsImportSuggestions({ ...input, proposal: { ...proposal, ...change } }));
});
