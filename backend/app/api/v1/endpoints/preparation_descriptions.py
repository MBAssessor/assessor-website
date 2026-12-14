"""Scoped staff endpoints for description evidence, preview, and human review."""
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.deps import require_roles
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_access as access
from app.domain.preparation.description_documents import inspect_description_documents
from app.domain.preparation.description_context_links import ContextDescriptionLinkIn
from app.domain.preparation.description_context_reviews import ContextReviewIn
from app.domain.preparation.description_review_bundle import DescriptionReviewBundleIn
from app.domain.preparation.description_review_composition import DescriptionReviewCompositionIn
from app.domain.preparation.description_choices import ChoiceIn
from app.domain.preparation.description_apply import DescriptionApplyIn
from app.models.user import User


router = APIRouter()
_CODE = re.compile(r'[a-z][a-z0-9_]{0,127}\Z')


def _safe_code(value, fallback):
    return value if type(value) is str and _CODE.fullmatch(value) else fallback


def _operation(operation, *args):
    try:
        return operation(*args)
    except packages.DeclarationAttachmentAccessError as exc:
        raise HTTPException(403, detail=_safe_code(str(exc), 'attachment_access_denied')) from exc
    except packages.DeclarationAttachmentNotFoundError as exc:
        raise HTTPException(404, detail='draft_not_found') from exc
    except packages.DeclarationAttachmentConflictError as exc:
        raise HTTPException(409, detail=_safe_code(str(exc), 'description_conflict')) from exc
    except packages.DeclarationAttachmentValidationError as exc:
        errors = [_safe_code(value, 'description_validation_failed') for value in exc.errors]
        raise HTTPException(422, detail={'errors': errors, 'rejected': [],
                                         'package_filename': None}) from exc
    except ValidationError as exc:
        raise HTTPException(422, detail={'errors': ['description_request_invalid']}) from exc
    except SQLAlchemyError as exc:
        # An unavailable commit acknowledgement can follow a committed write.
        # Keep it distinct from a confirmed optimistic/pre-write rejection.
        raise HTTPException(503, detail='description_unavailable') from exc


@router.get('/{draft_id}/preparation/saved_forms/{record_id}/description/targets')
def description_targets(draft_id: int, record_id: int,
                        current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.targets, draft_id, current_user.id, record_id)


@router.get('/{draft_id}/preparation/description/documents')
def description_documents(draft_id: int,
                          current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(inspect_description_documents, draft_id, current_user.id)


@router.post('/{draft_id}/preparation/description/evidence')
def description_evidence(draft_id: int, payload: access.EvidenceIn,
                         current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.evidence, draft_id, current_user.id, payload)


@router.post('/{draft_id}/preparation/saved_forms/{record_id}/description/preview')
def description_preview(draft_id: int, record_id: int, payload: ContextDescriptionLinkIn,
                        current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.preview, draft_id, current_user.id, record_id, payload)


@router.get('/{draft_id}/preparation/description/reviews')
def description_reviews(draft_id: int,
                        current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.inspect_reviews, draft_id, current_user.id)


@router.post('/{draft_id}/preparation/saved_forms/{record_id}/description/reviews')
def description_record_review(draft_id: int, record_id: int, payload: ContextReviewIn,
                              current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.record_review, draft_id, current_user.id, record_id, payload)


@router.get('/{draft_id}/preparation/description/reviews/{receipt_sha256}/freshness')
def description_review_freshness(draft_id: int, receipt_sha256: str,
                                 current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.freshness, draft_id, current_user.id, receipt_sha256)


@router.post('/{draft_id}/preparation/saved_forms/{record_id}/description/facts')
def description_fact_policy(draft_id: int, record_id: int, payload: DescriptionReviewBundleIn,
                            current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.fact_policy, draft_id, current_user.id, record_id, payload)


@router.post('/{draft_id}/preparation/saved_forms/{record_id}/description/composition')
def description_composition_preview(
        draft_id: int, record_id: int, payload: DescriptionReviewCompositionIn,
        current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.composition_preview, draft_id, current_user.id, record_id, payload)


@router.get('/{draft_id}/preparation/description/choices')
def description_choices(draft_id: int,
                        current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.inspect_choices, draft_id, current_user.id)


@router.post('/{draft_id}/preparation/saved_forms/{record_id}/description/choices')
def description_record_choice(draft_id: int, record_id: int, payload: ChoiceIn,
                              current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.record_choice, draft_id, current_user.id, record_id, payload)


@router.get('/{draft_id}/preparation/description/choices/{receipt_sha256}/freshness')
def description_choice_freshness(
        draft_id: int, receipt_sha256: str,
        current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.choice_freshness, draft_id, current_user.id, receipt_sha256)


@router.get('/{draft_id}/preparation/description/applies')
def description_applies(draft_id: int,
                        current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.inspect_applies, draft_id, current_user.id)


@router.post('/{draft_id}/preparation/saved_forms/{record_id}/description/apply')
def description_apply_choice(draft_id: int, record_id: int, payload: DescriptionApplyIn,
                             current_user: User = Depends(require_roles('admin', 'manager'))):
    return _operation(access.apply_choice, draft_id, current_user.id, record_id, payload)
