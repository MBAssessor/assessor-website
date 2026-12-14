const clone = value => JSON.parse(JSON.stringify(value));
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

// Monetary values stay strings throughout the browser. Decimal arithmetic and
// reconciliation belong to the server; localized commas are never guessed.
export function goodsDecimal(value, { optional = false, positive = false } = {}) {
  if ((value === '' || value == null) && optional) return null;
  if (typeof value !== 'string' || !/^\d{1,16}(\.\d{1,6})?$/.test(value)) throw new Error('Skaičius turi būti neneigiamas dešimtainis tekstas su tašku, iki 16 sveikosios ir 6 trupmeninės dalies skaitmenų.');
  if (positive && !/[1-9]/.test(value)) throw new Error('Kiekis turi būti didesnis už nulį.');
  return value;
}

export function goodsPending(payload) {
  if (!uuidPattern.test(payload?.request_id || '')) throw new Error('Netinkamas užklausos identifikatorius.');
  return Object.freeze({ action: 'goods', requestId: payload.request_id, body: JSON.stringify(clone(payload)), uncertain: false, attempted: false });
}
export function goodsReceiptMatches(pending, response) {
  const receipt = response?.operation_receipt;
  return !!pending && receipt?.request_id === pending.requestId && Number.isSafeInteger(receipt?.revision) && receipt.revision > 0
    && /^[a-f0-9]{64}$/.test(receipt?.receipt_sha256 || '');
}
export function goodsFailure(pending, cause, acknowledged = false) {
  if (!pending) return null;
  const known = (cause?.status === 422 && (Array.isArray(cause.detail) || cause.detail === 'document_register_validation_failed'))
    || (cause?.status === 403 && cause.detail === 'document_register_origin_required')
    || (cause?.status === 409 && ['document_goods_registry_changed', 'document_register_source_changed', 'document_goods_revision_changed','document_goods_fact_allocation_changed'].includes(cause.detail));
  if (!pending.uncertain && !acknowledged && known) return null;
  return Object.freeze({ ...pending, uncertain: true });
}

export function goodsOriginalUrl(documentId) {
  if (!Number.isSafeInteger(documentId) || documentId <= 0) return null;
  return `/api/admin/draft_documents/${documentId}/download`;
}

export function newGoodsLine(invoiceId, uuid) {
  return { line_id: uuid(), logical_document_id: invoiceId, description: '', quantity: null, unit: null, unit_price: null,
    line_amount: '', currency: '', origin: null, hs_code: null, net_weight: null, mass_unit: null,
    conditions: null, field_provenance: {}, manual_reason: null };
}
export function updateGoodsLine(row, field, value) {
  const next = clone(row);
  next[field] = value === '' && !['description', 'line_amount', 'currency'].includes(field) ? null : value;
  if (row[field] !== next[field]) {
    delete next.field_provenance[field]; next.manual_reason = null;
    if (['origin','hs_code'].includes(field)) {
      next.document_fact_allocations=(next.document_fact_allocations||[]).filter(proof=>proof.field!==field);
      if(!next.document_fact_allocations.length)delete next.document_fact_allocations;
      if(row[field]!=null)delete next.packing_allocation;
    } else {
      delete next.packing_allocation;delete next.document_fact_allocations;
    }
    if (field === 'logical_document_id') next.field_provenance = {};
    if (field === 'net_weight' || field === 'gross_weight') next.mass_unit = next.net_weight == null && next.gross_weight == null ? null : 'kg';
  }
  return next;
}
export function goodsPackages(values) {
  if (values == null) return null;
  if (!Array.isArray(values) || !values.length || values.length > 200) throw new Error('Nurodykite 1–200 pakuočių įrašų arba palikite jas nežinomas.');
  const ids = new Set(), idPattern = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/;
  return values.map(value => {
    const countText = typeof value.count === 'number' && Number.isSafeInteger(value.count) ? String(value.count) : value.count;
    if (typeof countText !== 'string' || !/^[0-9]{1,10}$/.test(countText) || Number(countText) < 1 || Number(countText) > 1000000000) throw new Error('Pakuočių skaičius turi būti sveikasis skaičius nuo 1 iki 1 000 000 000.');
    if (!idPattern.test(value.package_id || '') || ids.has(value.package_id)) throw new Error('Pakuotės žyma turi būti unikali eilutėje, be tarpų (iki 128 simbolių).');
    ids.add(value.package_id);
    const parent = value.parent_package_id || null, marks = value.marks || null;
    if (parent && (!idPattern.test(parent) || parent === value.package_id)) throw new Error('Patikrinkite išorinės pakuotės žymą.');
    if (typeof value.type_code !== 'string' || !value.type_code.trim() || value.type_code !== value.type_code.trim() || value.type_code.length > 35
        || (marks !== null && (typeof marks !== 'string' || marks !== marks.trim() || marks.length > 512))) throw new Error('Patikrinkite pakuotės tipą ir ženklinimą.');
    return { package_id: value.package_id, type_code: value.type_code, count: Number(countText), marks, parent_package_id: parent };
  });
}
const canonical = value => JSON.stringify(value && typeof value === 'object' && !Array.isArray(value)
  ? Object.fromEntries(Object.keys(value).sort().map(key => [key, JSON.parse(canonical(value[key]))])) : value);
