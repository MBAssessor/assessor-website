"""Staff notices at workspace startup; session cookie and same-origin writes."""
from urllib.parse import urlsplit
from fastapi import APIRouter,Depends,Request,Response,HTTPException
from app.core.deps import get_db,require_roles
from app.services import instruction_notices as notices

router=APIRouter(prefix='/instruction-notices',tags=['instruction-notices'])

def origin(request):
    incoming=urlsplit(request.headers.get('origin',''))
    if incoming.scheme not in {'http','https'} or incoming.scheme!=request.url.scheme or incoming.netloc!=request.url.netloc or incoming.path or incoming.query or incoming.fragment:
        raise HTTPException(403,'instruction_notice_same_origin_required')

@router.post('/claim')
def claim(payload:notices.Claim,request:Request,response:Response,db=Depends(get_db),actor=Depends(require_roles('admin','manager'))):
    origin(request);response.headers['Cache-Control']='no-store'
    return notices.claim(db,actor,payload,request)

@router.post('/displayed')
def displayed(payload:notices.Displayed,request:Request,response:Response,db=Depends(get_db),actor=Depends(require_roles('admin','manager'))):
    origin(request);response.headers['Cache-Control']='no-store'
    return notices.displayed(db,actor,payload,request)
