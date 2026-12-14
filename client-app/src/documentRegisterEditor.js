export const registerKinds = ['cmr', 'awb', 'invoice', 'proforma_invoice', 'packing_list', 'quality_certificate', 'origin_certificate', 'veterinary_certificate', 'statement', 'letter', 'other'];
export const registerFields = ['document_number', 'issue_date', 'document_date', 'issuer'];
export const registerDateRoles = ['issue', 'loading', 'unknown'];
const numberAbsenceReason = 'Patikrinus originalą patvirtinta, kad dokumento numeris nenurodytas.';
const clone = value => JSON.parse(JSON.stringify(value));
const emptyProvenance = () => ({ document_number: null, issue_date: null, issuer: null });
function clearNumberAbsence(row) {
  if (row.document_number === 'B/N') { row.document_number = null; row.field_provenance.document_number = null; }
  if (row.number_absence_confirmed === true) {
    const reason = row.manual_reason || '', suffix = ` ${numberAbsenceReason}`;
    row.manual_reason = reason === numberAbsenceReason ? null : reason.endsWith(suffix) ? reason.slice(0, -suffix.length) || null : row.manual_reason;
  }
  delete row.number_absence_confirmed;
  return row;
}
function hasDocumentDate(row) { return row.document_date != null || row.document_date_role != null; }
function invalidateDocumentDateRole(row) {
  if (hasDocumentDate(row)) row.document_date_role = 'unknown';
  if (Object.hasOwn(row.field_provenance, 'document_date')) row.field_provenance.document_date = null;
  return row;
}
export function newRegisterDocument(documentId, uuid, first = 1, last = first) {
  return { logical_id: uuid(), document_id: documentId, page_start: first, page_end: last,
    document_kind: 'other', purpose: 'unknown', document_number: null, issue_date: null, issuer: null,
    confirmed: false, field_provenance: emptyProvenance(), manual_reason: null };
}
export function initializeRegisterDocuments(preview, uuid) {
  return preview.files.filter(file => file.state === 'available').flatMap(file => file.analysis.documents.map(candidate => {
    const row = newRegisterDocument(file.document_id, uuid, candidate.page_start, candidate.page_end);
    row.document_kind = registerKinds.includes(candidate.document_kind) ? candidate.document_kind : 'other';
    row.purpose = row.document_kind === 'veterinary_certificate' && ['export', 'transit'].includes(candidate.purpose) ? candidate.purpose : 'unknown';
    for (const field of registerFields) {
      const candidates = candidate.field_candidates.filter(value => value.field_name === field && typeof value.normalized_value === 'string' && value.normalized_value.length);
      if (new Set(candidates.map(value => value.normalized_value)).size !== 1) continue;
      const value = candidates[0];
      if (field === 'document_date' && (!['issue', 'loading'].includes(value.date_role)
          || new Set(candidates.map(item => item.date_role)).size !== 1)) continue;
      // OCR alone cannot establish that the original has no number.
      if (field === 'document_number' && value.normalized_value.trim().toUpperCase() === 'B/N') continue;
      row[field] = value.normalized_value;
      row.field_provenance[field] = { page: value.page, start: value.start, end: value.end, raw_value: value.raw_value };
      if (field === 'document_date') row.document_date_role = value.date_role;
    }
    if (!Object.hasOwn(row, 'document_date_role')) {
      const roles = candidate.field_candidates.filter(value => value.field_name === 'document_date').map(value => value.date_role);
      if (roles.length && new Set(roles).size === 1 && ['issue', 'loading'].includes(roles[0])) row.document_date_role = roles[0];
    }
    return row;
  }));
}
export function updateRegisterDocument(row, field, value) {
  const result = clone(row);
  if (field === 'number_absence_confirmed') {
    if (value !== true) { clearNumberAbsence(result); result.confirmed = false; return result; }
    if (!registerKinds.includes(row.document_kind) || row.document_kind === 'other') throw new Error('Pirmiausia pagal originalą nustatykite dokumento rūšį.');
    if (row.document_number && !(row.number_absence_confirmed === true && row.document_number === 'B/N')) throw new Error('Pirmiausia sutikrinkite numerį su originalu. Esamas numeris neperrašytas.');
    const reason = row.manual_reason === numberAbsenceReason || (row.manual_reason || '').endsWith(` ${numberAbsenceReason}`) ? row.manual_reason
      : [row.manual_reason, numberAbsenceReason].filter(Boolean).join(' ');
    if (reason.length > 1000) throw new Error('Patvirtinimo paaiškinimui nepakanka vietos. Sutrumpinkite rankinių pakeitimų paaiškinimą ir patvirtinkite iš naujo.');
    return { ...result, number_absence_confirmed: true, document_number: 'B/N', confirmed: false,
      field_provenance: { ...result.field_provenance, document_number: null }, manual_reason: reason };
  }
  if (field === 'document_number' && value !== row.document_number && /^B\s*\/\s*N(?:$|\s|\()/i.test(String(value || '').normalize('NFKC').trim())) throw new Error('B/N galima pasirinkti tik patikrinus originalą ir pažymėjus, kad dokumento numeris nenurodytas. Paaiškinimą rašykite rankinių pakeitimų paaiškinimo lauke, ne numerio vietoje.');
  if (['document_number', 'document_kind', 'page_start', 'page_end'].includes(field) && row[field] !== value) clearNumberAbsence(result);
  if (['document_kind', 'page_start', 'page_end'].includes(field) && row[field] !== value) invalidateDocumentDateRole(result);
  if (field === 'document_date_role' && row[field] !== value && Object.hasOwn(result.field_provenance, 'document_date')) result.field_provenance.document_date = null;
  result[field] = value === '' && [...registerFields, 'manual_reason'].includes(field) ? null : value;
  if (field !== 'confirmed') result.confirmed = false;
  if (registerFields.includes(field) && row[field] !== result[field]) result.field_provenance[field] = null;
  if (field === 'document_kind' && value !== 'veterinary_certificate') result.purpose = 'unknown';
  if (['page_start', 'page_end'].includes(field)) for (const key of registerFields) {
    const evidence = result.field_provenance[key];
    if (evidence && (evidence.page < result.page_start || evidence.page > result.page_end)) result.field_provenance[key] = null;
  }
  return result;
}
export function splitRegisterDocument(row, afterPage, uuid) {
  if (!Number.isInteger(afterPage) || afterPage < row.page_start || afterPage >= row.page_end) throw new Error('Netinkama skaidymo riba.');
  const left = clearNumberAbsence(clone(row)), right = newRegisterDocument(row.document_id, uuid, afterPage + 1, row.page_end);
  left.page_end = afterPage; left.confirmed = false;
  right.document_kind = row.document_kind; right.purpose = row.purpose;
  for (const field of registerFields) {
    const evidence = row.field_provenance[field];
    if (evidence?.page > afterPage) {
      right[field] = row[field]; right.field_provenance[field] = clone(evidence);
      left[field] = null; left.field_provenance[field] = null;
      if (field === 'document_date') { right.document_date_role = row.document_date_role; delete left.document_date_role; }
    }
  }
  // A manual date has no page to assign it to; keep its value for comparison,
  // but revoke its role until the new document boundary is reviewed.
  if (hasDocumentDate(left) && !left.field_provenance.document_date) invalidateDocumentDateRole(left);
  return [left, right];
}
export function mergeRegisterDocuments(a, b) {
  const [left, right] = [a, b].map(row => clearNumberAbsence(clone(row))).sort((x, y) => x.page_start - y.page_start);
  if (left.document_id !== right.document_id || left.page_end + 1 !== right.page_start) throw new Error('Galima sujungti tik gretimus to paties failo dokumentus.');
  const result = clone(left); result.page_end = right.page_end; result.confirmed = false;
  if (left.document_kind !== right.document_kind) { result.document_kind = 'other'; result.purpose = 'unknown'; }
  if (left.purpose !== right.purpose) result.purpose = 'unknown';
  for (const field of registerFields) {
    if (left[field] && right[field] && left[field] !== right[field]) { result[field] = null; result.field_provenance[field] = null; }
    else if (!left[field] && right[field]) { result[field] = right[field]; result.field_provenance[field] = right.field_provenance[field]; }
  }
  const dates = [left, right].filter(hasDocumentDate);
  if (dates.length) {
    const one = dates[0], conflict = dates.some(row => row.document_date !== one.document_date || row.document_date_role !== one.document_date_role);
    if (conflict || left.document_kind !== right.document_kind) {
      result.document_date = null; result.document_date_role = 'unknown'; result.field_provenance.document_date = null;
    } else {
      if (one.document_date != null) result.document_date = one.document_date;
      if (one.document_date_role != null) result.document_date_role = one.document_date_role;
      if (one.field_provenance.document_date != null) result.field_provenance.document_date = clone(one.field_provenance.document_date);
    }
  }
  result.manual_reason = [left.manual_reason, right.manual_reason].filter(Boolean).join(' / ').slice(0, 1000) || null;
  return result;
}
export function registerReviewErrors(rows) {
  if (!Array.isArray(rows) || rows.length < 1 || rows.length > 60) return ['Registre turi būti 1–60 dokumentų.'];
  const errors = [], pages = new Set(), ids = new Set();
  rows.forEach((row, index) => {
    const label = `${index + 1} dokumentas`;
    if (ids.has(row.logical_id)) errors.push(`${label}: pasikartojantis identifikatorius.`);
    ids.add(row.logical_id);
    if (!Number.isInteger(row.page_start) || !Number.isInteger(row.page_end) || row.page_start < 1 || row.page_end > 20 || row.page_end < row.page_start) errors.push(`${label}: netinkamos puslapių ribos.`);
    else for (let page = row.page_start; page <= row.page_end; page++) {
      const key = `${row.document_id}:${page}`;
      if (pages.has(key)) errors.push(`${label}: ${page} puslapis jau priskirtas kitam dokumentui.`);
      pages.add(key);
    }
    if (row.issue_date && (!/^\d{4}-\d{2}-\d{2}$/.test(row.issue_date) || !Number.isFinite(Date.parse(row.issue_date)) || new Date(row.issue_date).toISOString().slice(0, 10) !== row.issue_date)) errors.push(`${label}: netinkama išdavimo data.`);
    if (row.document_date && (!/^\d{4}-\d{2}-\d{2}$/.test(row.document_date) || !Number.isFinite(Date.parse(row.document_date)) || new Date(row.document_date).toISOString().slice(0, 10) !== row.document_date)) errors.push(`${label}: netinkama dokumento data.`);
    if (row.document_date_role != null && !registerDateRoles.includes(row.document_date_role)) errors.push(`${label}: nežinoma dokumento datos paskirtis.`);
    if (row.document_date != null && !['issue', 'loading'].includes(row.document_date_role)) errors.push(`${label}: pagal originalą pasirinkite dokumento datos paskirtį.`);
    if (row.document_date == null && row.field_provenance?.document_date != null) errors.push(`${label}: datos šaltiniui reikia pačios dokumento datos.`);
    if (row.confirmed && row.document_date_role != null && row.document_date == null) errors.push(`${label}: dokumento data dar TODO; prieš patvirtindami įrašykite patikrintą datą arba palikite dokumentą nepatvirtintą.`);
    if (row.document_date != null && row.document_date_role === 'issue' && row.issue_date != null && row.document_date !== row.issue_date) errors.push(`${label}: dokumento ir išdavimo datos prieštarauja; sutikrinkite originalą.`);
    if (row.document_date != null && row.document_date_role === 'loading' && (!row.manual_reason || row.manual_reason.trim().length < 3)) errors.push(`${label}: paaiškinkite, kodėl pagal originalą naudojama pakrovimo data; tai nėra išdavimo data.`);
    if (row.number_absence_confirmed != null && row.number_absence_confirmed !== true) errors.push(`${label}: netinkamas numerio nebuvimo patvirtinimas.`);
    if (row.number_absence_confirmed === true && (!registerKinds.includes(row.document_kind) || row.document_kind === 'other')) errors.push(`${label}: prieš patvirtindami numerio nebuvimą nustatykite dokumento rūšį.`);
    if (row.number_absence_confirmed === true && (row.document_number !== 'B/N' || row.field_provenance?.document_number != null)) errors.push(`${label}: numerio nebuvimas turi būti aiškiai patvirtintas pagal originalą, be OCR citatos.`);
    if (row.number_absence_confirmed === true && (row.manual_reason || '').trim().toUpperCase() === 'B/N') errors.push(`${label}: paaiškinkite numerio nebuvimo patikrą originale; vien B/N nėra paaiškinimas.`);
    if (registerFields.some(field => row[field] != null && !row.field_provenance?.[field]) && (!row.manual_reason || row.manual_reason.trim().length < 3)) errors.push(`${label}: rankiniams rekvizitams būtinas paaiškinimas.`);
  });
  return [...new Set(errors)];
}
export function registerSaveRequest({ rows, revision, fingerprint, reviewed, reason, requestId }) {
  if (reviewed !== true) throw new Error('Pažymėkite, kad peržiūrėjote dokumentų ribas ir rekvizitus.');
  if (!reason || reason.trim().length < 3) throw new Error('Įrašykite pakeitimo priežastį (bent 3 simboliai).');
  if (!Number.isInteger(revision) || revision < 0 || !/^[0-9a-f]{64}$/.test(fingerprint || '')) throw new Error('Atnaujinkite registro šaltinius.');
  const errors = registerReviewErrors(rows);
  if (errors.length) throw new Error(errors.join(' '));
  return { request_id: requestId, expected_source_fingerprint: fingerprint, reviewed: true,
    expected_revision: revision, documents: clone(rows), reason: reason.trim() };
}
export function registerPageText(source, first, last) {
  if (!source || typeof source.text !== 'string' || !Array.isArray(source.pages)) return [];
  const points = Array.from(source.text);
  return source.pages.filter(page => page.page >= first && page.page <= last).map(page => ({
    page: page.page, text: points.slice(page.start, page.end).join(''), uncertain: page.uncertain !== false,
  }));
}

// Keep this exact body and request ID in memory until the server definitively
// acknowledges/rejects it. Never create a new ID just because a response was lost.
export function registerPendingRequest(action, payload) {
  if (!['review', 'apply'].includes(action) || typeof payload?.request_id !== 'string') throw new Error('Netinkama registro užklausa.');
  return Object.freeze({ action, requestId: payload.request_id, body: JSON.stringify(payload), uncertain: false, attempted: false });
}
export function registerDefinitiveRejection(status, detail) {
  return (status === 403 && detail === 'document_register_origin_required')
    || (status === 409 && ['document_register_revision_changed', 'document_register_source_changed'].includes(detail))
    || (status === 422 && (detail === 'document_register_validation_failed' || Array.isArray(detail)));
}
export function registerPendingFailure(pending, cause, acknowledged = false) {
  // A later rejection only describes that attempt. After an unknown response,
  // it cannot prove that the previous attempt did not commit.
  if (!pending) return null;
  if (!pending.uncertain && !acknowledged && registerDefinitiveRejection(cause?.status, cause?.detail)) return null;
  return Object.freeze({ ...pending, uncertain: true });
}
export function registerOperationReceiptMatches(pending, response) {
  const receipt = response?.operation_receipt;
  return !!pending && receipt?.request_id === pending.requestId && receipt?.operation === pending.action
    && /^[a-f0-9]{64}$/.test(receipt?.receipt_sha256 || '');
}
