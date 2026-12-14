"""Read-only defaults; the existing form save remains the only writer."""
from fastapi import APIRouter, Depends, Response, HTTPException, Request
from typing import Literal
from urllib.parse import urlsplit
from app.core.deps import get_db
from app.domain.preparation import form_operator_profiles as profiles
from app.core.deps import require_roles
from app.domain.preparation.operator_context import inspect_operator
from app.domain.declarations.attachment_packager import DeclarationAttachmentAccessError

router = APIRouter()


@router.get('/forms/operator_context')
def operator_context(response: Response, current_user=Depends(require_roles('admin', 'manager'))):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    try:
        return inspect_operator(current_user.id)
    except DeclarationAttachmentAccessError as exc:
        raise HTTPException(403, detail='operator_context_access_denied') from exc


def _origin(request):
    origin=urlsplit(request.headers.get('origin',''));target=urlsplit(str(request.base_url))
    if (request.headers.get('x-form-operator-action')!='save' or origin.scheme not in {'http','https'}
        or origin.scheme!=target.scheme or origin.netloc!=target.netloc or origin.path or origin.query or origin.fragment):
        raise HTTPException(403,'form_operator_origin_required')


@router.get('/forms/operator-profiles')
def operator_profiles(environment:Literal['test','prod'],response:Response,db=Depends(get_db),current_user=Depends(require_roles('admin','manager'))):
    response.headers['Cache-Control']='no-store'
    return profiles.list_profiles(db,current_user,environment)


@router.post('/forms/operator-profiles')
def create_operator_profile(payload:profiles.SaveProfile,request:Request,response:Response,db=Depends(get_db),current_user=Depends(require_roles('admin','manager'))):
    _origin(request);response.headers['Cache-Control']='no-store'
    return profiles.save_profile(db,current_user,payload,request)


@router.put('/forms/operator-profiles/{profile_id}')
def update_operator_profile(profile_id:str,payload:profiles.SaveProfile,request:Request,response:Response,db=Depends(get_db),current_user=Depends(require_roles('admin','manager'))):
    _origin(request);response.headers['Cache-Control']='no-store'
    return profiles.save_profile(db,current_user,payload,request,profile_id)