export function goodsImportSuggestions({ state, lines, totals, proposal }) {
  if (!state || proposal?.source_fingerprint !== state.source_fingerprint
      || proposal?.registry_revision !== state.registry_revision || proposal?.goods_revision !== state.revision
      || !Array.isArray(proposal.lines) || proposal.lines.length > 200 || !Array.isArray(proposal.invoice_totals)
      || proposal.invoice_totals.length > 200) throw new Error('Pasiūlymų kontekstas pasikeitė. Atnaujinkite abi peržiūras.');
  const result = clone(lines), resultTotals = clone(totals), proposalIds = new Set(), totalIds = new Set();
  const fields = ['description', 'quantity', 'unit', 'line_amount', 'currency', 'origin', 'hs_code', 'net_weight', 'gross_weight', 'mass_unit', 'conditions', 'packages'];
  let added = 0, filled = 0, conflicts = 0;
  for (const candidate of proposal.lines) {
    if (!uuidPattern.test(candidate.line_id || '') || proposalIds.has(candidate.line_id) || !state.confirmed_invoices?.some(invoice => invoice.logical_id === candidate.logical_document_id)) throw new Error('Pasiūlymas nepriskirtas patvirtintai sąskaitai arba kartojasi.');
    proposalIds.add(candidate.line_id);
    const current = result.find(row => row.line_id === candidate.line_id);
    if (!current) {
      const imported = clone(candidate);
      delete imported.unit_price;
      if (imported.field_provenance) delete imported.field_provenance.unit_price;
      result.push(imported); added++; continue;
    }
    if (current.logical_document_id !== candidate.logical_document_id) { conflicts++; continue; }
    const saved = state.lines?.find(row => row.line_id === current.line_id);
    // An intentionally cleared field is still unsaved input. Do not fill it
    // back, discard a staff reason, or reuse that old reason for new facts.
    if (current.manual_reason || (saved && canonical(current) !== canonical(saved))) {
      if (fields.some(field => candidate[field] != null && candidate[field] !== ''
          && canonical(current[field]) !== canonical(candidate[field]))) conflicts++;
      continue;
    }
    for (const field of fields) {
      if (candidate[field] == null || candidate[field] === '') continue;
      if (current[field] == null || current[field] === '') {
        current[field] = clone(candidate[field]); current.field_provenance ||= {};
        current.manual_reason = null;
        if (candidate.field_provenance?.[field]) current.field_provenance[field] = clone(candidate.field_provenance[field]);
        filled++;
      } else if (canonical(current[field]) !== canonical(candidate[field])) conflicts++;
    }
  }
  for (const total of proposal.invoice_totals) {
    const key = `${total.logical_document_id}:${total.currency}`;
    if (totalIds.has(key) || !state.confirmed_invoices?.some(invoice => invoice.logical_id === total.logical_document_id)) throw new Error('Sąskaitos sumos pasiūlymas kartojasi arba nepriskirtas patvirtintai sąskaitai.');
    totalIds.add(key);
    const current = resultTotals.find(row => row.logical_document_id === total.logical_document_id && row.currency === total.currency);
    if (!current) {
      // A removed total or an edited invoice/currency is unfinished input too.
      // Never resurrect it or introduce a second currency via an OCR import.
      if ((state.invoice_totals || []).some(row => row.logical_document_id === total.logical_document_id)
          || resultTotals.some(row => row.logical_document_id === total.logical_document_id)) conflicts++;
      else resultTotals.push(clone(total));
    }
    else if (current.goods_total !== total.goods_total) conflicts++;
  }
  if (result.length > 200 || resultTotals.length > 200) throw new Error('Pasiūlymai viršytų 200 eilučių ar sąskaitų sumų ribą.');
  return { lines: result, totals: resultTotals, added, filled, conflicts };
}
export function goodsGroup({ groupId, lineIds, lines, reason, reviewed }) {
  if (typeof groupId !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(groupId)
      || !Array.isArray(lineIds) || !lineIds.length || lineIds.length > 200 || new Set(lineIds).size !== lineIds.length) throw new Error('Pasirinkite grupės prekių eilutes.');
  if (reviewed !== true || typeof reason !== 'string' || reason.trim().length < 3 || reason.trim().length > 1000) throw new Error('Patvirtinkite grupės deklaravimo sąlygas ir įrašykite pagrindimą.');
  const members = lineIds.map(id => lines.find(line => line.line_id === id));
  if (members.some(line => !line)) throw new Error('Grupėje yra pašalinta prekės eilutė.');
  for (const key of ['currency', 'unit', 'origin', 'hs_code', 'conditions']) {
    if (members[0][key] == null || members.some(line => canonical(line[key]) !== canonical(members[0][key]))) throw new Error('Grupuoti galima tik vienodos valiutos, vienetų, kilmės, kodo ir patikrintų deklaravimo sąlygų eilutes. Nežinomų duomenų nespėkite.');
  }
  return { group_id: groupId, line_ids: [...lineIds], reviewed_conditions: true, reason: reason.trim() };
}
export function goodsSaveRequest({ state, lines, totals, groups = [], reviewed, reason, requestId }) {
  if (reviewed !== true || typeof reason !== 'string' || reason.trim().length < 3 || reason.trim().length > 1000) throw new Error('Peržiūrėkite eilutes ir įrašykite 3–1000 simbolių paaiškinimą.');
  if (!state?.can_edit || !Number.isSafeInteger(state.revision) || state.revision < 0
      || !Number.isSafeInteger(state.registry_revision) || state.registry_revision < 1 || !/^[a-f0-9]{64}$/.test(state.source_fingerprint || '')) throw new Error('Pirmiausia patvirtinkite aktualų dokumentų registrą.');
  const invoiceIds = new Set((state.confirmed_invoices || []).map(row => row.logical_id));
  if (!Array.isArray(lines) || lines.length < 1 || lines.length > 200 || !Array.isArray(totals) || totals.length < 1 || totals.length > 200) throw new Error('Reikia 1–200 prekių eilučių ir sąskaitų sumų.');
  const ids = new Set(), totalIds = new Set();
  const cleanLines = lines.map(row => {
    if (!uuidPattern.test(row.line_id || '') || ids.has(row.line_id) || !invoiceIds.has(row.logical_document_id)) throw new Error('Eilutė turi turėti unikalų ID ir patvirtintą sąskaitą.');
    ids.add(row.line_id);
    if (typeof row.description !== 'string' || !row.description.trim() || row.description.length > 2000 || row.description !== row.description.trim()) throw new Error('Įrašykite prekės aprašymą be tarpų pradžioje ir pabaigoje.');
    if (!/^[A-Z]{3}$/.test(row.currency) || (row.origin !== null && !/^[A-Z]{2}$/.test(row.origin))
        || (row.hs_code !== null && !/^(\d{6}|\d{8}|\d{10})$/.test(row.hs_code))) throw new Error('Patikrinkite valiutą (3 raidės), kilmę (2 raidės) ir HS kodą (6, 8 arba 10 skaitmenų).');
    const next = clone(row);
    // Historical unit_price is retained verbatim, without calculation or validation.
    for (const field of ['quantity', 'net_weight']) next[field] = goodsDecimal(row[field], { optional: true });
    if (row.gross_weight != null && row.gross_weight !== '') next.gross_weight = goodsDecimal(row.gross_weight);
    else delete next.gross_weight;
    const packages = goodsPackages(row.packages);
    if (packages !== null) next.packages = packages;
    else delete next.packages;
    next.line_amount = goodsDecimal(row.line_amount);
    next.manual_reason = row.manual_reason || reason.trim();
    return next;
  });
  const cleanTotals = totals.map(row => {
    const key = `${row.logical_document_id}:${row.currency}`;
    if (!invoiceIds.has(row.logical_document_id) || !/^[A-Z]{3}$/.test(row.currency) || totalIds.has(key)) throw new Error('Sąskaitos ir valiutos sumą įrašykite vieną kartą.');
    totalIds.add(key);
    return { ...clone(row), goods_total: goodsDecimal(row.goods_total), manual_reason: row.manual_reason || reason.trim() };
  });
  if (!Array.isArray(groups) || groups.length > 200) throw new Error('Leidžiama iki 200 prekių grupių.');
  const groupIds = new Set(), usedLines = new Set();
  const cleanGroups = groups.map(group => {
    const result = goodsGroup({ groupId: group.group_id, lineIds: group.line_ids, lines: cleanLines, reason: group.reason, reviewed: group.reviewed_conditions });
    if (groupIds.has(result.group_id) || result.line_ids.some(id => usedLines.has(id))) throw new Error('Prekės eilutė gali priklausyti tik vienai deklaravimo grupei.');
    groupIds.add(result.group_id); result.line_ids.forEach(id => usedLines.add(id));
    return result;
  });
  return { request_id: requestId, expected_revision: state.revision, expected_registry_revision: state.registry_revision,
    expected_source_fingerprint: state.source_fingerprint, reviewed: true, reason: reason.trim(), lines: cleanLines, invoice_totals: cleanTotals, groups: cleanGroups };
}

