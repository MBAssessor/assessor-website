// Presentation only: never mutate the saved ledger or human decisions.
export function documentRegisterGroup(kind) {
  if (['cmr', 'awb'].includes(kind)) return 0;
  if (kind === 'invoice') return 1;
  if (kind === 'packing_list') return 2;
  if (['origin_certificate', 'quality_certificate', 'veterinary_certificate'].includes(kind)) return 3;
  return 4;
}
export function orderRegisterDocuments(documents) {
  return documents.map((document, index) => ({ document, index }))
    .sort((a, b) => documentRegisterGroup(a.document.document_kind) - documentRegisterGroup(b.document.document_kind) || a.index - b.index)
    .map(item => item.document);
}
