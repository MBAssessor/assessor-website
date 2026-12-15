from app.core.client_resource_access import validated_order_document_job
from app.core.client_resource_access import can_access_client
import hashlib
import os
import json
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.core.deps import get_current_user, get_db
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.order_document_coverage import OrderDocumentCoverage
from app.models.order_status_event import OrderStatusEvent
from app.models.role import Role
from app.models.user import User
from app.schemas.order_document import DOC_TYPES, OrderDocumentOut
from app.services.audit import log_event
from app.services.notifications import send_order_email  # EMAIL MVP

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parents[4]  # backend/
STORAGE_ROOT = BASE_DIR / "storage"


def _safe_filename(name: str) -> str:
    name = os.path.basename(name).strip().replace("\x00", "")
    return name or "file"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_doc_type_or_422(doc_type: str) -> None:
    if doc_type not in DOC_TYPES:
        allowed = ", ".join(DOC_TYPES)
        raise HTTPException(status_code=422, detail=f"Invalid doc_type '{doc_type}'. Allowed: {allowed}")


@router.get("/orders/{order_id}/documents", response_model=list[OrderDocumentOut])
def list_order_documents(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[OrderDocumentOut]:
    order = db.execute(
        select(Order).where(Order.id == order_id)
    ).scalar_one_or_none()
    if not order or not can_access_client(current_user, order.client_id, db=db):
        raise HTTPException(status_code=404, detail="Order not found")

    all_owners = list(db.scalars(select(OrderDocument.client_id).where(OrderDocument.order_id == order_id)))
    if any(owner != order.client_id for owner in all_owners):
        raise HTTPException(404, "Document owner mismatch")
    docs = db.execute(
        select(OrderDocument)
        .where(OrderDocument.order_id == order_id, OrderDocument.client_id == order.client_id)
        .order_by(OrderDocument.id.desc())
    ).scalars().all()

    log_event(
        db=db,
        event_type="order_document.list",
        client_id=order.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, "order_id": order_id, "count": len(docs)},
    )

    return [
        OrderDocumentOut(
            id=d.id,
            order_id=d.order_id,
            client_id=d.client_id,
            doc_type=d.doc_type,
            doc_type_code=d.doc_type_code,
            filename_original=d.filename_original,
            mime=d.mime,
            size=d.size,
            sha256=d.sha256,
            uploaded_at=d.uploaded_at,
            uploaded_by=d.uploaded_by_user_id,
        )
        for d in docs
    ]


class DocumentIngestOut(BaseModel):
    ingest_id: int
    scan_status: str
    work_status: str
    filename: str
    error_code: str | None = None
    order_document_id: int | None = None


def ingest_out(job):
    return DocumentIngestOut(ingest_id=job.id, scan_status=job.scan_status, work_status=job.work_status,
                             filename=job.filename, error_code=job.error_code, order_document_id=job.order_document_id)


@router.post("/orders/{order_id}/documents", response_model=DocumentIngestOut, status_code=202)
async def upload_order_document(
    order_id: int, request: Request, response: Response,
    doc_type: str = Form(...), file: UploadFile = File(...),
    covered_doc_types: str = Form("[]"),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    _validate_doc_type_or_422(doc_type)
    try:
        covers = json.loads(covered_doc_types)
        if not isinstance(covers, list) or not all(isinstance(item, str) and item in {"invoice", "packing_list", "cmr"} for item in covers):
            raise ValueError()
        if covers and doc_type != "other":
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="invalid_document_coverages")
    order = db.scalar(select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id))
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    from app.services.document_pipeline import store_upload, enqueue
    try:
        metadata = await store_upload(file, quota_context={'client_id': order.client_id})
    except ValueError as exc:
        raise HTTPException(status_code=413 if str(exc) == "file_size_limit" else 422, detail=str(exc)) from exc
    job = enqueue(db, metadata, source="order_upload", order_id=order.id, client_id=order.client_id,
                  actor_user_id=current_user.id, doc_type=doc_type, upload_options={"covered_doc_types": sorted(set(covers))})
    db.commit()
    log_event(db, event_type="document.scan_queued", client_id=order.client_id, user_id=current_user.id,
              request=request, meta_dict={"ingest_id": job.id, "order_id": order.id})
    return ingest_out(job)


