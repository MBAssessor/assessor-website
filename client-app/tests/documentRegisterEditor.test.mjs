import test from 'node:test';
import assert from 'node:assert/strict';
import { initializeRegisterDocuments, newRegisterDocument, updateRegisterDocument, splitRegisterDocument, mergeRegisterDocuments, registerKinds,
  registerSaveRequest, registerReviewErrors, registerPageText, registerPendingRequest, registerDefinitiveRejection, registerPendingFailure, registerOperationReceiptMatches } from '../src/documentRegisterEditor.js';

let counter = 0;
const uuid = () => `00000000-0000-4000-8000-${String(++counter).padStart(12, '0')}`;
const candidate = { page_start: 1, page_end: 2, document_kind: 'invoice', purpose: 'unknown', field_candidates: [
  { field_name: 'document_number', normalized_value: 'INV-1', raw_value: 'INV-1', page: 1, start: 10, end: 15 },
  { field_name: 'issue_date', normalized_value: null, raw_value: '02/03/2026', page: 1, start: 20, end: 30 },
] };
const preview = { files: [{ state: 'available', document_id: 7, analysis: { documents: [candidate] } }] };
test('initialization creates explicit stable IDs once, never confirms and omits ambiguous fields', () => {
  const rows = initializeRegisterDocuments(preview, uuid);
  assert.equal(rows[0].document_number, 'INV-1'); assert.equal(rows[0].issue_date, null);
  assert.equal(rows[0].confirmed, false); assert.equal(rows[0].field_provenance.document_number.page, 1);
  const ambiguous = structuredClone(preview);
  ambiguous.files[0].analysis.documents[0].field_candidates.push({ ...candidate.field_candidates[0], normalized_value: 'INV-2' });
  assert.equal(initializeRegisterDocuments(ambiguous, uuid)[0].document_number, null);
});
test('changing a value revokes confirmation and evidence, requiring manual reason', () => {
  const row = { ...initializeRegisterDocuments(preview, uuid)[0], confirmed: true };
  const changed = updateRegisterDocument(row, 'document_number', 'INV-2');
  assert.equal(changed.confirmed, false); assert.equal(changed.field_provenance.document_number, null);
  assert.equal(row.field_provenance.document_number.raw_value, 'INV-1');
  assert.match(registerReviewErrors([changed]).join(' '), /rankiniams/);
  assert.deepEqual(registerReviewErrors([updateRegisterDocument(changed, 'manual_reason', 'Sutikrinta su originalu')]), []);
});
test('date and inclusive page boundaries reject invalid dates and overlapping assignments', () => {
  const row = newRegisterDocument(7, uuid, 1, 2);
  assert.match(registerReviewErrors([row, newRegisterDocument(7, uuid, 2, 3)]).join(' '), /puslapis jau/);
  assert.deepEqual(registerReviewErrors([row, newRegisterDocument(7, uuid, 3, 3)]), []);
  assert.match(registerReviewErrors([{ ...row, issue_date: '2026-02-30', manual_reason: 'Manual date' }]).join(' '), /netinkama išdavimo data/);
});
test('splitting moves cited fields to their actual page and resets approvals', () => {
  const row = { ...initializeRegisterDocuments(preview, uuid)[0], confirmed: true };
  row.issuer = 'Company'; row.field_provenance.issuer = { page: 2, start: 40, end: 47, raw_value: 'Company' };
  const [left, right] = splitRegisterDocument(row, 1, uuid);
  assert.equal(left.page_end, 1); assert.equal(right.page_start, 2);
  assert.equal(left.issuer, null); assert.equal(right.issuer, 'Company'); assert.equal(right.document_number, null);
  assert.notEqual(left.logical_id, right.logical_id); assert.equal(left.confirmed, false); assert.equal(right.confirmed, false);
  assert.throws(() => splitRegisterDocument(row, 2, uuid));
});
test('merging only adjacent same-file documents clears conflicting values without silently choosing one', () => {
  const first = initializeRegisterDocuments(preview, uuid)[0];
  const second = { ...newRegisterDocument(7, uuid, 3, 3), document_kind: 'packing_list', document_number: 'OTHER', manual_reason: 'From original' };
  const merged = mergeRegisterDocuments(first, second);
  assert.equal(merged.document_kind, 'other'); assert.equal(merged.document_number, null);
  assert.equal(merged.page_end, 3); assert.equal(merged.confirmed, false);
  assert.throws(() => mergeRegisterDocuments(first, { ...second, document_id: 8 }));
  assert.throws(() => mergeRegisterDocuments(first, { ...second, page_start: 4 }));
});
test('changing boundaries drops evidence now outside selected document', () => {
  const row = initializeRegisterDocuments(preview, uuid)[0];
  const changed = updateRegisterDocument(row, 'page_start', 2);
  assert.equal(changed.field_provenance.document_number, null);
  assert.match(registerReviewErrors([changed]).join(' '), /rankiniams/);
});
test('save DTO requires explicit human review and binds revision and current source', () => {
  const options = { rows: initializeRegisterDocuments(preview, uuid), revision: 2, fingerprint: 'a'.repeat(64), reviewed: true, reason: 'Patikrinta', requestId: uuid() };
  const payload = registerSaveRequest(options);
  assert.equal(payload.expected_revision, 2); assert.equal(payload.expected_source_fingerprint, 'a'.repeat(64));
  assert.deepEqual(Object.keys(payload).sort(), ['request_id', 'expected_source_fingerprint', 'reviewed', 'expected_revision', 'documents', 'reason'].sort());
  assert.throws(() => registerSaveRequest({ ...options, reviewed: false }));
  assert.throws(() => registerSaveRequest({ ...options, reason: ' ' }));
  assert.throws(() => registerSaveRequest({ ...options, fingerprint: 'invalid' }));
  payload.documents[0].document_number = 'mutated'; assert.equal(options.rows[0].document_number, 'INV-1');
});
test('source text uses Python Unicode offsets and only selected inclusive pages', () => {
  const source = { text: 'A😀B\nNext', pages: [{ page: 1, start: 0, end: 3, uncertain: true }, { page: 2, start: 4, end: 8, uncertain: false }] };
  assert.deepEqual(registerPageText(source, 1, 1), [{ page: 1, text: 'A😀B', uncertain: true }]);
  assert.deepEqual(registerPageText(source, 2, 2), [{ page: 2, text: 'Next', uncertain: false }]);
});
test('pending mutation freezes exact request bytes and identity across unknown outcomes', () => {
  const payload = { request_id: uuid(), documents: [{ document_number: 'INV 1' }], expected_revision: 3 };
  const pending = registerPendingRequest('review', payload), original = pending.body;
  payload.request_id = uuid(); payload.documents[0].document_number = 'changed';
  assert.equal(pending.body, original); assert.notEqual(pending.requestId, payload.request_id);
  assert.equal(JSON.parse(pending.body).documents[0].document_number, 'INV 1');
  assert.equal(JSON.parse(pending.body).request_id, pending.requestId);
  assert.ok(Object.isFrozen(pending));
  for (const unknown of [undefined, 0, 408, 429, 500, 502, 503, 504]) assert.equal(registerDefinitiveRejection(unknown), false);
  assert.equal(registerDefinitiveRejection(409, 'document_register_source_changed'), true);
  assert.equal(registerDefinitiveRejection(403, 'document_register_origin_required'), true);
  assert.equal(registerDefinitiveRejection(422, 'document_register_validation_failed'), true);
  assert.equal(registerDefinitiveRejection(409, 'arbitrary_conflict'), false);
});
test('unknown outcome remains pinned across later source conflicts and authentication failures', () => {
  const exact = registerPendingRequest('review', { request_id: uuid(), expected_revision: 1 });
  assert.equal(registerPendingFailure(exact, { status: 409, detail: 'document_register_source_changed' }), null);
  let current = registerPendingFailure(exact, new TypeError('network response lost'));
  assert.equal(current.uncertain, true);
  for (const error of [{ status: 409, detail: 'document_register_source_changed' }, { status: 403, detail: 'document_register_origin_required' }, { status: 401 }, { status: 422, detail: 'document_register_validation_failed' }]) {
    current = registerPendingFailure(current, error);
    assert.equal(current.body, exact.body); assert.equal(current.requestId, exact.requestId); assert.equal(current.uncertain, true);
  }
  assert.equal(registerPendingFailure(exact, { status: 403, detail: 'document_register_origin_required' }, true).uncertain, true);
  assert.equal(registerOperationReceiptMatches(current, { operation_receipt: { request_id: current.requestId, operation: 'review', receipt_sha256: 'a'.repeat(64) } }), true);
  assert.equal(registerOperationReceiptMatches(current, { operation_receipt: { request_id: uuid(), operation: 'review', receipt_sha256: 'a'.repeat(64) } }), false);
  assert.equal(registerOperationReceiptMatches(current, { operation_receipt: { request_id: current.requestId, operation: 'apply', receipt_sha256: 'a'.repeat(64) } }), false);
});

