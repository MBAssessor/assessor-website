"""Read-only proposed wording over current selected v3 review claims.

Only the top-level proposed_wording is displayable. Nested pure formatting is
returned for inspection of the candidate and can remain non-null when this preview
blocks it for unresolved identity claims or omitted matching review receipts.
"""

from pydantic import Field, ValidationError, field_validator
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from . import description_context_reviews as reviews
from . import description_links as links
from . import description_review_bundle as bundles
from . import description_review_facts as review_facts
from . import description_sources as sources
from .description_composition import FactSelection, _SHA256, _Strict
from .description_conflict_composition import (
    ConflictResolution, compose_conflict_description_claims,
)
from .description_review_bundle import DescriptionReviewBundleIn


CONTRACT_VERSION = 1
SCOPE = 'current_selected_review_claims_editorial_preview_only'


class DescriptionReviewCompositionIn(_Strict):
    review_selection: DescriptionReviewBundleIn
    expected_review_policy_sha256: str = Field(strict=True, min_length=64, max_length=64)
    expected_policy_result_fingerprint: str = Field(strict=True, min_length=64, max_length=64)
    selections: list[FactSelection] = Field(max_length=200)
    conflict_resolutions: list[ConflictResolution] = Field(max_length=200)

    @field_validator('expected_review_policy_sha256', 'expected_policy_result_fingerprint')
    @classmethod
    def exact_digest(cls, value):
        if _SHA256.fullmatch(value) is None:
            raise ValueError('description_review_composition_digest_invalid')
        return value

    @field_validator('selections', 'conflict_resolutions', mode='before')
    @classmethod
    def actual_list(cls, value):
        if type(value) is not list:
            raise ValueError('description_review_composition_list_required')
        return value


def _fail():
    raise packages.DeclarationAttachmentConflictError('description_review_composition_unavailable')


def preview_review_composition_in_session(db, *, schema, draft_id, actor_id,
                                          record_id, payload):
    """Reobserve full selected claims after pure composition in one transaction."""
    reviews.legacy_reviews._ids(draft_id, actor_id, record_id)
    reviews._schema(schema)
    if db.new or db.dirty or db.deleted or db.get_bind().dialect.name != 'postgresql':
        _fail()
    try:
        with db.begin_nested():
            reviews._read_committed(db)
            # The actual saved record and current dataset are authorized before
            # parsing caller choices or opening source originals.
            links._context(db, draft_id, actor_id, record_id)
            request = DescriptionReviewCompositionIn.model_validate(payload)
            selection = request.review_selection.model_dump(mode='json')
            first_witness = bundles._observe_description_review_sweep_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=selection)
            first = review_facts._build_review_fact_policy_from_bundle(first_witness.public_bundle)
            if (first['result_sha256'] != request.expected_review_policy_sha256
                    or first['policy_report']['result_fingerprint'] !=
                    request.expected_policy_result_fingerprint):
                _fail()
            composition = compose_conflict_description_claims(
                first['policy_input'],
                expected_policy_result_fingerprint=request.expected_policy_result_fingerprint,
                selections=[item.model_dump(mode='json') for item in request.selections],
                conflict_resolutions=[item.model_dump(mode='json')
                                      for item in request.conflict_resolutions])
            final_witness = bundles._observe_description_review_sweep_in_session(
                db, schema=schema, draft_id=draft_id, actor_id=actor_id,
                record_id=record_id, payload=selection)
            final = review_facts._build_review_fact_policy_from_bundle(final_witness.public_bundle)
            if final_witness != first_witness or final != first:
                _fail()
            blockers = list(composition['blockers'])
            if first['identity_conflicts']:
                blockers.append('identity_claims_require_review')
            if first['review_bundle']['unselected_matching_receipt_sha256s']:
                blockers.append('review_selection_incomplete')
            result = {
                'contract_version': CONTRACT_VERSION, 'scope': SCOPE,
                'display_contract': 'top_level_proposed_wording_only',
                'state': 'blocked' if blockers else 'editorial_candidate_requires_review',
                'review_policy_preview': first,
                'claim_composition': composition,
                'proposed_wording': composition['proposed_wording'] if not blockers else None,
                'blockers': blockers,
                'original_name_claims': composition['original_name_claims'],
                'approved_final_text': None,
                'requires_reverification': True,
                'protection_verified': False,
                'source_change_history_verified': False,
                'context_change_history_verified': False,
                'same_item_verified': False,
                'source_role_verified': False,
                'semantic_fact_verified': False,
                'source_evidence_verified': False,
                'description_sufficiency_assessed': False,
                'complete': False, 'approved': False, 'changed': False,
                'eligible_for_mapping': False, 'business_rules_checked': False,
                'ready_for_submission': False, 'handoff_available': False,
            }
            result['result_sha256'] = sources.artifact_digest(result)
            return result
    except (packages.DeclarationAttachmentAccessError,
            packages.DeclarationAttachmentNotFoundError, ValidationError):
        raise
    except (packages.DeclarationAttachmentError, SQLAlchemyError,
            ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise packages.DeclarationAttachmentConflictError(
            'description_review_composition_unavailable') from exc
