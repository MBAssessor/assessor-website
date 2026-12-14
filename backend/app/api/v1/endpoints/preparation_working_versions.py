"""Cookie-authenticated staff entry; no reprocess, Confirm or Order creation."""
from uuid import UUID
from copy import deepcopy
from fastapi.encoders import jsonable_encoder
from app.services.audit import log_event
from fastapi import APIRouter,Depends,HTTPException,Request,Query
from pydantic import BaseModel,ConfigDict,Field,StrictBool,StrictInt
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from app.core.deps import get_db,require_roles
from app.core.client_resource_access import ResourceOwnershipError
from app.models.user import User
from app.domain.drafts import working_versions as working
from app.domain.drafts.working_sources import WorkingVersionConflict
from app.domain.drafts import working_result
from app.domain.declarations import attachment_packager as packages
from app.api.v1.endpoints.document_register import _mutation_origin,_AutomationRoute

class WorkingJSONResponse(JSONResponse):
    def __init__(self,content,*args,**kwargs):
        headers={**(kwargs.pop('headers',None) or {}),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}
        super().__init__(content,*args,headers=headers,**kwargs)

router=APIRouter(route_class=_AutomationRoute,default_response_class=WorkingJSONResponse)
class CreateWorkingVersionIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    expected_parent_source_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    reviewed_source:StrictBool

class PublishWorkingResultIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    record_id:StrictInt=Field(gt=0)
    expected_dataset_id:StrictInt=Field(gt=0)
    expected_dataset_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_preview_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_target_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_result_revision:StrictInt=Field(ge=0)
    reviewed_mapping:StrictBool

SOURCE_ERRORS=(packages.DeclarationAttachmentAccessError,packages.DeclarationAttachmentConflictError,
    packages.DeclarationAttachmentValidationError,packages.DeclarationAttachmentNotFoundError)

@router.get('/working_result_for_order/{order_id}')
def get_order_working_result(order_id:int,db:Session=Depends(get_db),current_user:User=Depends(require_roles('admin','manager'))):
    try:return working_result.read_for_order(db,order_id,current_user)
    except (ResourceOwnershipError,WorkingVersionConflict) as error:raise _error(error) from error

@router.get('/{working_id}/working_result')
def preview_working_result(working_id:int,record_id:int=Query(gt=0),db:Session=Depends(get_db),
    current_user:User=Depends(require_roles('admin','manager'))):
    try:return working_result.preview(db,working_id,current_user,record_id)
    except (ResourceOwnershipError,WorkingVersionConflict) as error:raise _error(error) from error
    except SOURCE_ERRORS as error:raise HTTPException(409,'working_result_source_not_current') from error

class _WorkingAuditFinalizer:
    """Request-local deferral only; existing audit helper owns hash/lock/commit."""
    def __init__(self,db,actor,request,event_type):
        self.db,self.actor,self.request,self.event_type=db,actor,request,event_type
        self.pending=None;self.replayed=False;self.finished=False
    def record(self,db,event_type,client_id,user_id,request,meta_dict=None,*,commit=True):
        if (self.finished or self.replayed or self.pending is not None or commit is not False
                or db is not self.db or request is not self.request or event_type!=self.event_type
                or type(client_id) is not int or client_id<=0 or type(user_id) is not int
                or user_id!=self.actor.id or type(meta_dict) is not dict):
            raise RuntimeError('working_audit_deferral_contract')
        self.pending=(client_id,user_id,deepcopy(meta_dict))
    def replay(self):
        if self.finished or self.replayed or self.pending is not None:
            raise RuntimeError('working_audit_replay_contract')
        self.replayed=True
    def finish(self):
        if self.finished:raise RuntimeError('working_audit_already_finalized')
        if self.replayed:
            if self.pending is not None:raise RuntimeError('working_audit_replay_with_event')
            self.db.rollback() # release unchanged replay/read row locks; no new audit
        else:
            if self.pending is None:raise RuntimeError('working_audit_missing_event')
            client_id,user_id,meta=self.pending
            log_event(self.db,self.event_type,client_id,user_id,self.request,meta,commit=True)
        self.finished=True