test('number absence requires an explicit original check for every document kind, including CMR and proforma', () => {
  assert.ok(registerKinds.includes('proforma_invoice'));
  assert.ok(registerKinds.includes('statement'));assert.ok(registerKinds.includes('letter'));
  for (const document_kind of registerKinds.filter(kind=>kind!=='other')) {
    const row = {...newRegisterDocument(7, uuid, 1, 2),document_kind,confirmed:true,manual_reason:'Ankstesnis paaiškinimas'};
    const checked = updateRegisterDocument(row,'number_absence_confirmed',true);
    assert.equal(checked.document_number,'B/N');assert.equal(checked.number_absence_confirmed,true);
    assert.equal(checked.field_provenance.document_number,null);assert.equal(checked.confirmed,false);
    assert.match(checked.manual_reason,/^Ankstesnis paaiškinimas Patikrinus originalą/);
    assert.equal(row.document_number,null);assert.equal(checked.logical_id,row.logical_id);
    assert.deepEqual(registerReviewErrors([checked]),[]);
    assert.deepEqual(updateRegisterDocument(checked,'number_absence_confirmed',true),checked);
    const cleared = updateRegisterDocument(checked,'number_absence_confirmed',false);
    assert.equal(cleared.document_number,null);assert.equal(Object.hasOwn(cleared,'number_absence_confirmed'),false);
    assert.equal(cleared.manual_reason,'Ankstesnis paaiškinimas');
  }
});
test('missing OCR and OCR B/N stay unresolved, while real existing numbers cannot be overwritten by the checkbox', () => {
  for (const field_candidates of [[],[{...candidate.field_candidates[0],normalized_value:'B/N'}]]) {
    const rows=initializeRegisterDocuments({files:[{state:'available',document_id:7,analysis:{documents:[{...candidate,document_kind:'proforma_invoice',field_candidates}]}}]},uuid);
    assert.equal(rows[0].document_number,null);assert.equal(Object.hasOwn(rows[0],'number_absence_confirmed'),false);
    assert.equal(rows[0].confirmed,false);assert.equal(rows[0].document_kind,'proforma_invoice');
  }
  const row=initializeRegisterDocuments(preview,uuid)[0],before=structuredClone(row);
  assert.throws(()=>updateRegisterDocument(row,'number_absence_confirmed',true),/Esamas numeris neperrašytas/);
  assert.deepEqual(row,before);
  assert.throws(()=>updateRegisterDocument(row,'document_number','B/N'),/tik patikrinus originalą/);
  assert.equal(updateRegisterDocument(updateRegisterDocument(row,'document_number',''),'number_absence_confirmed',true).document_number,'B/N');
});
test('number, kind, page, split and merge changes invalidate absence and preserve unrelated fields', () => {
  const row=updateRegisterDocument({...newRegisterDocument(7,uuid,1,3),document_kind:'cmr',issue_date:'2026-10-29',issuer:'Synthetic issuer',manual_reason:'Date and issuer verified'},'number_absence_confirmed',true);
  for(const [field,value]of [['document_number','REAL-4'],['document_kind','awb'],['page_start',2],['page_end',2]]) {
    const next=updateRegisterDocument({...row,confirmed:true},field,value);
    assert.equal(Object.hasOwn(next,'number_absence_confirmed'),false);assert.equal(next.document_number,field==='document_number'?'REAL-4':null);
    assert.equal(next.confirmed,false);assert.equal(next.issue_date,row.issue_date);assert.equal(next.issuer,row.issuer);
    assert.equal(next.manual_reason,'Date and issuer verified');
  }
  const parts=splitRegisterDocument(row,1,uuid);
  for(const part of parts){assert.equal(part.document_number,null);assert.equal(Object.hasOwn(part,'number_absence_confirmed'),false);assert.equal(part.confirmed,false);}
  const merged=mergeRegisterDocuments(row,{...newRegisterDocument(7,uuid,4,4),document_number:'REAL-5',manual_reason:'Other source verified'});
  assert.equal(merged.document_number,'REAL-5');assert.equal(Object.hasOwn(merged,'number_absence_confirmed'),false);
  assert.equal(merged.issuer,row.issuer);assert.equal(merged.confirmed,false);
  const both=mergeRegisterDocuments(updateRegisterDocument({...newRegisterDocument(7,uuid,1,1),document_kind:'cmr'},'number_absence_confirmed',true),updateRegisterDocument({...newRegisterDocument(7,uuid,2,2),document_kind:'cmr'},'number_absence_confirmed',true));
  assert.equal(both.document_number,null);assert.equal(Object.hasOwn(both,'number_absence_confirmed'),false);
});
test('absence reason never truncates other human text and payload retains explicit assertion only when checked', () => {
  assert.throws(()=>updateRegisterDocument(newRegisterDocument(7,uuid),'number_absence_confirmed',true),/nustatykite dokumento rūšį/);
  const withReason=updateRegisterDocument({...newRegisterDocument(7,uuid),document_kind:'cmr',manual_reason:'Patikrintas failas'},'number_absence_confirmed',true);
  assert.doesNotMatch(withReason.manual_reason,/[\u0000-\u001f\u007f]/);
  const changedReason={...withReason,manual_reason:withReason.manual_reason+' Papildomas žmogaus sakinys.'};
  assert.equal(updateRegisterDocument(changedReason,'number_absence_confirmed',false).manual_reason,changedReason.manual_reason);
  const row={...newRegisterDocument(7,uuid),document_kind:'cmr',manual_reason:'A'.repeat(999)};
  assert.throws(()=>updateRegisterDocument(row,'number_absence_confirmed',true),/nepakanka vietos/);
  assert.equal(row.manual_reason.length,999);assert.equal(Object.hasOwn(row,'number_absence_confirmed'),false);
  const options={rows:[{...newRegisterDocument(7,uuid),document_kind:'cmr'}],revision:0,fingerprint:'a'.repeat(64),reviewed:true,reason:'Original reviewed',requestId:uuid()};
  assert.equal(Object.hasOwn(registerSaveRequest(options).documents[0],'number_absence_confirmed'),false);
  const checked=updateRegisterDocument(options.rows[0],'number_absence_confirmed',true);
  assert.equal(registerSaveRequest({...options,rows:[checked]}).documents[0].number_absence_confirmed,true);
  assert.match(registerReviewErrors([{...checked,manual_reason:'B/N'}]).join(' '),/nėra paaiškinimas/);
  assert.match(registerReviewErrors([{...checked,document_number:'REAL'}]).join(' '),/OCR citatos/);
  assert.match(registerReviewErrors([{...checked,field_provenance:{...checked.field_provenance,document_number:{page:1}}}]).join(' '),/OCR citatos/);
  const historical={...options.rows[0],document_number:'B/N',manual_reason:'Historical unchanged'};
  assert.deepEqual(registerSaveRequest({...options,rows:[historical]}).documents[0],historical);
  assert.equal(updateRegisterDocument(historical,'document_kind','letter').document_number,null);
  assert.equal(updateRegisterDocument(historical,'document_kind','letter').manual_reason,'Historical unchanged');
});

test('pasted absence explanations require explicit canonical B/N choice without blocking distinct real numbers', () => {
  const row=initializeRegisterDocuments(preview,uuid)[0],before=structuredClone(row);
  for(const value of ['B/N (be numerio)','B/N extra','b / n papildymas',' B / N ','Ｂ／Ｎ (be numerio)']) {
    assert.throws(()=>updateRegisterDocument(row,'document_number',value),/Paaiškinimą rašykite/);
    assert.deepEqual(row,before);
  }
  for(const value of ['B/N-123','B/N123','INV-2026-004'])assert.equal(updateRegisterDocument(row,'document_number',value).document_number,value);
});

