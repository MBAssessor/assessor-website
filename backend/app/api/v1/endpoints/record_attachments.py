from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse
from app.core.config import get_imap_storage_dir
from app.core.deps import get_current_user, get_db
from app.schemas.record_attachment import AttachmentMetadataIn, AttachmentVersionIn
from app.services import record_attachments as service
from app.services.audit import log_event

router = APIRouter(prefix='/record-templates/{record_id}/attachments')


def _audit(db, user, request):
    return lambda event, client_id, meta: log_event(db, event, client_id, user.id, request, meta)


@router.get('')
def listing(record_id: int, include_detached: bool = Query(False), db=Depends(get_db), current_user=Depends(get_current_user)):
    return service.list_attachments(db, current_user, record_id, include_detached=include_detached)


@router.post('', status_code=201)
async def upload(record_id: int, request: Request, file: UploadFile = File(...),
                 document_type_code: str = Form(''), description: str = Form(''),
                 db=Depends(get_db), current_user=Depends(get_current_user)):
    try:
        return await service.upload_attachment(db, current_user, record_id, file, get_imap_storage_dir(),
            document_type_code=document_type_code, description=description, audit=_audit(db, current_user, request))
    finally:
        await file.close()


@router.patch('/{document_id}')
def update(record_id: int, document_id: int, payload: AttachmentMetadataIn, request: Request,
           db=Depends(get_db), current_user=Depends(get_current_user)):
    return service.update_attachment(db, current_user, record_id, document_id,
        **payload.model_dump(), audit=_audit(db, current_user, request))


@router.post('/{document_id}/detach')
def detach(record_id: int, document_id: int, payload: AttachmentVersionIn, request: Request,
           db=Depends(get_db), current_user=Depends(get_current_user)):
    return service.detach_attachment(db, current_user, record_id, document_id,
        version=payload.version, audit=_audit(db, current_user, request))


@router.post('/{document_id}/restore')
def restore(record_id: int, document_id: int, payload: AttachmentVersionIn, request: Request,
            db=Depends(get_db), current_user=Depends(get_current_user)):
    return service.detach_attachment(db, current_user, record_id, document_id,
        version=payload.version, restore=True, audit=_audit(db, current_user, request))


@router.get('/{document_id}/content')
def content(record_id: int, document_id: int, db=Depends(get_db), current_user=Depends(get_current_user)):
    path, item = service.attachment_content(db, current_user, record_id, document_id, get_imap_storage_dir())
    return FileResponse(path, filename=item['filename_original'], media_type=item['mime'],
        headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
                 'Content-Security-Policy': "default-src 'none'; sandbox"})
