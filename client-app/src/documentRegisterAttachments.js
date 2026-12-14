const positive = value => Number.isSafeInteger(value) && value > 0;
const sha = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const text = value => typeof value === 'string' && value.length <= 1000;
const statuses = new Set(['selected', 'excluded', 'unknown']);

export function attachmentSelectionUrl(draftId) {
  if (!positive(draftId)) throw new Error('Netinkamas juodraštis.');
  return `/api/admin/order_drafts/${draftId}/document_register/attachment_selection`;
}

export function attachmentSelection(value, draftId) {
  if (!value || value.contract_version !== 1 || value.draft_id !== draftId || !positive(draftId)
      || !Number.isSafeInteger(value.registry_revision) || value.registry_revision < 0 || value.registry_revision > 100
      || !sha(value.source_fingerprint) || typeof value.source_current !== 'boolean'
      || value.requires_review !== true || value.can_build !== false || value.ready_for_submission !== false
      || !value.policy || value.policy.version !== 1 || value.policy.official_rules_verified !== false
      || !['existing_staff_attachment_plan', 'unknown'].includes(value.policy.basis)
      || typeof value.policy.current !== 'boolean' || !text(value.policy.reason)
      || (value.policy.plan_fingerprint !== null && !sha(value.policy.plan_fingerprint))
      || !Array.isArray(value.documents) || value.documents.length > 60
      || !Array.isArray(value.coverage) || value.coverage.length > 30) throw new Error('Neatitinkantis priedų atrankos atsakymas.');
  const ids = new Set();
  for (const row of value.documents) {
    if (!row || typeof row.logical_id !== 'string' || ids.has(row.logical_id) || !positive(row.document_id)
        || !text(row.document_kind) || !statuses.has(row.proposed) || !text(row.reason) || row.requires_review !== true
        || !Array.isArray(row.pages) || !row.pages.length || row.pages.length > 20
        || row.pages.some((page, index) => !positive(page) || page > 20 || index > 0 && page !== row.pages[index - 1] + 1)
        || !Array.isArray(row.references) || row.references.length > 100
        || row.source_fingerprint !== value.source_fingerprint || row.registry_revision !== value.registry_revision
        || !(row.document_number === null || text(row.document_number))
        || !(row.issue_date === null || text(row.issue_date))) throw new Error('Netinkamas dokumento atrankos įrašas.');
    if (row.submission_number !== undefined && (typeof row.submission_number !== 'string' || !row.submission_number.trim() || row.submission_number.length > 128
        || row.proposed !== 'selected' || !value.policy.current)) throw new Error('Netinkamas pateikimo numeris.');
    ids.add(row.logical_id);
    if (row.document_date != null && (typeof row.document_date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(row.document_date)
        || !['issue','loading','unknown'].includes(row.document_date_role))) throw new Error('Netinkama dokumento datos paskirtis.');
    if (row.date_policy !== undefined && (!row.date_policy || row.date_policy.source !== 'iMDAS_3.10_SupportingDocument'
        || row.date_policy.validity_date_is_issue_date !== false || row.date_policy.missing_issue_date_alone_blocks_XML !== false
        || row.date_policy.specific_measure_checked !== false)) throw new Error('Netinkama dokumento datos taisyklė.');
    if (row.code_proposal !== undefined) {
      const p = row.code_proposal;
      if (!p || !['TODO','code_label_match','operator_selected'].includes(p.state)
          || !(p.state === 'operator_selected' ? p.authority === 'current_staff_attachment_plan'
            && value.source_current && value.policy.current && p.plan_fingerprint === value.policy.plan_fingerprint
            : p.authority === 'dated_LT_codelist_only')
          || p.applicability_confirmed !== false || p.can_apply !== false || !text(p.reason)
          || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(p.review_date)
          || ![p.code,p.candidate_code].every(code => code === null || typeof code === 'string' && /^[A-Z0-9]{2,8}$/.test(code))
          || ['code_label_match','operator_selected'].includes(p.state) && !p.code) throw new Error('Netinkamas dokumento kodo pasiūlymas.');
    }
    if (row.proposed !== 'unknown' && (!value.source_current || !value.policy.current)) throw new Error('Pasenęs atrankos pasiūlymas.');
  }
  const files = new Set();
  for (const file of value.coverage) {
    if (!positive(file.document_id) || files.has(file.document_id) || typeof file.complete !== 'boolean'
        || !(file.page_count === null || positive(file.page_count) && file.page_count <= 20)
        || !Array.isArray(file.pages) || file.pages.length !== (file.page_count || 0)
        || file.pages.some((page, index) => page.page !== index + 1 || !statuses.has(page.proposed)
          || !Array.isArray(page.logical_ids) || page.logical_ids.some(id => !ids.has(id)) || !text(page.reason))
        || file.complete && (file.page_count === null || file.pages.some(page => page.proposed === 'unknown'))) throw new Error('Neatitinkanti originalo puslapių apskaita.');
    files.add(file.document_id);
  }
  return value;
}

const reasons = {
  attachment_plan_missing: 'Dar nėra išsaugoto priedų pasirinkimo plano.',
  attachment_plan_stale: 'Priedų pasirinkimo planas paseno.',
  attachment_plan_invalid: 'Nepavyko patikrinti priedų pasirinkimo plano kilmės.',
  document_not_confirmed: 'Dokumentas registre dar nepatvirtintas.',
  registry_or_source_stale: 'Pasikeitė registro arba originalo duomenys.',
  original_page_coverage_unknown: 'Neužbaigta originalo puslapių apskaita.',
  exact_existing_staff_plan_reference: 'Sutampa su darbuotojo išsaugoto plano dokumentu ir visais jo puslapiais.',
  plan_reference_ambiguous_or_partial: 'Plano nuoroda apima dalį dokumento arba prieštarauja jo rekvizitams.',
  segment_not_referenced: 'Šis dokumentas plane nenurodytas; automatiškai jo neatmetame.',
  unassigned_or_overlapping_original_page: 'Puslapis nepriskirtas vienam aiškiam registro dokumentui.',
  staff_plan_only_not_customs_approval: 'Naudojamas darbuotojo planas. Oficialios muitinės taisyklės dar nepatvirtintos.',
};
export const attachmentReason = value => reasons[value] || (text(value) ? value : 'Reikia patikslinimo.');
