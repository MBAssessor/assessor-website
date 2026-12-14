import test from 'node:test';
import assert from 'node:assert/strict';
import { newShipmentFields, shipmentApplyRequest, shipmentFieldLabels, shipmentFormSource, shipmentPending,
  shipmentPendingFailure, shipmentProposal, shipmentReceiptMatches, shipmentState } from '../src/documentShipment.js';

const id = n => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const hash = 'a'.repeat(64), receiptHash = 'b'.repeat(64);
const base = () => ({ contract_version: 1, scope: 'document_register_shipment', draft_id: 19,
  revision: 1, registry_revision: 2, goods_revision: 1, source_fingerprint: hash, source_current: true,
  current: true, applied: { fields: {} }, history: [{ revision: 1, receipt_sha256: receiptHash }],
  ready_for_submission: false, handoff_available: false,
  registry_documents: [{ logical_id: id(1), document_id: 40, confirmed: true, page_start: 2, page_end: 2, document_kind: 'invoice' },
    { logical_id: id(3), document_id: 40, confirmed: false, page_start: 4, page_end: 4, document_kind: 'origin_certificate' }],
  goods: { draft_id: 19, lines: [{ line_id: id(2), logical_document_id: id(1), description: 'Reviewed item', line_amount: '7.50', currency: 'EUR' }],
    invoice_totals: [], can_apply: false, ready_for_submission: false, source_current: true, report: { arithmetic_consistent: true } } });
const field = changes => ({ field: 'currency', enabled: true, value: 'EUR', logical_document_id: id(1), page: 2,
  reason: 'Checked original invoice', ...changes });
const request = changes => shipmentApplyRequest({ state: base(), draftId: 19, lineIds: [id(2)], fields: [field()], reviewed: true,
  reason: 'Reviewed shipment scope', requestId: id(4), ...changes });
const proposal = () => ({ draft_id: 19, profile_id: 'ex-ie515-3.10', declaration: { tag: 'Declaration', text: '', children: [] },
  proposal_fingerprint: 'c'.repeat(64), binding: { source_fingerprint: hash, registry_revision: 2, goods_revision: 1,
    shipment_revision: 1, shipment_receipt_sha256: receiptHash },
  initial_goods_identity: [{ goods_id: id(2), path: 'Declaration/GoodsShipment[1]/GoodsItem[1]' }],
  initial_mif_invoice: [{ goods_id: id(2), invoice_amount_text: '7.50' }], applied_fields: [], blockers: ['complete_form_review'],
  ready_for_submission: false, handoff_available: false });

test('state refuses another scope, draft, malformed revision, or positive submission flags', () => {
  assert.equal(shipmentState(base(), 19).draft_id, 19);
  for (const changes of [{ scope: 'arbitrary' }, { draft_id: 20 }, { revision: true }, { source_fingerprint: 'x' },
    { current: 1 }, { ready_for_submission: true }, { handoff_available: true }]) assert.throws(() => shipmentState({ ...base(), ...changes }, 19));
  const value = base(); value.goods.draft_id = 20; assert.throws(() => shipmentState(value, 19));
});

test('new fields are all disabled and blank, with no inferred customs values', () => {
  const fields = newShipmentFields();
  assert.equal(fields.length, Object.keys(shipmentFieldLabels).length);
  assert.ok(fields.every(row => row.enabled === false && row.value === '' && row.logical_document_id === '' && row.reason === ''));
  assert.deepEqual(request({ fields }).fields, []);
});

test('Apply explicitly selects only saved goods and binds every current revision', () => {
  const value = request();
  assert.deepEqual(value.line_ids, [id(2)]); assert.equal(value.expected_revision, 1);
  assert.equal(value.expected_registry_revision, 2); assert.equal(value.expected_goods_revision, 1);
  assert.equal(value.expected_source_fingerprint, hash); assert.equal(value.fields[0].value, 'EUR');
  for (const lineIds of [[], [id(2), id(2)], [id(99)]]) assert.throws(() => request({ lineIds }));
  assert.throws(() => request({ reviewed: false }));
});

