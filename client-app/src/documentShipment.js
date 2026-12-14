import {validateCollectionReport} from './ex1Collection.js';
// The shipment worksheet is a reviewed preparation source, never transport authority.
export const shipmentFieldLabels = {
  currency: 'Valiuta', total_amount: 'Pasirinktų prekių sąskaitos suma',
  incoterm: 'Pristatymo sąlygos', incoterm_place: 'Pristatymo sąlygų vieta',
  gross_weight: 'Siuntos bruto kg', net_weight: 'Siuntos neto kg',
  package_count: 'Pakuočių skaičius', vehicle: 'Transporto numeris',
};
const sha = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const uuid = value => typeof value === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(value);
const revision = value => Number.isSafeInteger(value) && value >= 0;
const clone = value => JSON.parse(JSON.stringify(value));
const safeText = value => typeof value === 'string' && !/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/u.test(value);
const decimal = value => typeof value === 'string' && /^[0-9]{1,16}(?:\.[0-9]{1,6})?$/.test(value);

export function shipmentState(value, draftId) {
  if (!value || value.contract_version !== 1 || value.scope !== 'document_register_shipment'
      || value.draft_id !== draftId || !revision(value.revision) || !revision(value.registry_revision)
      || !revision(value.goods_revision) || !sha(value.source_fingerprint)
      || typeof value.source_current !== 'boolean' || typeof value.current !== 'boolean'
      || value.ready_for_submission !== false || value.handoff_available !== false
      || !Array.isArray(value.registry_documents) || value.registry_documents.length > 60
      || !Array.isArray(value.history) || value.history.length > 20 || !value.goods || !Array.isArray(value.goods.lines)
      || value.goods.lines.length > 200 || !Array.isArray(value.goods.invoice_totals)
      || value.goods.draft_id !== draftId || value.goods.can_apply !== false
      || value.goods.ready_for_submission !== false) throw new Error('Neatitinkantis siuntos duomenų atsakymas.');
  const docs = new Set(), lines = new Set();
  for (const entry of value.history) {
    if (!entry || !revision(entry.revision) || entry.revision < 1 || !sha(entry.receipt_sha256))
      throw new Error('Neatitinkanti siuntos sprendimų istorija.');
  }
  for (const doc of value.registry_documents) {
    if (!uuid(doc.logical_id) || docs.has(doc.logical_id) || !Number.isSafeInteger(doc.document_id)
        || doc.document_id < 1 || typeof doc.confirmed !== 'boolean'
        || !Number.isSafeInteger(doc.page_start) || !Number.isSafeInteger(doc.page_end)
        || doc.page_start < 1 || doc.page_end > 20 || doc.page_end < doc.page_start) throw new Error('Neatitinkantys registro dokumentai.');
    docs.add(doc.logical_id);
  }
  for (const line of value.goods.lines) {
    if (!uuid(line.line_id) || lines.has(line.line_id) || !uuid(line.logical_document_id)
        || typeof line.description !== 'string' || !decimal(line.line_amount)
        || !/^[A-Z]{3}$/.test(line.currency || '')) throw new Error('Neatitinkančios išsaugotos prekių eilutės.');
    lines.add(line.line_id);
  }
  return clone(value);
}

export function newShipmentFields() {
  return Object.keys(shipmentFieldLabels).map(field => ({ field, enabled: false, value: '', logical_document_id: '', page: 1, reason: '' }));
}

