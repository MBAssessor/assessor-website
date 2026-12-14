const positive = value => Number.isSafeInteger(value) && value > 0;
const strings = value => Array.isArray(value) && value.every(item => typeof item === 'string');

function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (value && typeof value === 'object') return Object.fromEntries(
    Object.keys(value).sort().filter(key => value[key] !== undefined).map(key => [key, canonical(value[key])]),
  );
  return value;
}

// Memory-only identity: includes the complete document metadata (and review text),
// not only the original SHA, because a reprocess can change OCR without changing bytes.
// Never persist or log this key; sorting ignores harmless API object/file ordering.
export function documentRegisterSourceKey(draftId, documents = []) {
  return JSON.stringify({ draft_id: draftId, documents: documents.map(doc => JSON.stringify(canonical(doc))).sort() });
}

// Reject another draft or a future write-enabled contract instead of presenting it as this preview.
export function documentRegisterPreview(value, draftId) {
  if (!value || value.contract_version !== 1 || value.scope !== 'document_register_preview'
      || value.draft_id !== draftId || !positive(draftId) || value.requires_review !== true
      || value.can_apply !== false || !/^[a-f0-9]{64}$/i.test(value.source_fingerprint || '')
      || !Array.isArray(value.files)) return null;
  const ids = new Set();
  for (const file of value.files) {
    if (!file || !positive(file.document_id) || ids.has(file.document_id)
        || typeof file.filename !== 'string' || !strings(file.issues)
        || !['available', 'unavailable'].includes(file.state)) return null;
    ids.add(file.document_id);
    if (file.state === 'unavailable') continue;
    if (!/^[a-f0-9]{64}$/i.test(file.sha256 || '') || !file.analysis
        || !Array.isArray(file.analysis.documents) || !Array.isArray(file.analysis.unassigned_pages)
        || !file.analysis.unassigned_pages.every(item => item && positive(item.page) && typeof item.reason === 'string')) return null;
    const candidates = new Set();
    for (const candidate of file.analysis.documents) {
      if (!candidate || typeof candidate.candidate_id !== 'string' || !candidate.candidate_id
          || candidates.has(candidate.candidate_id) || !positive(candidate.page_start)
          || !positive(candidate.page_end) || candidate.page_end < candidate.page_start
          || typeof candidate.document_kind !== 'string' || candidate.status !== 'proposed'
          || !strings(candidate.uncertainties) || !Array.isArray(candidate.field_candidates)
          || !Array.isArray(candidate.kind_evidence)) return null;
      candidates.add(candidate.candidate_id);
      for (const field of candidate.field_candidates) {
        if (!field || typeof field.field_name !== 'string' || typeof field.raw_value !== 'string'
            || !positive(field.page) || field.page < candidate.page_start || field.page > candidate.page_end
            || !Number.isSafeInteger(field.start) || field.start < 0
            || !Number.isSafeInteger(field.end) || field.end < field.start
            || typeof field.method !== 'string' || !strings(field.uncertainties)
            || !(field.normalized_value == null || typeof field.normalized_value === 'string')) return null;
        if (field.field_name === 'document_date' && !['issue', 'loading', 'unknown'].includes(field.date_role)) return null;
        const roleEvidence = field.date_role_evidence;
        if (roleEvidence != null && (typeof roleEvidence.raw_value !== 'string' || !positive(roleEvidence.page)
            || roleEvidence.page < candidate.page_start || roleEvidence.page > candidate.page_end
            || !Number.isSafeInteger(roleEvidence.start) || roleEvidence.start < 0
            || !Number.isSafeInteger(roleEvidence.end) || roleEvidence.end <= roleEvidence.start)) return null;
      }
    }
  }
  return value;
}

const kinds = {
  cmr: 'CMR', awb: 'Oro važtaraštis / AWB', invoice: 'Sąskaita / INV', proforma_invoice: 'Išankstinė sąskaita / Proforma', packing_list: 'Įpakavimo lapas',
  quality_certificate: 'Kokybės sertifikatas', origin_certificate: 'Kilmės sertifikatas',
  certificate_of_origin: 'Kilmės sertifikatas', veterinary_certificate: 'Veterinarinis sertifikatas',
  export_veterinary_certificate: 'Eksporto veterinarinis sertifikatas',
  transit_veterinary_certificate: 'Tranzito veterinarinis sertifikatas', unknown: 'Rūšis nenustatyta — TODO',
  statement: 'Pažyma', letter: 'Raštas',
};
export const documentKindLabel = value => kinds[value] || `${value || 'Nenustatyta'} — patikrinti`;
export const documentDateRoleLabel = value => ({ issue: 'Išdavimo', loading: 'Pakrovimo', unknown: 'Nenustatyta — TODO' }[value] || 'Nenustatyta — TODO');

const issues = {
  document_source_or_review_unavailable: 'Originalo arba nuskaitymo patikra nebaigta; pasiūlymai negalimi.',
  ocr_uncertain: 'Atpažintas tekstas nepatikimas. Sutikrinkite su originalu.',
  boundaries_require_review: 'Patikrinkite dokumento pradžios ir pabaigos puslapius.',
  continuation_requires_review: 'Patikrinkite, ar pridėti puslapiai yra šio dokumento tęsinys.',
  unlabeled_reference_requires_review: 'Numeris siūlomas iš dokumento antraštės; sutikrinkite su originalu.',
  document_number_format_requires_review: 'Patikrinkite visą numerį, jo seriją ir tarpų užrašymą originale.',
  unresolved_continuation: 'Dokumento tęsinio nepavyko vienareikšmiškai susieti.',
  multiple_headings_same_page: 'Viename puslapyje rastos kelios antraštės.',
  purpose_unknown: 'Veterinarinio sertifikato paskirtis nenustatyta.',
  purpose_conflict: 'Rastos prieštaraujančios sertifikato paskirtys.',
  multiple_labeled_values: 'Rastos kelios galimos reikšmės. Reikia pasirinkti pagal originalą.',
  candidate_limit_reached: 'Rasta daug galimų reikšmių; dalis nepateikta. Patikrinkite originalą.',
  ambiguous_date_order: 'Dienos ir mėnesio tvarka neaiški; data nenormalizuota.',
  invalid_date: 'Data neatitinka kalendoriaus.',
  letterhead_issuer_requires_review: 'Išdavėjas siūlomas iš firminės antraštės; patikrinkite originalo antraštę ir antspaudą.',
  layout_unverified: 'Teksto išdėstymo ryšys nepatvirtintas; datos paskirtį sutikrinkite originale.',
  loading_date_requires_review: 'Tai pakrovimo datos pasiūlymas, ne išdavimo data; reikia žmogaus patikros ir pagrindimo.',
  date_role_requires_review: 'Datos paskirtį būtina patikrinti originale.',
  text_unavailable: 'Puslapio tekstas nepasiekiamas.',
  conflicting_headings: 'Puslapyje rastos skirtingų dokumentų rūšių antraštės.',
  document_kind_unknown: 'Dokumento rūšis nenustatyta.',
};
export const documentRegisterIssueLabel = value => issues[value] || value;

export function documentRegisterDownloadUrl(documentId) {
  return positive(documentId) ? `/api/admin/draft_documents/${documentId}/download` : null;
}