test('source changes, unconfirmed documents, or out-of-document pages block new Apply', () => {
  for (const mutate of [s => { s.source_current = false; }, s => { s.goods.source_current = false; }, s => { s.goods.report.arithmetic_consistent = false; }]) {
    const state = base(); mutate(state); assert.throws(() => request({ state }));
  }
  assert.throws(() => request({ fields: [field({ logical_document_id: id(3), page: 4 })] }));
  assert.throws(() => request({ fields: [field({ page: 1 })] }));
  assert.throws(() => request({ fields: [field({ page: '2' })] }));
});

test('invoice-only fields reject CMR and another unselected invoice before creating a write', () => {
  const state = base();
  state.registry_documents.push(
    { logical_id: id(5), document_id: 40, confirmed: true, page_start: 1, page_end: 1, document_kind: 'cmr' },
    { logical_id: id(6), document_id: 41, confirmed: true, page_start: 3, page_end: 3, document_kind: 'invoice' });
  const before = structuredClone(state);
  for (const [name, value] of [['currency', 'EUR'], ['total_amount', '7.50'], ['incoterm', 'FCA']]) {
    for (const [source, page] of [[id(5), 1], [id(6), 3]]) {
      assert.throws(() => request({ state, fields: [field({ field: name, value, logical_document_id: source, page })] }),
        /pasirinktų prekių sąskaita/);
    }
    assert.equal(request({ state, fields: [field({ field: name, value })] }).fields[0].value, value);
  }
  assert.deepEqual(state, before);
  // A transport fact can still cite its actual transport document.
  assert.equal(request({ state, fields: [field({ field: 'vehicle', value: 'TRUCK-TEST', logical_document_id: id(5), page: 1 })] })
    .fields[0].logical_document_id, id(5));
});

test('invoice source can belong to either actually selected invoice without inferring a merge', () => {
  const state = base();
  state.registry_documents.push({ logical_id: id(6), document_id: 41, confirmed: true, page_start: 3, page_end: 3, document_kind: 'invoice' });
  state.goods.lines.push({ line_id: id(7), logical_document_id: id(6), description: 'Second item', line_amount: '1', currency: 'EUR' });
  assert.equal(request({ state, lineIds: [id(2), id(7)], fields: [field({ logical_document_id: id(6), page: 3 })] })
    .fields[0].logical_document_id, id(6));
});

test('fields require meaningful manual review and canonical numbers without silently coercing them', () => {
  for (const f of [field({ reason: ' ' }), field({ value: ' EUR' }), field({ value: 'EU\u202eR' }),
    field({ field: 'total_amount', value: '7,50' }), field({ field: 'net_weight', value: '20 kg' }),
    field({ field: 'package_count', value: '2.5' }), field({ field: 'incoterm', value: 'UNKNOWN' })]) assert.throws(() => request({ fields: [f] }));
  assert.equal(request({ fields: [field({ field: 'total_amount', value: '7.50' })] }).fields[0].value, '7.50');
  assert.throws(() => request({ fields: [field({ field: 'incoterm_place', value: 'Vilnius' })] }));
});

test('pending request keeps exact original bytes and UUID after caller edits', () => {
  const payload = request(), pending = shipmentPending(payload);
  payload.fields[0].value = 'USD'; payload.request_id = id(9);
  assert.equal(JSON.parse(pending.body).fields[0].value, 'EUR'); assert.equal(pending.requestId, id(4));
  assert.equal(Object.isFrozen(pending), true);
});

test('unknown outcome and acknowledged-then-failed-read never release the pinned request', () => {
  const exact = shipmentPending(request());
  assert.equal(shipmentPendingFailure(exact, { status: 422, detail: 'document_register_validation_failed' }), null);
  let unknown = shipmentPendingFailure(exact, { status: 503 });
  for (const cause of [{ status: 401 }, { status: 409, detail: 'document_shipment_revision_changed' }, { status: 422, detail: 'document_register_validation_failed' }]) {
    unknown = shipmentPendingFailure(unknown, cause); assert.equal(unknown.body, exact.body); assert.equal(unknown.uncertain, true);
  }
  assert.equal(shipmentPendingFailure(exact, { status: 409, detail: 'document_shipment_revision_changed' }, true).uncertain, true);
});