export function importShipmentFieldProposals(rows, state, lineIds = []) {
  const proposal = state?.field_proposals;
  if (!proposal) return { fields: clone(rows), lineIds: [...lineIds], changed: false };
  const binding = proposal.binding;
  if (!['shipment_field_proposals_v1','shipment_field_proposals_v2'].includes(proposal.version) || !sha(proposal.proposal_fingerprint)
      || proposal.requires_review !== true || proposal.can_apply !== false || proposal.can_send !== false
      || !binding || binding.source_fingerprint !== state.source_fingerprint
      || binding.registry_revision !== state.registry_revision || binding.goods_revision !== state.goods_revision
      || binding.shipment_revision !== state.revision || !Array.isArray(binding.line_ids)
      || new Set(binding.line_ids).size !== binding.line_ids.length
      || JSON.stringify([...binding.line_ids].sort()) !== JSON.stringify(state.goods.lines.map(row => row.line_id).sort())
      || !Array.isArray(proposal.fields) || proposal.fields.length > (proposal.version==='shipment_field_proposals_v1'?4:8))
    throw new Error('Dokumentų pasiūlymas pasikeitė. Atnaujinkite siuntos peržiūrą.');
  if (lineIds.length && JSON.stringify([...lineIds].sort()) !== JSON.stringify([...binding.line_ids].sort()))
    throw new Error('Bendri dokumentų pasiūlymai skirti visoms šios sąskaitos prekėms. Dalies duomenys neperrašyti.');
  const byField = new Map();
  for (const candidate of proposal.fields) {
    const packing=['gross_weight','package_count'].includes(candidate.field);
    const cmr=['incoterm_place','vehicle'].includes(candidate.field);
    const doc = state.registry_documents.find(doc => doc.logical_id === candidate.logical_document_id && doc.confirmed && doc.document_kind === (packing?'packing_list':cmr?'cmr':'invoice'));
    if (!['currency','total_amount','incoterm','net_weight','gross_weight','package_count','incoterm_place','vehicle'].includes(candidate.field) || byField.has(candidate.field)
        || !sha(candidate.candidate_id) || !safeText(candidate.value) || !candidate.value.trim()
        || !safeText(candidate.reason) || candidate.reason.trim().length < 3 || !doc
        || !candidate.evidence || !sha(candidate.evidence.source_sha256)
        || candidate.evidence.document_id !== doc.document_id || candidate.evidence.page !== candidate.page
        || candidate.page < doc.page_start || candidate.page > doc.page_end || candidate.requires_review !== true)
      throw new Error('Neatitinkantis dokumento šaltinio pasiūlymas. Laukai nepakeisti.');
    if(packing){
      const allocation=candidate.allocation_binding;
      if(proposal.version!=='shipment_field_proposals_v2'||candidate.scope!=='whole_selected_goods_from_explicit_packing_allocation'
        ||!allocation||allocation.goods_revision!==state.goods_revision||!revision(allocation.link_revision)||allocation.link_revision<1
        ||!sha(allocation.link_receipt_sha256)||!sha(allocation.packing_review_fingerprint)||!sha(allocation.manual_unit_decision_sha256)
        ||!Array.isArray(allocation.line_ids)||JSON.stringify([...allocation.line_ids].sort())!==JSON.stringify([...binding.line_ids].sort())
        ||(candidate.field==='gross_weight'&&!decimal(candidate.value))
        ||(candidate.field==='package_count'&&!/^[1-9][0-9]{0,8}$/.test(candidate.value)))
        throw new Error('Pakavimo pasiūlymui trūksta aktualaus išsaugoto palečių ir vieneto sprendimo.');
    }
    if(cmr){
      const source=candidate.cmr_binding,role=candidate.field==='vehicle'?'cmr_box25_departure_registration':'cmr_box15_named_delivery_place';
      if(proposal.version!=='shipment_field_proposals_v2'||candidate.scope!=='whole_selected_invoice_from_cmr_box5_reference'
        ||!source||source.source_fingerprint!==state.source_fingerprint||source.registry_revision!==state.registry_revision
        ||source.goods_revision!==state.goods_revision||source.role!==role||!sha(source.invoice_reference_sha256)
        ||!sha(source.layout_evidence_sha256)||!sha(source.invoice_incoterm_candidate_id)
        ||!source.relationship_evidence||source.relationship_evidence.document_id!==doc.document_id
        ||source.relationship_evidence.source_sha256!==candidate.evidence.source_sha256
        ||source.relationship_evidence.page<doc.page_start||source.relationship_evidence.page>doc.page_end
        ||!state.goods.lines.every(line=>line.logical_document_id===source.matched_invoice_logical_id))
        throw new Error('CMR pasiūlymui trūksta tikslaus ryšio su pasirinkta INV ir patikrinto laukelio šaltinio.');
    }
    byField.set(candidate.field, candidate);
  }
  let changed = false;
  const fields = rows.map(row => {
    const candidate = byField.get(row.field);
    if (!candidate || row.value || row.logical_document_id || row.reason || row.enabled || row.automatic_candidate) return clone(row);
    changed = true;
    return { ...row, enabled: true, value: candidate.value, logical_document_id: candidate.logical_document_id,
      page: candidate.page, reason: candidate.reason, source_evidence: clone(candidate.evidence),
      automatic_candidate: { candidate_id: candidate.candidate_id, proposal_fingerprint: proposal.proposal_fingerprint } };
  });
  return { fields, lineIds: changed && !lineIds.length ? [...binding.line_ids] : [...lineIds], changed };
}