@router.get("/orders/{order_id}/document_ingests", response_model=list[DocumentIngestOut])
def list_document_ingests(order_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from app.models.document_ingest import DocumentIngest
    order = db.scalar(select(Order).where(Order.id == order_id))
    if not order or not can_access_client(current_user, order.client_id, db=db):
        raise HTTPException(status_code=404, detail="Order not found")
    owners = list(db.scalars(select(DocumentIngest.client_id).where(DocumentIngest.order_id == order_id)))
    if any(owner != order.client_id for owner in owners):
        raise HTTPException(404, "Document owner mismatch")
    return [ingest_out(job) for job in db.scalars(select(DocumentIngest).where(
        DocumentIngest.order_id == order_id, DocumentIngest.client_id == order.client_id).order_by(DocumentIngest.id.desc()).limit(100))]


def publish_clean_upload(db, job):
    # Called only by the claimed worker; revalidate ownership and deduplicate under the order lock.
    order = db.scalar(select(Order).where(Order.id == job.order_id, Order.client_id == job.client_id).with_for_update())
    current_user = db.get(User, job.actor_user_id) if job.actor_user_id else None
    if not order or not current_user or job.scan_status != "CLEAN":
        raise ValueError("upload_owner_missing")
    existing = db.scalar(select(OrderDocument).where(OrderDocument.order_id == order.id,
        OrderDocument.client_id == order.client_id, OrderDocument.doc_type == job.doc_type, OrderDocument.sha256 == job.sha256))
    if existing:
        from app.services.document_pipeline import clean_job_for_path
        try:
            clean_job_for_path(db, existing.storage_path, existing.sha256)
        except (ValueError, OSError):
            existing = None  # Preserve an unverified legacy record; publish the new CLEAN copy separately.
        else:
            job.order_document_id = existing.id
            db.flush()
            return existing.id
    request = Request({"type": "http", "headers": [], "client": None, "method": "WORKER", "path": "/"})
    order_id, client_id = order.id, order.client_id
    doc_type, filename, mime = job.doc_type, job.filename, job.mime
    sha, size, stored_path = job.sha256, job.size_bytes, Path(job.storage_path)
    prev_status = order.status

    # 1) create document
    doc = OrderDocument(
        order_id=order_id,
        client_id=client_id,
        doc_type=doc_type,
        filename_original=filename,
        mime=mime,
        size=size,
        sha256=sha,
        storage_path=str(stored_path),
        uploaded_by_user_id=current_user.id,
    )
    db.add(doc)

    # 2) Auto status transition: new/waiting_client -> in_review on any document upload
    did_auto_transition = False
    if prev_status in ("new", "waiting_client"):
        order.status = "in_review"
        did_auto_transition = True

        ev = OrderStatusEvent(
            order_id=order_id,
            client_id=client_id,
            actor_user_id=current_user.id,
            event_type="status_change",
            from_status=prev_status,
            to_status="in_review",
            comment="auto: document uploaded",
        )
        db.add(ev)

    # Persist the outbox link with the imported document before any audit commit.
    db.flush()
    job.order_document_id = doc.id
    for covered_type in (job.upload_options or {}).get("covered_doc_types", []):
        db.add(OrderDocumentCoverage(order_id=order.id, client_id=order.client_id, doc_id=doc.id,
                                    covered_doc_type=covered_type, created_by_user_id=current_user.id))
    db.commit()
    db.refresh(doc)

    log_event(
        db=db,
        event_type="order_document_added",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"order_id": order_id, "doc_id": doc.id, "doc_type": doc_type, "filename": filename, "sha256": sha},
    )

    if did_auto_transition:
        log_event(
            db=db,
            event_type="order.status_change_auto",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"order_id": order_id, "from": prev_status, "to": "in_review", "reason": "document_upload"},
        )

    # EMAIL MVP: EX1 upload trigger -> notify primary client user (fallback: order creator)
    if doc_type == "ex1":
        mail_to = None

        # 1) Prefer active client-role user for this client_id
        client_user = db.execute(
            select(User)
            .join(Role, User.role_id == Role.id)
            .where(
                User.client_id == order.client_id,
                User.is_active.is_(True),
                Role.name == "client",
            )
            .order_by(User.id.asc())
            .limit(1)
        ).scalar_one_or_none()

        if client_user and client_user.email:
            mail_to = client_user.email
        else:
            # 2) Fallback: order creator (same client)
            creator = db.execute(
                select(User).where(
                    User.id == order.created_by_user_id,
                    User.client_id == order.client_id,
                )
            ).scalar_one_or_none()
            if creator and creator.email:
                mail_to = creator.email

        if mail_to:
            res = send_order_email(
                db=db,
                request=request,
                client_id=order.client_id,
                actor_user_id=current_user.id,
                template="ex1_received",
                mail_to=mail_to,
                order_id=order.id,
                order_no=order.order_no,
            )

            if res.get("ok"):
                db.add(
                    OrderStatusEvent(
                        order_id=order.id,
                        client_id=order.client_id,
                        actor_user_id=current_user.id,
                        event_type="comment",
                        from_status=None,
                        to_status=None,
                        comment=f"email: ex1_received -> {mail_to}",
                    )
                )
            else:
                err_txt = res.get("error") or "unknown_error"
                db.add(
                    OrderStatusEvent(
                        order_id=order.id,
                        client_id=order.client_id,
                        actor_user_id=current_user.id,
                        event_type="comment",
                        from_status=None,
                        to_status=None,
                        comment=f"email FAILED: ex1_received -> {mail_to} ({err_txt})",
                    )
                )
            db.commit()
        else:
            # No recipient found — do not fail upload, just note it.
            db.add(
                OrderStatusEvent(
                    order_id=order.id,
                    client_id=order.client_id,
                    actor_user_id=current_user.id,
                    event_type="comment",
                    from_status=None,
                    to_status=None,
                    comment="email skipped: ex1_received (no recipient)",
                )
            )
            db.commit()

    return int(doc.id)