test('actual shipment 409 prefix releases only a definitive first rejection', () => {
  const exact = shipmentPending(request());
  const cause = { status: 409, detail: 'document_register_shipment_invoice_field_source_invalid' };
  assert.equal(shipmentPendingFailure(exact, cause), null);
  assert.equal(shipmentPendingFailure({ ...exact, attempted: true }, cause), null);
  const acknowledged = shipmentPendingFailure(exact, cause, true);
  assert.equal(acknowledged.uncertain, true);
  assert.equal(acknowledged.body, exact.body);
  assert.equal(acknowledged.requestId, exact.requestId);
  const previousUnknown = shipmentPendingFailure(exact, { status: 503 });
  const retry = shipmentPendingFailure(previousUnknown, cause);
  assert.equal(retry.uncertain, true);
  assert.equal(retry.body, exact.body);
  assert.equal(retry.requestId, exact.requestId);
  assert.equal(Object.isFrozen(retry), true);
  // An unknown 409 outside the documented shipment namespace is not a known rollback.
  assert.equal(shipmentPendingFailure(exact, { status: 409, detail: 'unrelated_conflict' }).uncertain, true);
  assert.equal(shipmentPendingFailure(exact, { status: 500, detail: cause.detail }).uncertain, true);
});

test('receipt requires exact request, operation, revision, actor and both SHA values', () => {
  const pending = shipmentPending(request());
  const good = { request_id: id(4), operation: 'shipment', revision: 2, receipt_sha256: hash, intent_sha256: hash, actor_id: 1 };
  assert.equal(shipmentReceiptMatches(pending, { operation_receipt: good }), true);
  for (const change of [{ request_id: id(8) }, { operation: 'review' }, { revision: 0 }, { actor_id: true }, { receipt_sha256: 'x' }, { intent_sha256: null }])
    assert.equal(shipmentReceiptMatches(pending, { operation_receipt: { ...good, ...change } }), false);
});

test('proposal requires current matching source, goods, shipment and immutable receipt', () => {
  assert.equal(shipmentProposal(proposal(), base()).profile_id, 'ex-ie515-3.10');
  for (const key of ['source_fingerprint', 'registry_revision', 'goods_revision', 'shipment_revision', 'shipment_receipt_sha256']) {
    const value = proposal(); value.binding[key] = typeof value.binding[key] === 'string' ? 'd'.repeat(64) : 99;
    assert.throws(() => shipmentProposal(value, base()));
  }
  assert.throws(() => shipmentProposal(proposal(), { ...base(), current: false }));
  for (const flag of ['ready_for_submission', 'handoff_available']) {
    const value = proposal(); value[flag] = true; assert.throws(() => shipmentProposal(value, base()));
  }
});

test('MIF metadata uses indexed canonical item identities and never rounds long amounts', () => {
  const badPath = proposal(); badPath.initial_goods_identity[0].path = 'Declaration/GoodsShipment/GoodsItem[1]';
  assert.throws(() => shipmentProposal(badPath, base()));
  const long = proposal(); long.initial_mif_invoice[0].invoice_amount_text = '7.501'; assert.throws(() => shipmentProposal(long, base()));
  const other = proposal(); other.initial_mif_invoice[0].goods_id = id(8); assert.throws(() => shipmentProposal(other, base()));
});

test('save binder identifies shipment source without pretending to be legacy source choices', () => {
  const source = shipmentFormSource(shipmentProposal(proposal(), base()));
  assert.equal(source.source_kind, 'document_register_shipment'); assert.equal(source.draft_id, 19);
  assert.equal(source.expected_shipment_revision, 1); assert.equal(source.expected_shipment_receipt_sha256, receiptHash);
  assert.equal(source.expected_source_fingerprint, hash); assert.equal(source.reviewed_scope, true);
  assert.equal('fields' in source, false); assert.equal('goods_candidate_ids' in source, false);
});