export function shipmentApplyRequest({ state, draftId, lineIds, fields, reviewed, reason, requestId }) {
  shipmentState(state, draftId);
  if (!state.source_current || state.goods.source_current !== true || state.goods.report?.arithmetic_consistent !== true)
    throw new Error('Pirmiausia išsaugokite ir sutikrinkite aktualų dokumentų bei prekių registrą.');
  if (reviewed !== true || !safeText(reason) || reason.trim().length < 3 || reason.trim().length > 1000)
    throw new Error('Pažymėkite peržiūrą ir įrašykite 3–1000 ženklų pagrindimą.');
  if (!uuid(requestId) || !Array.isArray(lineIds) || lineIds.length < 1 || lineIds.length > 200
      || new Set(lineIds).size !== lineIds.length || lineIds.some(id => !uuid(id) || !state.goods.lines.some(line => line.line_id === id)))
    throw new Error('Pasirinkite išsaugotas šiai siuntai skirtas prekių eilutes.');
  if (lineIds.some(id => {
    const line = state.goods.lines.find(item => item.line_id === id);
    return !state.registry_documents.some(doc => doc.logical_id === line.logical_document_id && doc.document_kind === 'invoice' && doc.confirmed);
  })) throw new Error('Pasirinktų prekių sąskaita turi būti patvirtinta aktualiame registre.');
  const selectedInvoices = new Set(state.goods.lines.filter(line => lineIds.includes(line.line_id))
    .map(line => line.logical_document_id));
  const names = new Set();
  const selected = fields.filter(row => row.enabled).map(row => {
    if (!(row.field in shipmentFieldLabels) || names.has(row.field) || !safeText(row.value) || !row.value.trim()
        || row.value !== row.value.trim() || row.value.length > 300 || !safeText(row.reason)
        || row.reason.trim().length < 3 || row.reason.trim().length > 1000) throw new Error('Patikrinkite pasirinktų bendrų laukų reikšmes ir paaiškinimus.');
    names.add(row.field);
    const doc = state.registry_documents.find(item => item.logical_id === row.logical_document_id && item.confirmed);
    if (!doc || !Number.isSafeInteger(row.page) || row.page < doc.page_start || row.page > doc.page_end)
      throw new Error('Pasirinkite patvirtintą dokumentą ir jam priklausantį originalo puslapį.');
    if (['currency', 'total_amount', 'incoterm'].includes(row.field)
        && (doc.document_kind !== 'invoice' || !selectedInvoices.has(doc.logical_id)))
      throw new Error('Valiutos, sąskaitos sumos ir pristatymo sąlygų šaltinis turi būti pasirinktų prekių sąskaita.');
    if (['total_amount', 'gross_weight', 'net_weight'].includes(row.field) && !decimal(row.value)) throw new Error('Sumą ir mases įrašykite skaičiumi su tašku, be tarpų ar vieneto.');
    if (row.field === 'currency' && !/^[A-Z]{3}$/.test(row.value)) throw new Error('Valiutai reikia trijų didžiųjų raidžių.');
    if (row.field === 'package_count' && !/^[0-9]{1,9}$/.test(row.value)) throw new Error('Pakuočių skaičius turi būti sveikasis skaičius.');
    if (row.field === 'incoterm' && !['EXW', 'FCA', 'CPT', 'CIP', 'DAP', 'DPU', 'DDP', 'FAS', 'FOB', 'CFR', 'CIF'].includes(row.value)) throw new Error('Patikrinkite pristatymo sąlygų kodą.');
    if (row.automatic_candidate && (!sha(row.automatic_candidate.candidate_id) || !sha(row.automatic_candidate.proposal_fingerprint)))
      throw new Error('Programos pasiūlymo nuoroda nebegalioja. Atnaujinkite siuntos peržiūrą.');
    return { field: row.field, value: row.value, logical_document_id: row.logical_document_id, page: row.page, reason: row.reason.trim(),
      ...(row.automatic_candidate ? { automatic_candidate: clone(row.automatic_candidate) } : {}) };
  });
  if (names.has('incoterm_place') && !names.has('incoterm')) throw new Error('Pristatymo vietą rinkitės kartu su pristatymo sąlygomis.');
  return { request_id: requestId, expected_revision: state.revision, expected_registry_revision: state.registry_revision,
    expected_goods_revision: state.goods_revision, expected_source_fingerprint: state.source_fingerprint,
    line_ids: [...lineIds], fields: selected, reviewed: true, reason: reason.trim() };
}