@router.post('/{working_id}/working_result')
def publish_working_result(working_id:int,payload:PublishWorkingResultIn,request:Request,
    db:Session=Depends(get_db),current_user:User=Depends(require_roles('admin','manager'))):
    try:
        _mutation_origin(request,'working_result')
        audit=_WorkingAuditFinalizer(db,current_user,request,'preparation.working_version.result_applied')
        result=working_result.publish(db,working_id,current_user,request,payload,audit=audit)
        response=WorkingJSONResponse(jsonable_encoder(result))
        audit.finish();return response
    except (ResourceOwnershipError,WorkingVersionConflict) as error:
        db.rollback();raise _error(error) from error
    except SOURCE_ERRORS as error:
        db.rollback();raise HTTPException(409,'working_result_source_not_current') from error
    except BaseException:
        db.rollback();raise

def _error(error):
    if isinstance(error,ResourceOwnershipError):return HTTPException(403,'working_version_access_denied')
    return HTTPException(409,str(error))

@router.get('/{parent_id}/working_version')
def get_working_version(parent_id:int,db:Session=Depends(get_db),current_user:User=Depends(require_roles('admin','manager'))):
    try:return working.inspect(db,parent_id,current_user)
    except (ResourceOwnershipError,WorkingVersionConflict) as error:raise _error(error) from error

@router.post('/{parent_id}/working_version')
def create_working_version(parent_id:int,payload:CreateWorkingVersionIn,request:Request,
    db:Session=Depends(get_db),current_user:User=Depends(require_roles('admin','manager'))):
    try:
        _mutation_origin(request,'working_version')
        audit=_WorkingAuditFinalizer(db,current_user,request,'preparation.working_version.created')
        result=working.create(db,parent_id,current_user,request,payload,audit=audit)
        response=WorkingJSONResponse(jsonable_encoder(result))
        audit.finish();return response
    except (ResourceOwnershipError,WorkingVersionConflict) as error:
        db.rollback();raise _error(error) from error
    except BaseException:
        db.rollback();raise


class RefreshWorkingTextIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    document_id:StrictInt=Field(gt=0)
    document_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    record_id:StrictInt=Field(gt=0)
    expected_dataset_id:StrictInt=Field(gt=0)
    expected_dataset_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_working_data_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_target_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_source_fingerprint:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_text_revision:StrictInt=Field(ge=0)
    expected_registry_revision:StrictInt=Field(ge=0)
    expected_goods_revision:StrictInt=Field(ge=0)
    expected_shipment_revision:StrictInt=Field(ge=0)
    profile_id:str=Field(min_length=1,max_length=100)
    reviewed_refresh:StrictBool

class ReviewWorkingTextIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    target_request_id:UUID
    result_receipt_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_text_revision:StrictInt=Field(ge=0)
    expected_working_data_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    expected_target_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    reviewed_source:StrictBool
    accept:StrictBool
    reason:str=Field(min_length=3,max_length=1000)

def _text_finalize(db,actor,request,event_type,call):
    # Serialize/validate the response BEFORE the existing protected audit commit.
    audit=_WorkingAuditFinalizer(db,actor,request,event_type)
    result=call(audit)
    response=WorkingJSONResponse(jsonable_encoder(result))
    audit.finish()
    return result,response

@router.get('/{working_id}/working_text')
def inspect_working_text(working_id:int,record_id:int=Query(gt=0),db:Session=Depends(get_db),
    current_user:User=Depends(require_roles('admin','manager'))):
    from app.domain.drafts import working_text_actions as actions
    try:return actions.inspect(db,working_id,current_user,record_id)
    except (ResourceOwnershipError,WorkingVersionConflict) as error:raise _error(error) from error
    except SOURCE_ERRORS as error:raise HTTPException(409,'working_text_source_not_current') from error


def _complete_cached_text(db,working_id,actor,request,request_id,cached,cache_sha):
    from app.domain.drafts import working_text_actions as actions
    # A file alone does not prove this result was captured by the request.
    actions.captured(db,working_id,actor,request_id,cached,cache_sha)
    try:
        _,response=_text_finalize(db,actor,request,'preparation.working_text.completed',
            lambda audit:actions.complete(db,working_id,actor,request,request_id,
                cached['reserved_head_sha256'],cached['result'],cached['execution'],audit))
    except WorkingVersionConflict as error:
        # These conflicts occur before the completion audit/commit. Keep the
        # captured evidence, mark a known-closed failed request, never overwrite
        # concurrent review/target edits and never silently rerun the worker.
        source_changed=str(error) in {'working_text_result_source_changed','working_text_result_original_changed'}
        if not source_changed and str(error) not in {'working_text_result_budget','working_text_execution_budget','working_text_terminal_capacity_changed'}:
            raise
        db.rollback()
        _,response=_text_finalize(db,actor,request,'preparation.working_text.failed',
            lambda audit:actions.fail(db,working_id,actor,request,request_id,
                cached['execution'],'working_text_result_source_changed' if source_changed else 'working_text_result_unavailable',audit))
    return response

