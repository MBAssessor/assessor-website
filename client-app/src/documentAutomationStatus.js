// Job evidence, configuration readiness and a real model invocation are distinct.
import {attachmentAssessment} from './documentAttachmentJobs.js';
export function documentAutomationStatus(attachments, descriptions, draftId) {
  if (!Number.isSafeInteger(draftId) || attachments?.draft_id !== draftId || descriptions?.draft_id !== draftId ||
      attachments.contract_version !== 1 || descriptions.contract_version !== 1 ||
      !Array.isArray(attachments.jobs) || !Array.isArray(descriptions.targets) ||
      typeof attachments.enabled !== 'boolean' || typeof descriptions.worker_enabled !== 'boolean' ||
      typeof descriptions.worker_ready !== 'boolean' || typeof descriptions.source_current !== 'boolean')
    throw Error('automation_status_invalid');
  const current = attachments.jobs.filter(job => job.source_current === true);
  const assessments=current.map(attachmentAssessment).filter(Boolean);
  const proposals = descriptions.targets.map(target => target.proposal).filter(Boolean);
  const invoked = proposals.filter(p => p.identity?.model_invoked === true && typeof p.recorded_at === 'string' && Number.isFinite(Date.parse(p.recorded_at)));
  const last = invoked.sort((a,b) => Date.parse(b.recorded_at)-Date.parse(a.recorded_at))[0];
  return { attachments: { enabled: attachments.enabled, total: attachments.jobs.length,
    current: current.length, stale: attachments.jobs.length-current.length,
    pending: current.filter(j => ['queued','running'].includes(j.state)).length,
    needsReview: current.filter(j => j.state === 'needs_review').length,
    validatedResponses:assessments.filter(a => a.response_validated).length,
    policyMissing:assessments.filter(a => a.selection_status === 'workflow_policy_missing').length },
    descriptions: { enabled: descriptions.worker_enabled, ready: descriptions.worker_ready,
      sourceCurrent: descriptions.source_current, pending: descriptions.targets.filter(t => t.generation_pending === true).length,
      confirmed: descriptions.targets.filter(t => t.approved?.current === true && t.status === 'confirmed').length,
      lastInvocation: last ? {at:last.recorded_at,current:descriptions.source_current && last.current === true,model:last.identity.model || ''} : null } };
}