export function shipmentPending(payload) {
  if (!uuid(payload?.request_id)) throw new Error('Neatitinkantis siuntos veiksmo identifikatorius.');
  return Object.freeze({ requestId: payload.request_id, body: JSON.stringify(payload), attempted: false, uncertain: false });
}
export function shipmentReceiptMatches(pending, value) {
  const r = value?.operation_receipt;
  return !!pending && r?.request_id === pending.requestId && r.operation === 'shipment'
    && revision(r.revision) && r.revision > 0 && sha(r.receipt_sha256) && sha(r.intent_sha256)
    && Number.isSafeInteger(r.actor_id) && r.actor_id > 0;
}
export function shipmentPendingFailure(pending, cause, acknowledged = false) {
  if (!pending) return null;
  const definitive = (cause?.status === 422 && (cause.detail === 'document_register_validation_failed' || Array.isArray(cause.detail)))
    || (cause?.status === 403 && cause.detail === 'document_register_origin_required')
    || (cause?.status === 409 && typeof cause.detail === 'string'
      && /^(?:document_shipment_|document_register_shipment_|document_register_(?:source_changed|revision_changed))/.test(cause.detail));
  if (!pending.uncertain && !acknowledged && definitive) return null;
  return Object.freeze({ ...pending, uncertain: true });
}

