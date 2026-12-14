"""Source-bound document review, additive preparation and shipment worksheet API."""
from fastapi import APIRouter, Depends, HTTPException, Response, Request, Query, Path
from typing import Literal
import base64
from hashlib import sha256
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from urllib.parse import urlsplit, quote

from app.core.deps import require_roles
from app.core.config import settings
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register.preview import inspect_register
from app.domain.document_register import reviews, preview
from app.domain.document_register.contracts import SaveReviewIn, ApplyIn
from app.domain.document_register import goods, pdf_lines, attachment_selection
from app.domain.document_register.goods import GoodsSaveIn
from app.domain.document_register import attachment_jobs
from app.domain.document_register import attachment_binding
from app.domain.document_register import shipment, shipment_context, goods_locations
from app.domain.document_register import reconciliation
from app.domain.document_register import reconciliation_layout
from app.domain.document_register import reconciliation_jobs
from app.domain.document_register import reconciliation_answers
from app.domain.document_register import customs_locations
from app.models.user import User
from app.models.draft_document import DraftDocument
from app.services.document_pipeline import verified_bytes

router = APIRouter()
original_router = APIRouter()
_ERROR_HEADERS = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}


class _AutomationRoute(APIRoute):
    """Include dependency/DTO failures in the new automation no-store boundary."""
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def protected(request):
            try:
                return await handler(request)
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), **_ERROR_HEADERS}
                raise
            except RequestValidationError as exc:
                raise HTTPException(422, detail='document_register_validation_failed', headers=_ERROR_HEADERS) from exc
        return protected


_automation_router = APIRouter(route_class=_AutomationRoute)
_original_page_router = APIRouter(route_class=_AutomationRoute)
_locations_router = APIRouter(route_class=_AutomationRoute)