export function goodsPdfCandidates(value) {
  const keys = new Set(['description', 'quantity', 'unit', 'unit_price', 'line_amount', 'currency', 'origin', 'hs_code', 'net_weight']);
  if (!value || value.scope !== 'document_register_pdf_table_candidates' || !Number.isSafeInteger(value.registry_revision)
      || value.registry_revision < 0 || !/^[a-f0-9]{64}$/.test(value.source_fingerprint || '') || typeof value.source_current !== 'boolean'
      || value.complete !== false || value.eligible_for_mapping !== false || value.ready_for_submission !== false
      || !Array.isArray(value.candidates) || value.candidates.length > 200 || !Array.isArray(value.warnings)
      || value.warnings.some(warning => typeof warning !== 'string')) throw new Error('Neatitinkantis PDF lentelių pasiūlymų atsakymas.');
  const ids = new Set();
  for (const row of value.candidates) {
    if (typeof row.candidate_id !== 'string' || ids.has(row.candidate_id) || !uuidPattern.test(row.logical_document_id || '')
        || !goodsOriginalUrl(row.document_id) || !Number.isSafeInteger(row.page) || row.page < 1 || row.page > 20
        || row.status !== 'proposed' || row.requires_review !== true || !Array.isArray(row.fields) || !row.fields.length || row.fields.length > keys.size
        || !Array.isArray(row.issues) || row.issues.some(issue => typeof issue !== 'string')) throw new Error('Netinkamas PDF eilutės pasiūlymas.');
    ids.add(row.candidate_id); const names = new Set();
    for (const field of row.fields) {
      const source = field.source;
      if (!keys.has(field.field_name) || names.has(field.field_name) || typeof field.raw_value !== 'string'
          || !(field.normalized_value === null || field.normalized_value === field.raw_value)
          || !source || source.document_id !== row.document_id || source.page !== row.page || source.raw_value !== field.raw_value
          || !Number.isSafeInteger(source.start) || source.start < 0 || !Number.isSafeInteger(source.end) || source.end <= source.start
          || Array.from(source.raw_value).length !== source.end - source.start) throw new Error('PDF lauko citata neatitinka šaltinio.');
      names.add(field.field_name);
    }
  }
  // A stale registry must not expose its proposals as current recommendations.
  return { ...clone(value), candidates: value.source_current ? clone(value.candidates) : [] };
}