export function shipmentProposal(value, state) {
  const binding = value?.binding;
  const receipt = state?.history?.find(row => row.revision === state.revision)?.receipt_sha256;
  if (!state || state.current !== true || !value || value.draft_id !== state.draft_id || value.profile_id !== 'ex-ie515-3.10'
      || !value.declaration || !Array.isArray(value.declaration.children) || value.declaration.tag !== 'Declaration'
      || !sha(value.proposal_fingerprint) || !Array.isArray(value.initial_goods_identity)
      || !Array.isArray(value.initial_mif_invoice) || !Array.isArray(value.applied_fields)
      || !Array.isArray(value.blockers) || value.ready_for_submission !== false || value.handoff_available !== false
      || !binding || binding.source_fingerprint !== state.source_fingerprint
      || binding.registry_revision !== state.registry_revision || binding.goods_revision !== state.goods_revision
      || binding.shipment_revision !== state.revision || !sha(binding.shipment_receipt_sha256)
      || binding.shipment_receipt_sha256 !== receipt)
    throw new Error('Ruošinio šaltiniai arba revizijos neatitinka aktualios siuntos. Atnaujinkite peržiūrą.');
  if (value.transport_modes) {
    const t=value.transport_modes, allowed={border:'Declaration/GoodsShipment/Consignment/modeOfTransportAtBorder',inland:'Declaration/GoodsShipment/Consignment/inlandModeOfTransport'};
    if (!['proposed','todo'].includes(t.status) || !Array.isArray(t.todo) || !Array.isArray(t.sources) || !Array.isArray(t.fields) || t.fields.length>2
        || (t.status==='proposed' && t.fields.length!==2) || (t.status==='todo' && t.fields.length) || new Set(t.fields.map(f=>f.field)).size!==t.fields.length
        || t.fields.some(f=>!Object.hasOwn(allowed,f.field) || allowed[f.field]!==f.path || f.value!=='3' || !f.source?.logical_document_id))
      throw new Error('Netinkami transporto šaltinių pasiūlymai.');
  }
  if(value.collection_report)validateCollectionReport(value.collection_report);
  if(value.transport_vehicle){
    const t=value.transport_vehicle,base='Declaration/GoodsShipment/Consignment/DepartureTransportMeans/';
    const allowed={sequence:base+'sequenceNumber',departure_identification:base+'identificationNumber'};
    if(!['proposed','todo'].includes(t.status)||t.ready_for_submission!==false||!Array.isArray(t.fields)
      ||(t.status==='proposed'&&t.fields.length!==2)||(t.status==='todo'&&t.fields.length)
      ||new Set(t.fields.map(f=>f.field)).size!==t.fields.length
      ||t.fields.some(f=>allowed[f.field]!==f.path||!f.source?.logical_document_id
        ||(f.field==='sequence'?f.value!=='1':typeof f.value!=='string'||!f.value.trim()||f.value.length>35)))throw Error('Netinkamas transporto numerio pasiūlymas.');
  }
  if(value.document_references){
    const d=value.document_references;
    if(!['proposed','preserved','todo'].includes(d.status)||d.ready_for_submission!==false||d.requires_review!==true||d.customs_selection_confirmed!==false
      ||!Array.isArray(d.fields)||d.fields.length>600||!Array.isArray(d.candidates)
      ||d.fields.some(f=>!/^Declaration\/GoodsShipment\[1\]\/(?:SupportingDocument\[[1-9][0-9]?\]|Consignment\[1\]\/TransportDocument\[[1-9][0-9]?\])\/(?:sequenceNumber|referenceNumber|type)$/.test(f.path)
         ||!['sequenceNumber','referenceNumber','type'].includes(f.field)||typeof f.value!=='string'||!f.value||!f.path.endsWith('/'+f.field)||!f.source?.logical_document_id))throw Error('Netinkamos dokumentų nuorodos.');
  }
  if(value.security_policy){
    const s=value.security_policy;
    if(!['proposed','todo','preserved','not_applicable'].includes(s.status)||s.ready_for_submission!==false||!Array.isArray(s.fields)
      ||s.fields.length>1||(s.status==='proposed'&&s.fields.length!==1)||(s.status!=='proposed'&&s.fields.length)
      ||s.fields.some(f=>f.field!=='security'||f.path!=='Declaration/security'||f.value!=='2'))throw new Error('Netinkamas saugos požymio pasiūlymas.');
  }
  const goodsIds = new Set();
  for (const item of value.initial_goods_identity) {
    if (!uuid(item.goods_id) || goodsIds.has(item.goods_id)
        || !/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9][0-9]*\]$/.test(item.path || ''))
      throw new Error('Ruošinio prekių tapatybės neatitinka katalogo.');
    goodsIds.add(item.goods_id);
  }
  const invoiceIds = new Set();
  for (const item of value.initial_mif_invoice) {
    if (!goodsIds.has(item.goods_id) || invoiceIds.has(item.goods_id)
        || !/^[0-9]{1,16}(?:\.[0-9]{1,2})?$/.test(item.invoice_amount_text || ''))
      throw new Error('Ruošinio prekių sumų metaduomenys neatitinka patikrintos formos.');
    invoiceIds.add(item.goods_id);
  }
  return clone(value);
}
export function shipmentFormSource(proposal) {
  return { source_kind: 'document_register_shipment', draft_id: proposal.draft_id,
    expected_shipment_revision: proposal.binding.shipment_revision,
    expected_shipment_receipt_sha256: proposal.binding.shipment_receipt_sha256,
    expected_source_fingerprint: proposal.binding.source_fingerprint,
    expected_proposal_fingerprint: proposal.proposal_fingerprint, reviewed_scope: true };
}