@router.get("/documents/{doc_id}/download")
def download_document(
    doc_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = db.execute(
        select(OrderDocument).where(OrderDocument.id == doc_id)
    ).scalar_one_or_none()
    if not doc or not can_access_client(current_user, doc.client_id, db=db):
        raise HTTPException(status_code=404, detail="Document not found")

    order = db.get(Order, doc.order_id)
    if order is None or order.client_id != doc.client_id:
        raise HTTPException(404, "Document not found")
    if not isinstance(doc.storage_path, str) or not doc.storage_path:
        raise HTTPException(status_code=423, detail="document_scan_required")
    path = Path(doc.storage_path)
    from app.services.document_pipeline import verified_bytes
    try:
        job = validated_order_document_job(db, doc, order, path)
        verified_bytes(job)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=423, detail="document_scan_required") from exc
    if not path.exists():
        raise HTTPException(status_code=404, detail="File missing on disk")

    log_event(
        db=db,
        event_type="order_document.download",
        client_id=doc.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, "doc_id": doc_id, "order_id": doc.order_id, "sha256": doc.sha256},
    )

    return FileResponse(
        path=str(path),
        media_type=doc.mime,
        filename=doc.filename_original,
    )


@router.delete("/orders/{order_id}/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_order_document(
    order_id: int,
    doc_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    order = db.execute(
        select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    doc = db.execute(
        select(OrderDocument).where(
            OrderDocument.id == doc_id,
            OrderDocument.order_id == order_id,
            OrderDocument.client_id == current_user.client_id,
        )
    ).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    path = Path(doc.storage_path)
    if path.exists():
        path.unlink(missing_ok=True)

    db.query(OrderDocumentCoverage).filter(
        OrderDocumentCoverage.order_id == order_id,
        OrderDocumentCoverage.doc_id == doc_id,
        OrderDocumentCoverage.client_id == current_user.client_id,
    ).delete(synchronize_session=False)
    db.delete(doc)
    db.commit()

    log_event(
        db=db,
        event_type="order_document_removed",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "order_id": order_id,
            "doc_id": doc_id,
            "doc_type": doc.doc_type,
            "filename": doc.filename_original,
        },
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
