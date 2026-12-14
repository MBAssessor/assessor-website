const uuid = value => typeof value === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value);
const jobId = value => uuid(value) || typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
const sha = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const positive = value => Number.isSafeInteger(value) && value > 0;
const states = new Set(['queued', 'running', 'needs_review', 'blocked', 'stale']);
const text = value => typeof value === 'string' && value.length <= 1000;

export function attachmentJobsUrl(draftId) {
  if (!positive(draftId)) throw new Error('Netinkamas juodraštis.');
  return `/api/admin/order_drafts/${draftId}/document_register/attachment_jobs`;
}
export function attachmentCopyUrl(draftId, identity, part = null) {
  if (!jobId(identity)) throw new Error('Netinkama kopija.');
  if (part !== null && (!positive(part) || part > 20)) throw new Error('Netinkama dokumento dalis.');
  return `${attachmentJobsUrl(draftId)}/${identity}/copy${part === null ? '' : `?part=${part}`}`;
}
export function attachmentJobRequest(requestId, fingerprint, profile = null) {
  if (!uuid(requestId) || !sha(fingerprint)) throw new Error('Netinkamas darbo prašymas.');
  if (profile !== null && profile !== 'page_parts_2500k_v1') throw new Error('Netinkamas kopijos profilis.');
  return { request_id: requestId, expected_source_fingerprint: fingerprint, ...(profile ? { copy_profile: profile } : {}) };
}
export function attachmentJobPending(draftId, requestId, fingerprint, profile = null) {
  attachmentJobsUrl(draftId);
  return Object.freeze({ draftId, requestId, body: JSON.stringify(attachmentJobRequest(requestId, fingerprint, profile)), uncertain: false, attempted: false });
}
export function attachmentJobAttempt(pending) {
  return Object.freeze({ ...pending, attempted: true, uncertain: pending.uncertain || pending.attempted });
}
export function attachmentJobFailure(pending, cause) {
  if (!pending) return null;
  const known = cause?.status === 401 || cause?.status === 403
    || cause?.status === 409 && cause?.detail === 'document_register_source_changed'
    || cause?.status === 422 && (cause?.detail === 'document_register_validation_failed' || Array.isArray(cause?.detail));
  if (!pending.uncertain && known) return null;
  return Object.freeze({ ...pending, uncertain: true });
}
function validReceipt(receipt, identities, full = false) {
  const keys = ['request_id', 'job_ids', 'receipt_sha256', ...(full ? ['intent_sha256'] : [])];
  return receipt && typeof receipt === 'object' && !Array.isArray(receipt)
    && Object.keys(receipt).length === keys.length && keys.every(key => Object.hasOwn(receipt, key))
    && uuid(receipt.request_id) && sha(receipt.receipt_sha256) && (!full || sha(receipt.intent_sha256))
    && Array.isArray(receipt.job_ids) && receipt.job_ids.length > 0 && receipt.job_ids.length <= 60
    && new Set(receipt.job_ids).size === receipt.job_ids.length
    && receipt.job_ids.every(id => jobId(id) && identities.has(id));
}
function sameReceipt(left, right) {
  return left.request_id === right.request_id && left.receipt_sha256 === right.receipt_sha256
    && left.job_ids.length === right.job_ids.length && left.job_ids.every((id, index) => id === right.job_ids[index]);
}
export function attachmentAssessment(job) {
  const a = job.ai_assessment;
  if (a === undefined) return null; // Earlier server: no diagnostic evidence.
  if (!a || a.scope !== 'attachment_preparation_proposals' ||
      !['not_assessed','workflow_policy_missing','unknown_proposal','proposal_only'].includes(a.selection_status) ||
      !['not_assessed','excerpt_only','retained_provenance'].includes(a.evidence_scope) ||
      typeof a.response_validated !== 'boolean' || a.response_validated !== (a.adapter_status === 'validated_proposals') ||
      !Array.isArray(a.document_types_without_rule) || a.document_types_without_rule.length > 60 ||
      !a.document_types_without_rule.every(text) || a.legal_obligations_verified !== false ||
      a.requires_review !== true || a.can_send !== false ||
      !(a.model_identity === null || a.model_identity && ['provider','model','version'].every(k => text(a.model_identity[k]))))
    throw Error('Netinkamas DI vertinimo kvitas.');
  return a;
}
export function attachmentJobGroups(jobs) {
  return {current:jobs.filter(j => j.source_current === true),history:jobs.filter(j => j.source_current !== true)};
}
export function attachmentSelectionLabel(job) {
  const a=attachmentAssessment(job);
  if (a?.selection_status === 'workflow_policy_missing') return 'Muitinei skirtų dokumentų atrankos taisyklės dar nesusietos';
  if (a?.selection_status === 'not_assessed') return 'Atranka dar nevertinta';
  return job.selection_proposal === 'selected' ? 'Siūlo pridėti — nepatvirtinta' :
    job.selection_proposal === 'excluded' ? 'Siūlo nepridėti — nepatvirtinta' : 'Trūksta pagrindo atrankai / TODO';
}
export function attachmentJobsResponse(value, draftId) {
  if (!value || value.contract_version !== 1 || value.draft_id !== draftId || !positive(draftId)
      || !sha(value.source_fingerprint) || !Number.isSafeInteger(value.registry_revision) || value.registry_revision < 0
      || typeof value.enabled !== 'boolean' || value.requires_review !== true || value.can_send !== false
      || !Array.isArray(value.jobs) || value.jobs.length > 60) throw new Error('Neatitinkanti darbų eiga.');
  const identities = new Set();
  for (const job of value.jobs) {
    if (!job || !jobId(job.job_id) || identities.has(job.job_id) || !positive(job.document_id)
        || !text(job.candidate_id) || !text(job.document_kind) || !states.has(job.state)
        || !(job.reason === null || text(job.reason)) || typeof job.source_current !== 'boolean' || typeof job.copy_available !== 'boolean'
        || job.requires_review !== true || job.can_send !== false || !Array.isArray(job.pages) || !job.pages.length || job.pages.length > 20
        || job.pages.some((p, index) => !positive(p) || p > 20 || index > 0 && p !== job.pages[index - 1] + 1)
        || job.copy_available && (!job.source_current || job.state !== 'needs_review' || !sha(job.output_sha256)
          || !positive(job.output_size) || job.output_size > 15 * 1024 * 1024)) throw new Error('Netinkamas kopijos darbas.');
    identities.add(job.job_id);
    attachmentAssessment(job);
    if (job.copy_profile !== undefined && job.copy_profile !== null && job.copy_profile !== 'page_parts_2500k_v1') throw new Error('Nežinomas kopijos profilis.');
    if (job.parts !== undefined) {
      if (!Array.isArray(job.parts) || job.parts.length > 20) throw new Error('Netinkamos dokumento dalys.');
      const pages = [];
      for (const [index, part] of job.parts.entries()) {
        if (part.part_number !== index + 1 || part.part_count !== job.parts.length || !sha(part.sha256)
            || !positive(part.size) || part.size > 2500000 || !Array.isArray(part.pages) || !part.pages.length
            || part.pages.some(p => !positive(p))) throw new Error('Netinkama dokumento dalis.');
        pages.push(...part.pages);
      }
      if (job.parts.length && (job.copy_profile !== 'page_parts_2500k_v1' || pages.length !== job.pages.length
          || pages.some((p,index) => p !== job.pages[index]))) throw new Error('Praleisti arba pasikartojantys puslapiai.');
      if (job.copy_profile === 'page_parts_2500k_v1' && job.copy_available && !job.parts.length) throw new Error('Trūksta dokumento dalių.');
    } else if (job.copy_profile === 'page_parts_2500k_v1') throw new Error('Trūksta dokumento dalių.');
  }
  if (!Array.isArray(value.operation_receipts) || value.operation_receipts.length > 20) throw new Error('Netinkami darbų kvitai.');
  const requests = new Set();
  for (const receipt of value.operation_receipts) {
    if (!validReceipt(receipt, identities) || requests.has(receipt.request_id)) throw new Error('Netinkamas darbo kvitas.');
    requests.add(receipt.request_id);
  }
  if (value.operation_receipt !== null && (!validReceipt(value.operation_receipt, identities, true)
      || !value.operation_receipts.some(receipt => sameReceipt(receipt, value.operation_receipt)))) throw new Error('Nesutampantis darbo kvitas.');
  return value;
}
export function attachmentJobAcknowledged(pending, response, fromPost = false) {
  if (!pending) return false;
  try { attachmentJobsResponse(response, pending.draftId); } catch { return false; }
  return fromPost ? response.operation_receipt?.request_id === pending.requestId
    : response.operation_receipts.some(receipt => receipt.request_id === pending.requestId);
}
export const attachmentJobState = value => ({ queued: 'Laukia eilėje', running: 'Apdorojama',
  needs_review: 'Parengta peržiūrai', blocked: 'Sustabdyta — reikia patikslinti', stale: 'Šaltinis pasikeitė' })[value] || 'Nežinoma';
