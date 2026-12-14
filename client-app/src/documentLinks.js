const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const sha = /^[0-9a-f]{64}$/;
export function checkedLinks(value, draftId) {
  if (value?.scope !== 'document_register_links' || value.contract_version !== 1 || value.draft_id !== draftId
      || !Number.isInteger(value.revision) || value.revision < 0 || !Number.isInteger(value.registry_revision)
      || typeof value.source_current !== 'boolean' || !sha.test(value.source_fingerprint)
      || value.can_apply !== false || value.can_send !== false || value.ready_for_submission !== false
      || !Array.isArray(value.packing_documents) || !Array.isArray(value.invoices)
      || !Array.isArray(value.history) || !Array.isArray(value.links)) throw new Error('Neatitinkanti dokumentų ryšių peržiūra.');
  if(value.supporting_documents!==undefined&&(!Array.isArray(value.supporting_documents)||value.supporting_documents.some(row=>!['cmr','quality_certificate','origin_certificate','veterinary_certificate'].includes(row.document_kind))))throw Error('Neatitinkantys pagrindžiantys dokumentai.');
  for (const row of [...value.packing_documents, ...value.invoices,...(value.supporting_documents||[])]) {
    if (!uuid.test(row.logical_id) || !Number.isInteger(row.document_id) || row.document_id <= 0
        || !Number.isInteger(row.page_start) || !Number.isInteger(row.page_end)
        || row.page_start < 1 || row.page_end < row.page_start) throw new Error('Neatitinkantis dokumento įrašas.');
  }
  for (const row of value.links) if (!uuid.test(row.packing_logical_id) || !uuid.test(row.invoice_logical_id)
      || !['current','stale','revoked'].includes(row.state)) throw new Error('Neatitinkanti ryšio būsena.');
  return value;
}
export function linkBinding(value) { return value ? `${value.registry_revision}:${value.source_fingerprint}` : ''; }
export function linkEvidenceBinding(value,packingId,invoiceId,evidence) {return evidence?JSON.stringify([linkBinding(value),packingId,invoiceId,evidence]):linkBinding(value);}
export function linkRequest({ value, action, packingId, invoiceId, reason, reviewed, reviewedBinding, requestId,reviewEvidence }) {
  const clean = typeof reason === 'string' ? reason.trim().normalize('NFC') : '';
  const supporting=value?.supporting_documents?.find(row=>row.logical_id===packingId);
  if(supporting){
    if(!reviewEvidence||!['direct','reviewed_chain'].includes(reviewEvidence.basis)||!Array.isArray(reviewEvidence.citations)
        ||reviewEvidence.citations.length<1||reviewEvidence.citations.length>4
        ||reviewEvidence.citations.some(row=>!uuid.test(row.logical_document_id)||!Number.isSafeInteger(row.page)||row.page<1||row.page>20
          ||typeof row.quote!=='string'||row.quote.trim()!==row.quote||row.quote.length<3||row.quote.length>300||/[\p{Cc}\p{Cf}\p{Cs}]/u.test(row.quote)))throw Error('Nurodykite tikslias peržiūrėtų originalų puslapių citatas.');
  }else if(reviewEvidence)throw Error('Pakavimo ryšiui šis peržiūros būdas netaikomas.');
  if (!value?.source_current || !uuid.test(requestId) || !['confirm','revoke'].includes(action)
      || !(value.packing_documents.some(row => row.logical_id === packingId)||supporting)
      || !value.invoices.some(row => row.logical_id === invoiceId)
      || reviewed !== true || reviewedBinding !== linkEvidenceBinding(value,packingId,invoiceId,reviewEvidence)
      || clean.length < 3 || clean.length > 1000 || /[\p{Cc}\p{Cf}\p{Cs}]/u.test(clean)) {
    throw new Error('Pasirinkite abu patvirtintus dokumentus, peržiūrėkite originalus ir įrašykite sprendimo paaiškinimą.');
  }
  return { request_id: requestId, action, packing_logical_id: packingId, invoice_logical_id: invoiceId,
    expected_revision: value.revision, expected_registry_revision: value.registry_revision,
    expected_source_fingerprint: value.source_fingerprint, reviewed: true, reason: clean,
    ...(reviewEvidence?{review_evidence:reviewEvidence}:{}) };
}
export function linkPending(request) { return { body: JSON.stringify(request), requestId: request.request_id, uncertain: false }; }
export function linkFailure(pending, error) {
  return !pending.uncertain && [401,403,404,409,422].includes(error?.status) ? null : {...pending, uncertain:true};
}
export function linkReceiptMatches(data, pending) {
  return data.operation_receipt?.request_id === pending.requestId
    && Number.isInteger(data.operation_receipt.revision) && sha.test(data.operation_receipt.receipt_sha256);
}
