import {massProposalPayload, validMassProposal} from './massProposalReview.js';

const positive = v => Number.isSafeInteger(v) && v > 0;
const sha = v => typeof v === 'string' && /^[0-9a-f]{64}$/.test(v);
export const massWriteNotice = pending => pending
  ? 'Įrašymo rezultatas dar nepatvirtintas. Rodomas pasiūlymas, ne išsaugojimo būsena.'
  : 'Deklaracijos duomenys nepakeisti.';
export function massApplyPayload(preflight, journal, proposal, placement, reviewed, requestId, operation='apply') {
  if (reviewed !== true || typeof requestId !== 'string' ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(requestId) ||
      !validMassProposal(proposal,preflight,journal,placement) || proposal.state !== 'proposed' ||
      !['apply','rebind'].includes(operation) || proposal.placements[0].assessment.status !==
        (operation === 'rebind' ? 'already_present' : 'proposed')) throw new Error('mass_apply_review_required');
  return {...massProposalPayload(preflight,journal,placement),request_id:requestId,
    expected_proposal_fingerprint:proposal.proposal_fingerprint,reviewed_placements:true};
}

export function validMassApply(v, preflight) {
  return v !== null && typeof v === 'object' && !Array.isArray(v) &&
    v.record_id === preflight.record_id && v.source_dataset_id === preflight.dataset_id &&
    positive(v.dataset_id) && v.dataset_id !== preflight.dataset_id &&
    positive(preflight.version_no) && v.version_no === preflight.version_no + 1 &&
    sha(v.dataset_sha256) && v.dataset_sha256 !== preflight.dataset_sha256 && sha(v.preflight_fingerprint) &&
    ((v.changed === true && v.replayed === false) || (v.changed === false && v.replayed === true)) &&
    v.template_review_required === true && v.business_rules_checked === false &&
    v.ready_for_submission === false && v.handoff_available === false;
}