@router.post('/{working_id}/working_text/refresh')
def refresh_working_text(working_id:int,payload:RefreshWorkingTextIn,request:Request,
    db:Session=Depends(get_db),current_user:User=Depends(require_roles('admin','manager'))):
    from app.domain.drafts import working_text_actions as actions,working_text_cache as cache
    from app.domain.drafts import working_text_profile as profile,working_text_evidence as evidence
    from app.domain.drafts.working_sources import digest
    from app.domain.drafts.text_extract import extract_clean_document
    try:
        _mutation_origin(request,'working_text_refresh')
        reservation,response=_text_finalize(db,current_user,request,'preparation.working_text.started',
            lambda audit:actions.reserve(db,working_id,current_user,request,payload,audit))
        if reservation['replayed']:
            if reservation['status']!='started':return response
            draft,link,client,start,root=actions.cache_context(db,working_id,current_user,payload.request_id)
            saved=cache.read(root)
            if saved is None:
                db.rollback()
                raise HTTPException(409,'working_text_pending_do_not_restart')
            return _complete_cached_text(db,working_id,current_user,request,payload.request_id,*saved)
        execution_input=actions.execution_input(db,working_id,current_user,payload.request_id,
            reservation['expected_reserved_head_sha256'])
        # No DB row locks are held while the bounded, owned OCR child runs.
        db.rollback()
        execution={}
        try:
            result=extract_clean_document(execution_input['data'],execution_input['filename'],
                execution_input['mime'],artifact_directory=execution_input['artifact_directory'],
                ocr_options=profile.options(execution_input['profile']),execution_receipt=execution)
            evidence.validate_result(result,payload.document_sha256)
        except Exception:
            # Unknown child/pipe closure MUST remain pending; never start it twice.
            if execution.get('own_child_closed') is True and execution.get('pipe_cleanup_complete') is True:
                _,response=_text_finalize(db,current_user,request,'preparation.working_text.failed',
                    lambda audit:actions.fail(db,working_id,current_user,request,payload.request_id,
                        execution,'working_text_worker_failed',audit))
                return response
            raise HTTPException(409,'working_text_worker_finish_unknown_do_not_restart') from None
        cached=dict(schema='WORKING_TEXT_RETURNED_RESULT_V1',working_id=working_id,
            request_id=str(payload.request_id),
            reservation_receipt_sha256=reservation['reservation_receipt_sha256'],
            profile_sha256=digest(execution_input['profile']),
            reserved_head_sha256=execution_input['head_sha256'],result=result,execution=execution)
        cache_sha=cache.write(execution_input['artifact_directory'],cached)
        _text_finalize(db,current_user,request,'preparation.working_text.result_captured',
            lambda audit:actions.capture(db,working_id,current_user,request,payload.request_id,
                cached,cache_sha,audit))
        return _complete_cached_text(db,working_id,current_user,request,payload.request_id,cached,cache_sha)
    except (ResourceOwnershipError,WorkingVersionConflict) as error:
        db.rollback();raise _error(error) from error
    except SOURCE_ERRORS as error:
        db.rollback();raise HTTPException(409,'working_text_source_not_current') from error
    except BaseException:
        db.rollback();raise

@router.post('/{working_id}/working_text/review')
def review_working_text(working_id:int,payload:ReviewWorkingTextIn,request:Request,
    db:Session=Depends(get_db),current_user:User=Depends(require_roles('admin','manager'))):
    from app.domain.drafts import working_text_actions as actions
    try:
        _mutation_origin(request,'working_text_review')
        _,response=_text_finalize(db,current_user,request,'preparation.working_text.reviewed',
            lambda audit:actions.decide(db,working_id,current_user,request,payload,audit))
        return response
    except (ResourceOwnershipError,WorkingVersionConflict) as error:
        db.rollback();raise _error(error) from error
    except SOURCE_ERRORS as error:
        db.rollback();raise HTTPException(409,'working_text_source_not_current') from error
    except BaseException:
        db.rollback();raise
