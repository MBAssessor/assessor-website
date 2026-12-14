"""Session-only, audited JSON delivery of verified same-record originals."""
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.services.audit import log_event
from app.services.em_message_originals import read_original, read_pdf_page

router = APIRouter(prefix="/v1/admin/em_journal")


def staff(user=Depends(get_current_user)):
    if not user.is_active or not user.client_id or getattr(user.role, "name", None) not in {"admin", "manager"}:
        raise HTTPException(403, "staff_session_required")
    return user


@router.get("/{record_id}/archive_messages/{message_id}/original")
def original(request: Request, response: Response, record_id: int = Path(ge=1), message_id: int = Path(ge=1),
             user=Depends(staff), db: Session = Depends(get_db)):
    result = read_original(db, user.client_id, user.id, record_id, message_id)
    try:
        log_event(db, "em_journal.archive_message.original.viewed", user.client_id, user.id, request,
                  {key: result[key] for key in ("record_id", "message_id", "sha256", "media_type")})
    except Exception:
        db.rollback()
        raise HTTPException(503, "message_original_audit_unavailable") from None
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return result


@router.get("/{record_id}/archive_messages/{message_id}/original/pages/{page_number}")
def page_original(request: Request, response: Response, record_id: int = Path(ge=1), message_id: int = Path(ge=1),
                  page_number: int = Path(ge=1, le=200), user=Depends(staff), db: Session = Depends(get_db)):
    result = read_pdf_page(db, user.client_id, user.id, record_id, message_id, page_number)
    try:
        log_event(db, "em_journal.archive_message.original.page.viewed", user.client_id, user.id, request,
                  {key: result[key] for key in ("record_id", "message_id", "sha256", "page_number", "image_sha256")})
    except Exception:
        db.rollback()
        raise HTTPException(503, "message_original_audit_unavailable") from None
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return result


# Registration is a separate, explicitly enabled staff action. It does not
# discover messages, infer provenance from LRN, or initiate customs transport.
import base64
import os
from pydantic import BaseModel, ConfigDict, Field


class ArchiveOriginalRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    direction: str = Field(pattern=r"^(incoming|outgoing)$")
    message_type: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")
    source_identity: str = Field(min_length=3, max_length=500)
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=4, max_length=11184812)


@router.post("/{record_id}/archive_messages/originals")
def register_original(payload: ArchiveOriginalRegistration, request: Request, response: Response,
                      record_id: int = Path(ge=1), user=Depends(staff), db: Session = Depends(get_db)):
    if os.getenv("EM_ARCHIVE_REGISTRATION_ENABLED", "").lower() != "true":
        raise HTTPException(503, "archive_registration_disabled")
    try:
        data = base64.b64decode(payload.content_base64, validate=True)
    except (ValueError, UnicodeError):
        raise HTTPException(422, "archive_original_encoding_invalid") from None
    if base64.b64encode(data).decode("ascii") != payload.content_base64:
        raise HTTPException(422, "archive_original_encoding_invalid")
    from app.services.em_archive_ingest import register_archive_original
    from app.services.em_archive_scanner import configured_scanner
    from app.services.em_message_originals import _registered_root
    # Authentication's request Session may contain reads. The audited writer
    # requires its own transaction and rechecks current actor/tenant in DB.
    actor_id, bind = user.id, db.get_bind()
    if db.new or db.dirty or db.deleted:
        raise HTTPException(409, "archive_clean_session_required")
    db.rollback()  # Release authentication read connection before antivirus I/O.
    with Session(bind=bind) as writer:
        result = register_archive_original(writer, actor_id=actor_id, record_id=record_id,
                    direction=payload.direction, message_type=payload.message_type,
                    source_identity=payload.source_identity, filename=payload.filename,
                    data=data, root=_registered_root(), request=request, scanner=configured_scanner())
    response.status_code = 200 if result["replayed"] else 201
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return result


@router.get("/{record_id}/submissions/{submission_id}/messages/{source_message_id}/archive_original")
def transport_archive_lookup(request: Request, response: Response, record_id: int = Path(ge=1),
                             submission_id: int = Path(ge=1), source_message_id: int = Path(ge=1),
                             user=Depends(staff), db: Session = Depends(get_db)):
    from app.services.em_archive_transport_original import lookup_transport_original
    actor_id, bind = user.id, db.get_bind()
    if db.new or db.dirty or db.deleted:
        raise HTTPException(409, "archive_clean_session_required")
    db.rollback()
    with Session(bind=bind) as lookup:
        result = lookup_transport_original(lookup, actor_id=actor_id, record_id=record_id,
                     submission_id=submission_id, source_message_id=source_message_id)
    if result is None:
        raise HTTPException(404, "archive_transport_copy_not_registered")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return result


@router.post("/{record_id}/submissions/{submission_id}/messages/{source_message_id}/archive_original")
def transport_archive_register(request: Request, response: Response, record_id: int = Path(ge=1),
                               submission_id: int = Path(ge=1), source_message_id: int = Path(ge=1),
                               user=Depends(staff), db: Session = Depends(get_db)):
    if os.getenv("EM_ARCHIVE_REGISTRATION_ENABLED", "").lower() != "true":
        raise HTTPException(503, "archive_registration_disabled")
    from app.services.em_archive_transport_original import archive_transport_original
    from app.services.em_archive_scanner import configured_scanner
    from app.services.em_message_originals import _registered_root
    actor_id, bind = user.id, db.get_bind()
    if db.new or db.dirty or db.deleted:
        raise HTTPException(409, "archive_clean_session_required")
    db.rollback()
    with Session(bind=bind) as writer:
        result = archive_transport_original(writer, actor_id=actor_id, record_id=record_id,
                      submission_id=submission_id, source_message_id=source_message_id,
                      root=_registered_root(), request=request, scanner=configured_scanner())
    response.status_code = 200 if result["replayed"] else 201
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return result