def _headers(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'


def _mutation_origin(request, action):
    origin = urlsplit(request.headers.get('origin', ''))
    target = urlsplit(str(request.base_url))
    if (request.headers.get('x-document-register-action') != action
            or origin.scheme not in {'http', 'https'} or origin.netloc != target.netloc
            or origin.scheme != target.scheme or origin.path or origin.query or origin.fragment):
        raise HTTPException(403, detail='document_register_origin_required', headers=_ERROR_HEADERS)


def _operation(function, *args):
    try:
        return function(*args)
    except packages.DeclarationAttachmentAccessError as exc:
        raise HTTPException(403, detail='document_register_access_denied', headers=_ERROR_HEADERS) from exc
    except packages.DeclarationAttachmentNotFoundError as exc:
        raise HTTPException(404, detail='draft_not_found', headers=_ERROR_HEADERS) from exc
    except packages.DeclarationAttachmentConflictError as exc:
        code = str(exc)
        raise HTTPException(409, detail=code if (code.startswith(('document_register_', 'document_descriptions_')) or code in {
            'document_goods_revision_changed', 'document_goods_registry_changed'}) and len(code) < 100
                            else 'document_register_conflict', headers=_ERROR_HEADERS) from exc
    except (packages.DeclarationAttachmentValidationError, ValidationError, ValueError) as exc:
        raise HTTPException(422, detail='document_register_validation_failed', headers=_ERROR_HEADERS) from exc
    except SQLAlchemyError as exc:
        # A commit acknowledgement may have been lost; never claim no write.
        raise HTTPException(503, detail='document_register_outcome_unknown', headers=_ERROR_HEADERS) from exc


def _read_operation(function, *args):
    """A failed read has no ambiguous mutation/commit outcome."""
    def read():
        try:
            return function(*args)
        except SQLAlchemyError as exc:
            raise HTTPException(503, detail='document_register_temporarily_unavailable',
                                headers=_ERROR_HEADERS) from exc
    return _operation(read)


@router.get('/{draft_id}/document_register/reviews')
def document_register_reviews(draft_id: int, response: Response,
                              current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(reviews.inspect_reviews, draft_id, current_user.id)


@router.post('/{draft_id}/document_register/reviews')
def document_register_save(draft_id: int, payload: SaveReviewIn, request: Request, response: Response,
                           current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'review');_headers(response)
    return _operation(reviews.record_review, draft_id, current_user.id, payload)


@router.post('/{draft_id}/document_register/apply')
def document_register_apply(draft_id: int, payload: ApplyIn, request: Request, response: Response,
                            current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'apply');_headers(response)
    return _operation(reviews.apply_review, draft_id, current_user.id, payload)


def _original(document_id, actor_id):
    with packages.SessionLocal() as db:
        doc = db.get(DraftDocument, document_id)
        if doc is None:
            raise packages.DeclarationAttachmentNotFoundError('draft_not_found')
        draft, docs, client_id = packages._context(db, doc.draft_id, actor_id)
        if doc.id not in {item.id for item in docs} or not (doc.filename or '').lower().endswith('.pdf'):
            raise packages.DeclarationAttachmentNotFoundError('draft_not_found')
        try:
            _, job = preview._source(db, draft, doc, client_id)
            data = verified_bytes(job)
        except (ValueError, OSError) as exc:
            raise packages.DeclarationAttachmentConflictError('document_register_source_unavailable') from exc
        if not data.startswith(b'%PDF-'):
            raise packages.DeclarationAttachmentConflictError('document_register_pdf_unavailable')
        packages.log_event_system(db, 'document_register_original_viewed', client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft.id, 'document_id': doc.id, 'sha256': doc.sha256})
        return data, doc.filename


@router.get('/{draft_id}/document_register/goods')
def document_register_goods(draft_id: int, response: Response,
                            current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(goods.inspect_goods, draft_id, current_user.id)


@router.get('/{draft_id}/document_register/reconciliation')
def document_register_reconciliation(draft_id: int, response: Response,
                                     current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(reconciliation.inspect_reconciliation, draft_id, current_user.id)


@router.post('/{draft_id}/document_register/reconciliation/layout')
def document_register_reconciliation_layout(draft_id: int, payload: reconciliation_layout.LayoutIn,
                                           request: Request, response: Response,
                                           current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'layout'); _headers(response)
    return _operation(reconciliation_layout.compute_layout, draft_id, current_user.id, payload)


@_automation_router.get('/{draft_id}/document_register/reconciliation/jobs')
def document_reconciliation_jobs(draft_id: int, response: Response,
                                 current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(reconciliation_jobs.inspect_jobs, draft_id, current_user.id)


@_automation_router.post('/{draft_id}/document_register/reconciliation/jobs')
def document_reconciliation_jobs_refresh(draft_id: int, payload: reconciliation_jobs.RefreshIn,
                                        request: Request, response: Response,
                                        current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'reconciliation_jobs'); _headers(response)
    return _operation(reconciliation_jobs.refresh_jobs, draft_id, current_user.id, payload)


@_automation_router.get('/{draft_id}/document_register/reconciliation/answers')
def document_reconciliation_answers(draft_id: int, response: Response,
                                    current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(reconciliation_answers.inspect_answers, draft_id, current_user.id)


@_automation_router.post('/{draft_id}/document_register/reconciliation/answers')
def document_reconciliation_answer(draft_id: int, payload: reconciliation_answers.AnswerIn,
                                   request: Request, response: Response,
                                   current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'reconciliation_answers'); _headers(response)
    return _operation(reconciliation_answers.record_answer, draft_id, current_user.id, payload)


@_locations_router.get('/{draft_id}/document_register/locations')
def document_customs_locations(draft_id:int,response:Response,reply_id:int|None=None,carrier:str='',transport_mode:str='',direction:str='EX',
                              current_user:User=Depends(require_roles('admin','manager'))):
    _headers(response)
    return _read_operation(customs_locations.inspect_locations,draft_id,current_user.id,{'reply_id':reply_id,'carrier':carrier,'transport_mode':transport_mode,'direction':direction})

@_locations_router.get('/{draft_id}/document_register/correspondence')
def document_correspondence_waiting(draft_id:int,response:Response,
                                   current_user:User=Depends(require_roles('admin','manager'))):
    from app.domain.preparation.correspondence_waiting import inspect_draft
    _headers(response)
    return _read_operation(inspect_draft,draft_id,current_user.id)

@_locations_router.post('/{draft_id}/document_register/locations/apply')
def document_customs_locations_apply(draft_id:int,payload:customs_locations.ApplyIn,request:Request,response:Response,
                                    current_user:User=Depends(require_roles('admin','manager'))):
    _mutation_origin(request,'locations_apply');_headers(response)
    return _operation(customs_locations.apply_locations,draft_id,current_user.id,payload)

@_locations_router.post('/{draft_id}/document_register/locations/defaults')
def document_customs_locations_defaults(draft_id:int,payload:customs_locations.DefaultsIn,request:Request,response:Response,
                                       current_user:User=Depends(require_roles('admin'))):
    _mutation_origin(request,'locations_defaults');_headers(response)
    return _operation(customs_locations.save_defaults,draft_id,current_user.id,payload)

@_locations_router.get('/{draft_id}/document_register/goods_locations')
def document_goods_locations(draft_id:int,response:Response,
                            current_user:User=Depends(require_roles('admin','manager'))):
    _headers(response)
    return _read_operation(goods_locations.inspect_places,draft_id,current_user.id)

@_locations_router.post('/{draft_id}/document_register/goods_locations/save')
def document_goods_locations_save(draft_id:int,payload:goods_locations.SaveIn,request:Request,response:Response,
                                 current_user:User=Depends(require_roles('admin','manager'))):
    _mutation_origin(request,'goods_locations_save');_headers(response)
    return _operation(goods_locations.save_place,draft_id,current_user.id,payload)

router.include_router(_locations_router)
router.include_router(_automation_router)


@router.get('/{draft_id}/document_register/attachment_selection')
def document_register_attachment_selection(draft_id: int, response: Response,
                                           current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(attachment_selection.inspect_selection, draft_id, current_user.id)


@router.get('/{draft_id}/document_register/attachment_binding')
def document_attachment_binding(draft_id: int, response: Response, record_id: int = Query(..., gt=0),
                                expected_fingerprint: str | None = Query(None, pattern=r'^[0-9a-f]{64}$'),
                                current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(attachment_binding.inspect_binding, draft_id, current_user.id, record_id, expected_fingerprint)


def _jobs_result(value):
    return {**value, 'enabled': settings.D2_DOCUMENT_JOBS_ENABLED}


@router.get('/{draft_id}/document_register/attachment_jobs')
def document_attachment_jobs(draft_id: int, response: Response, request: Request,
                             ocr_metadata: Literal['1'] | None = Query(None),
                             current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    if request.scope.get('query_string', b'') not in (b'', b'ocr_metadata=1'):
        raise HTTPException(400, detail='document_ocr_metadata_query_invalid')
    if (ocr_metadata is None) != (request.scope.get('query_string', b'') == b''):
        raise HTTPException(400, detail='document_ocr_metadata_query_invalid')
    if ocr_metadata is not None and ocr_metadata != '1':
        raise HTTPException(400, detail='document_ocr_metadata_query_invalid')
    if ocr_metadata is not None:
        from app.core.global_mb_policy import is_designated_global_mb_admin
        if is_designated_global_mb_admin(current_user) is not True:
            raise HTTPException(403, detail='document_ocr_metadata_forbidden')
    value = _jobs_result(_read_operation(attachment_jobs.inspect_jobs, draft_id, current_user.id))
    if ocr_metadata is not None:
        from app.domain.drafts.text_extract import inspect_ocr_dependencies
        value = {**value, 'ocr_dependencies': inspect_ocr_dependencies()}
    return value

@router.post('/{draft_id}/document_register/attachment_jobs')
def document_attachment_jobs_queue(draft_id: int, payload: attachment_jobs.QueueIn, request: Request,
                                   response: Response, current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'attachment_jobs'); _headers(response)
    if not settings.D2_DOCUMENT_JOBS_ENABLED:
        raise HTTPException(503, detail='document_attachment_jobs_disabled')
    return _jobs_result(_operation(attachment_jobs.queue_jobs, draft_id, current_user.id, payload))


@router.get('/{draft_id}/document_register/attachment_jobs/{job_id}/copy')
def document_attachment_copy(draft_id: int, job_id: str, part: int | None = None,
                             current_user: User = Depends(require_roles('admin', 'manager'))):
    data, filename = _operation(attachment_jobs.read_copy, draft_id, current_user.id, job_id, part)
    return Response(data, media_type='application/pdf', headers={
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'SAMEORIGIN',
        'Content-Disposition': f"inline; filename*=UTF-8''{quote(filename)}",
    })


@router.post('/{draft_id}/document_register/goods')
def document_register_goods_save(draft_id: int, payload: GoodsSaveIn, request: Request, response: Response,
                                 current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'goods'); _headers(response)
    return _operation(goods.save_goods, draft_id, current_user.id, payload)


@router.get('/{draft_id}/document_register/shipment')
def document_register_shipment(draft_id: int, response: Response,
                              current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(shipment.inspect_shipment, draft_id, current_user.id)


@router.get('/{draft_id}/document_register/shipment/context')
def document_register_shipment_context(draft_id: int, response: Response, record_id: int | None = None,
                                      current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(shipment_context.inspect_context, draft_id, current_user.id, record_id)


@router.post('/{draft_id}/document_register/shipment/apply')
def document_register_shipment_apply(draft_id: int, payload: shipment.ShipmentApplyIn,
                                    request: Request, response: Response,
                                    current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'shipment'); _headers(response)
    return _operation(shipment.apply_shipment, draft_id, current_user.id, payload)


@router.post('/{draft_id}/document_register/shipment/proposal')
def document_register_shipment_proposal(draft_id: int, payload: shipment.ShipmentProposalIn,
                                       request: Request, response: Response,
                                       current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'shipment_proposal'); _headers(response)
    return _operation(shipment.build_shipment_proposal, draft_id, current_user.id, payload)


@router.get('/{draft_id}/document_register/pdf_lines')
def document_register_pdf_lines(draft_id: int, response: Response,
                                current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(pdf_lines.inspect_pdf_lines, draft_id, current_user.id)


@original_router.get('/{draft_document_id}/register_original')
def document_register_original(draft_document_id: int,
                                current_user: User = Depends(require_roles('admin', 'manager'))):
    data, filename = _operation(_original, draft_document_id, current_user.id)
    return Response(data, media_type='application/pdf', headers={
        'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff',
        'Content-Disposition':"inline; filename*=UTF-8''" + quote(filename, safe=''),
        'Content-Security-Policy':"frame-ancestors 'self'; object-src 'none'",
        'X-Frame-Options':'SAMEORIGIN'})


@_original_page_router.get('/{draft_document_id}/register_original/page/{page_number}')
def document_register_original_page(draft_document_id: int,
                                    page_number: int = Path(..., ge=1, le=200),
                                    expected_sha256: str = Query(..., pattern=r'^[0-9a-f]{64}$'),
                                    current_user: User = Depends(require_roles('admin', 'manager'))):
    # Reuse the complete same-client, CLEAN, canonical-path and SHA boundary.
    # The browser receives a static bitmap; it never executes PDF forms/scripts.
    data, _filename = _operation(_original, draft_document_id, current_user.id)
    digest = sha256(data).hexdigest()
    if digest != expected_sha256:
        raise HTTPException(409, 'document_register_source_changed', headers=_ERROR_HEADERS)
    from app.services.em_message_originals import _pdf_page, MAX_BYTES
    if len(data) > MAX_BYTES:
        raise HTTPException(413, 'pdf_original_size_limit', headers=_ERROR_HEADERS)
    # Existing subprocess renderer: pinned PDFium/Pillow, 2 shared slots,
    # timeout/resource limits, no forms/annotations and bounded PNG receipt.
    page = _pdf_page(data, page_number)
    return Response(base64.b64decode(page['image_base64'], validate=True), media_type='image/png', headers={
        'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; frame-ancestors 'self'",
        'X-Frame-Options': 'SAMEORIGIN',
        'X-Document-Source-SHA256': digest,
        'X-Document-Page-Number': str(page['page_number']),
        'X-Document-Page-Count': str(page['page_count']),
    })


original_router.include_router(_original_page_router)


@router.get('/{draft_id}/document_register')
def document_register_preview(draft_id: int, response: Response,
                              current_user: User = Depends(require_roles('admin', 'manager'))):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    try:
        return inspect_register(draft_id, current_user.id)
    except packages.DeclarationAttachmentAccessError as exc:
        raise HTTPException(403, detail='document_register_access_denied') from exc
    except packages.DeclarationAttachmentNotFoundError as exc:
        raise HTTPException(404, detail='draft_not_found') from exc
    except packages.DeclarationAttachmentConflictError as exc:
        raise HTTPException(409, detail='document_register_context_unavailable') from exc
    except packages.DeclarationAttachmentValidationError as exc:
        raise HTTPException(422, detail='document_register_limits_exceeded') from exc
    except SQLAlchemyError as exc:
        raise HTTPException(503, detail='document_register_temporarily_unavailable', headers=_ERROR_HEADERS) from exc


# Description sidecar keeps the original goods-v1 request/receipt schema unchanged.
from app.domain.document_register import descriptions
_descriptions_router = APIRouter(route_class=_AutomationRoute)

@_descriptions_router.get('/{draft_id}/document_register/goods/descriptions')
def document_goods_descriptions(draft_id: int, response: Response,
        current_user: User = Depends(require_roles('admin', 'manager'))):
    _headers(response)
    return _read_operation(descriptions.inspect_descriptions, draft_id, current_user.id)

@_descriptions_router.post('/{draft_id}/document_register/goods/descriptions/generate')
def document_goods_description_generate(draft_id: int, payload: descriptions.GenerateIn,
        request: Request, response: Response,
        current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'descriptions_generate'); _headers(response)
    return _operation(descriptions.generate_description, draft_id, current_user.id, payload)

@_descriptions_router.post('/{draft_id}/document_register/goods/descriptions/clarify')
def document_goods_description_clarify(draft_id: int, payload: descriptions.ClarifyIn,
        request: Request, response: Response,
        current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'descriptions_clarify'); _headers(response)
    return _operation(descriptions.clarify_description, draft_id, current_user.id, payload)

@_descriptions_router.post('/{draft_id}/document_register/goods/descriptions/confirm')
def document_goods_description_confirm(draft_id: int, payload: descriptions.ConfirmIn,
        request: Request, response: Response,
        current_user: User = Depends(require_roles('admin', 'manager'))):
    _mutation_origin(request, 'descriptions_confirm'); _headers(response)
    return _operation(descriptions.confirm_description, draft_id, current_user.id, payload)

router.include_router(_descriptions_router)


# Human document associations: separate from goods Save / Apply.
from app.domain.document_register import document_links
_document_links_router = APIRouter(route_class=_AutomationRoute)

@_document_links_router.get('/{draft_id}/document_register/links')
def document_links_read(draft_id:int,response:Response,
                        current_user:User=Depends(require_roles('admin','manager'))):
    _headers(response)
    return _read_operation(document_links.inspect_links,draft_id,current_user.id)

@_document_links_router.post('/{draft_id}/document_register/links')
def document_links_write(draft_id:int,payload:document_links.LinkIn,request:Request,response:Response,
                         current_user:User=Depends(require_roles('admin','manager'))):
    _mutation_origin(request,'document_links');_headers(response)
    return _operation(document_links.record_link,draft_id,current_user.id,payload)

router.include_router(_document_links_router)


from app.domain.document_register import attachment_bundle
_attachment_bundle_router = APIRouter(route_class=_AutomationRoute)


@_attachment_bundle_router.get('/{draft_id}/document_register/attachment_bundle')
def document_attachment_bundle_state(draft_id:int, response:Response, record_id:int=Query(...,gt=0),
                                     current_user:User=Depends(require_roles('admin','manager'))):
    _headers(response)
    return _operation(attachment_bundle.inspect_bundle,draft_id,current_user.id,record_id)


@_attachment_bundle_router.post('/{draft_id}/document_register/attachment_bundle')
def document_attachment_bundle_prepare(draft_id:int, payload:attachment_bundle.PrepareIn,
                                       request:Request,response:Response,
                                       current_user:User=Depends(require_roles('admin','manager'))):
    _mutation_origin(request,'attachment_bundle');_headers(response)
    if not settings.D2_DOCUMENT_JOBS_ENABLED:
        raise HTTPException(503,detail='document_attachment_jobs_disabled')
    return _operation(attachment_bundle.prepare_bundle,draft_id,current_user.id,payload)


router.include_router(_attachment_bundle_router)


# Internal carrier task preparation; never sends a message or edits an archive party.
from app.domain.document_register import carrier_preparation
_carrier_router=APIRouter(route_class=_AutomationRoute)

@_carrier_router.post('/{draft_id}/document_register/carrier/prepare')
def document_register_carrier_prepare(draft_id:int,payload:carrier_preparation.CarrierPrepareIn,
                                      request:Request,response:Response,
                                      current_user:User=Depends(require_roles('admin','manager'))):
    _mutation_origin(request,'carrier_prepare');_headers(response)
    return _operation(carrier_preparation.prepare_question,draft_id,current_user.id,payload)

router.include_router(_carrier_router)

from app.domain.document_register import carrier_decisions
_carrier_decision_router=APIRouter(route_class=_AutomationRoute)

@_carrier_decision_router.get('/{draft_id}/document_register/carrier')
def document_register_carrier_inspect(draft_id:int,response:Response,
                                      current_user:User=Depends(require_roles('admin','manager'))):
    _headers(response)
    return _operation(carrier_decisions.inspect_case,draft_id,current_user.id)

@_carrier_decision_router.post('/{draft_id}/document_register/carrier/decision')
def document_register_carrier_decision(draft_id:int,payload:carrier_decisions.DecisionIn,
                                      request:Request,response:Response,
                                      current_user:User=Depends(require_roles('admin','manager'))):
    _mutation_origin(request,'carrier_decision');_headers(response)
    return _operation(carrier_decisions.record,draft_id,current_user.id,payload)

router.include_router(_carrier_decision_router)
