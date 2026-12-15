from app.core.global_mb_policy import is_designated_global_mb_admin
from app.core.client_resource_access import (
    ResourceOwnershipError,
    can_access_client,
    require_draft_resource,
    require_inbound_resource,
    validated_draft_document_job,
)
from app.domain.preparation.contracts import GoodsProjectionIn, GoodsProjectionRefreshIn, DraftReviewIn, Ie515PreviewIn, ReferenceProposalIn, ReferenceApplyIn, BusinessAssessmentIn, FormReviewCompletionIn
from app.domain.preparation.contracts import ManualClarificationAnswerIn
from app.domain.preparation.final_authority import AuthorityChangeIn, FinalApprovalRequestIn
from app.domain.preparation.line_choices import LineChoicesIn
from app.domain.preparation.mass_proposal import MassProposalIn
from app.domain.preparation.mass_apply import MassApplyIn
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_imap_storage_dir
from app.core.deps import get_db, require_roles
from app.domain.declarations.attachment_packager import (
    DeclarationAttachmentConflictError,
    DeclarationAttachmentAccessError,
    DeclarationAttachmentNotFoundError,
    DeclarationAttachmentValidationError,
    build_declaration_attachment_package,
    get_declaration_attachment_package_path,
    save_attachment_plan,
    get_attachment_plan,
    approve_attachment_package,
)
from app.domain.declarations.attachment_schemas import AttachmentPlanSaveIn, AttachmentFingerprintIn
from app.domain.preparation.contracts import (ReviewArtifactIn, ClarificationIn, ClarificationAnswerIn,
                                            ClarificationReviewIn, SourceChoicesIn, DeclarationProposalIn)
from app.domain.declarations.builder import build_declaration_dataset
from app.domain.declarations.validator import validate_declaration_dataset
from app.domain.declarations.xml_generator import generate_declaration_xml
from app.domain.documents.doc_codes import DocCode
from app.domain.drafts.checklist import compute_checklist, parse_scenario
from app.domain.drafts.service import (
    DraftAlreadyExistsError,
    DraftConflictError,
    DraftPreconditionError,
    DraftUploadError,
    DraftValidationError,
    add_uploaded_document,
    build_draft_summary,
    confirm_draft,
    create_empty_draft,
    create_draft_from_inbound,
    reprocess_draft,
    reprocess_draft_document,
)
from app.domain.drafts.storage import (
    DraftStoragePathError,
    DraftUnsupportedFileType,
    DraftUploadTooLarge,
)
from app.models.client import Client
from app.models.draft_document import DraftDocument
from app.models.inbound_message import InboundMessage
from app.models.order_draft import OrderDraft
from app.models.user import User
from app.services.audit import log_event

router = APIRouter(prefix="/admin/order_drafts")
draft_documents_router = APIRouter(prefix="/admin/draft_documents")

from app.api.v1.endpoints.preparation_descriptions import router as preparation_descriptions_router
router.include_router(preparation_descriptions_router)

from app.api.v1.endpoints.document_register import router as document_register_router, original_router as document_register_original_router
router.include_router(document_register_router)
from app.api.v1.endpoints.preparation_working_versions import router as working_versions_router
router.include_router(working_versions_router)
draft_documents_router.include_router(document_register_original_router)


class DraftFromInboundIn(BaseModel):
    force_recreate: bool = False


class CreateDraftIn(BaseModel):
    client_id: int = Field(gt=0)


class CreateDraftOut(BaseModel):
    draft_id: int


class DraftRejectIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class ConfirmDraftIn(BaseModel):
    overrides: dict[str, Any] | None = None


class ConfirmDraftOut(BaseModel):
    order_id: int
    summary_warnings: list[str] = []


class DraftDocumentOut(BaseModel):
    id: int
    draft_id: int
    inbound_message_attachment_id: int | None
    order_document_id: int | None
    doc_code: str
    filename: str | None
    mime_type: str | None
    size_bytes: int | None
    sha256: str | None
    storage_key: str | None
    extracted_fields: dict
    status: str
    created_at: datetime
    updated_at: datetime


class OrderDraftOut(BaseModel):
    id: int
    order_id: int | None
    inbound_message_id: int | None
    status: str
    extracted_data: dict
    saved_document_register: dict | None = None
    working_version: dict | None = None
    reviewer_notes: str | None
    created_at: datetime
    updated_at: datetime
    documents: list[DraftDocumentOut] = []
    checklist: dict


class OrderDraftListOut(BaseModel):
    items: list[OrderDraftOut]
    total: int


class DraftUploadItemOut(BaseModel):
    draft_document_id: int
    filename: str | None
    doc_code: str
    status: str


class DraftUploadOut(BaseModel):
    uploaded: list[DraftUploadItemOut]


class DraftReprocessOut(BaseModel):
    draft_id: int
    reprocessed: int


class DraftDocumentReprocessOut(BaseModel):
    draft_document_id: int
    doc_code: str
    status: str


class DraftSummaryOut(BaseModel):
    summary: dict


class DraftDeclarationDatasetBuildOut(BaseModel):
    dataset: dict
    validation: dict


class DraftDeclarationAttachmentsBuildOut(BaseModel):
    ok: bool
    package_ready: bool
    package_filename: str | None
    accepted_count: int
    rejected_count: int
    errors: list[str]
    fingerprint: str
    state: str


def _require_owned_draft(
    db: Session,
    draft_id: int,
    current_user: User,
    *,
    not_found_detail: str,
    lock: bool = False,
) -> tuple[OrderDraft, int]:
    query = select(OrderDraft).where(OrderDraft.id == draft_id)
    if lock:
        query = query.with_for_update()
    draft = db.scalar(query)
    if draft is None:
        raise HTTPException(status_code=404, detail=not_found_detail)
    try:
        client_id = require_draft_resource(db, draft, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=404, detail=not_found_detail) from exc
    return draft, client_id


def _to_document_out(row: DraftDocument) -> DraftDocumentOut:
    return DraftDocumentOut(
        id=row.id,
        draft_id=row.draft_id,
        inbound_message_attachment_id=row.inbound_message_attachment_id,
        order_document_id=row.order_document_id,
        doc_code=row.doc_code,
        filename=row.filename,
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        storage_key=row.storage_key,
        extracted_fields=row.extracted_fields or {},
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_draft_out(db: Session, row: OrderDraft, *, include_documents: bool) -> OrderDraftOut:
    docs: list[DraftDocumentOut] = []
    if include_documents:
        documents = (
            db.query(DraftDocument)
            .filter(DraftDocument.draft_id == row.id)
            .order_by(DraftDocument.id.asc())
            .all()
        )
        docs = [_to_document_out(d) for d in documents]

    present_doc_codes: set[DocCode] = set()
    for d in docs:
        try:
            present_doc_codes.add(DocCode((d.doc_code or "").strip().upper()))
        except ValueError:
            continue

    scenario_value = None
    if isinstance(row.extracted_data, dict):
        scenario_value = row.extracted_data.get("scenario")
    checklist = compute_checklist(present_doc_codes, parse_scenario(scenario_value))

    return OrderDraftOut(
        id=row.id,
        order_id=row.order_id,
        inbound_message_id=row.inbound_message_id,
        status=row.status,
        extracted_data=row.extracted_data or {},
        reviewer_notes=row.reviewer_notes,
        created_at=row.created_at,
        updated_at=row.updated_at,
        documents=docs,
        checklist=checklist,
    )


@router.get("", response_model=OrderDraftListOut)
def admin_list_order_drafts(
    request: Request,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderDraftListOut:
    stmt = select(OrderDraft).order_by(OrderDraft.id.desc()).limit(limit).offset(offset)
    total_stmt = select(OrderDraft.id)
    if not can_access_client(current_user, current_user.client_id, staff_only=True, db=db):
        raise HTTPException(403, "Forbidden")
    if not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(OrderDraft.extracted_data["client_id"].as_integer() == current_user.client_id)
        total_stmt = total_stmt.where(OrderDraft.extracted_data["client_id"].as_integer() == current_user.client_id)
    if status_filter:
        stmt = stmt.where(OrderDraft.status == status_filter.strip())
        total_stmt = total_stmt.where(OrderDraft.status == status_filter.strip())

    rows = db.execute(stmt).scalars().all()
    total = len(db.execute(total_stmt).scalars().all())
    try:
        for row in rows:
            require_draft_resource(db, row, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(404, "Draft owner mismatch") from exc
    result = [_to_draft_out(db, row, include_documents=False) for row in rows]

    log_event(
        db=db,
        event_type="admin.order_draft.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, "target_client_ids": sorted({row.extracted_data["client_id"] for row in rows}), "count": len(result), "status": status_filter, "limit": limit, "offset": offset},
    )
    return OrderDraftListOut(items=result, total=total)


@router.post("", response_model=CreateDraftOut, status_code=status.HTTP_201_CREATED)
def admin_create_empty_order_draft(
    payload: CreateDraftIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> CreateDraftOut:
    if db.get(Client, payload.client_id) is None:
        raise HTTPException(status_code=422, detail=f"client_not_found:{payload.client_id}")
    if not can_access_client(current_user, payload.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail=f"client_not_found:{payload.client_id}")
    try:
        draft_id = create_empty_draft(client_id=payload.client_id, actor_user_id=current_user.id)
    except DraftPreconditionError as exc:
        detail = str(exc)
        if detail == "client_resource_access_denied":
            raise HTTPException(status_code=404, detail=f"client_not_found:{payload.client_id}") from exc
        if detail.startswith("client_not_found:"):
            raise HTTPException(status_code=422, detail=detail) from exc
        raise HTTPException(status_code=422, detail=detail) from exc
    log_event(
        db=db,
        event_type="admin.order_draft.create",
        client_id=payload.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"draft_id": draft_id, "client_id": payload.client_id, "source": "upload"},
    )
    return CreateDraftOut(draft_id=draft_id)


@router.post("/from_inbound/{inbound_message_id}", response_model=OrderDraftOut, status_code=status.HTTP_201_CREATED)
def admin_create_order_draft_from_inbound(
    inbound_message_id: int,
    payload: DraftFromInboundIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderDraftOut:
    inbound = db.get(InboundMessage, inbound_message_id)
    try:
        authorized_client_id = require_inbound_resource(db, inbound, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"inbound_message_not_found:{inbound_message_id}",
        ) from exc
    try:
        created = create_draft_from_inbound(
            inbound_message_id,
            force_recreate=payload.force_recreate,
            actor_user_id=current_user.id,
            authorized_client_id=authorized_client_id,
        )
    except DraftAlreadyExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DraftPreconditionError as exc:
        detail = str(exc)
        if detail.startswith("inbound_message_not_found:") or detail in {
            "client_resource_access_denied",
            "inbound_resource_access_denied",
            "inbound_draft_owner_mismatch",
        }:
            raise HTTPException(status_code=404, detail=detail) from exc
        raise HTTPException(status_code=422, detail=detail) from exc

    # read from current request session
    draft = db.query(OrderDraft).filter(OrderDraft.id == created.id).first()
    if draft is None:
        raise HTTPException(status_code=500, detail="Draft created but not found")

    out = _to_draft_out(db, draft, include_documents=True)
    log_event(
        db=db,
        event_type="admin.order_draft.create_from_inbound",
        client_id=authorized_client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"draft_id": out.id, "inbound_message_id": inbound_message_id, "force_recreate": payload.force_recreate},
    )
    return out


@router.post("/{draft_id}/upload", response_model=DraftUploadOut)
async def admin_upload_order_draft_files(
    draft_id: int,
    request: Request,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DraftUploadOut:
    if not files:
        raise HTTPException(status_code=422, detail="files_required")

    _, authorized_client_id = _require_owned_draft(
        db,
        draft_id,
        current_user,
        not_found_detail=f"draft_not_found:{draft_id}",
    )

    uploaded: list[DraftUploadItemOut] = []
    for file in files:
        try:
            doc = await add_uploaded_document(
                draft_id=draft_id,
                upload_file=file,
                actor_user_id=current_user.id,
                authorized_client_id=authorized_client_id,
            )
        except DraftUploadTooLarge as exc:
            raise HTTPException(status_code=413, detail="file_too_large") from exc
        except DraftUnsupportedFileType as exc:
            raise HTTPException(status_code=422, detail="unsupported_file_type") from exc
        except DraftStoragePathError as exc:
            raise HTTPException(status_code=422, detail="invalid_storage_path") from exc
        except DraftUploadError as exc:
            if str(exc) == "file_too_large":
                raise HTTPException(status_code=413, detail="file_too_large") from exc
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except DraftConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except DraftPreconditionError as exc:
            detail = str(exc)
            if detail.startswith("draft_not_found:") or detail == "draft_resource_access_denied":
                raise HTTPException(status_code=404, detail=detail) from exc
            raise HTTPException(status_code=422, detail=detail) from exc

        uploaded.append(
            DraftUploadItemOut(
                draft_document_id=doc["draft_document_id"],
                filename=doc["filename"],
                doc_code=doc["doc_code"],
                status=doc["status"],
            )
        )

    log_event(
        db=db,
        event_type="admin.order_draft.upload",
        client_id=authorized_client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"draft_id": draft_id, "count": len(uploaded)},
    )
    return DraftUploadOut(uploaded=uploaded)


@router.post("/{draft_id}/reprocess", response_model=DraftReprocessOut)
def admin_reprocess_order_draft(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DraftReprocessOut:
    _, authorized_client_id = _require_owned_draft(
        db,
        draft_id,
        current_user,
        not_found_detail=f"draft_not_found:{draft_id}",
    )
    try:
        result = reprocess_draft(
            draft_id=draft_id,
            actor_user_id=current_user.id,
            authorized_client_id=authorized_client_id,
        )
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DraftPreconditionError as exc:
        detail = str(exc)
        if detail.startswith("draft_not_found:") or detail == "draft_resource_access_denied":
            raise HTTPException(status_code=404, detail=detail) from exc
        raise HTTPException(status_code=422, detail=detail) from exc

    log_event(
        db=db,
        event_type="admin.order_draft.reprocess",
        client_id=authorized_client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"draft_id": result.get("draft_id"), "reprocessed": result.get("reprocessed")},
    )
    return DraftReprocessOut(
        draft_id=int(result["draft_id"]),
        reprocessed=int(result["reprocessed"]),
    )


@router.post("/{draft_id}/build_summary", response_model=DraftSummaryOut)
def admin_build_order_draft_summary(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DraftSummaryOut:
    _, authorized_client_id = _require_owned_draft(
        db,
        draft_id,
        current_user,
        not_found_detail=f"draft_not_found:{draft_id}",
    )
    try:
        summary = build_draft_summary(
            draft_id=draft_id,
            actor_user_id=current_user.id,
            authorized_client_id=authorized_client_id,
        )
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DraftPreconditionError as exc:
        detail = str(exc)
        if detail.startswith("draft_not_found:") or detail == "draft_resource_access_denied":
            raise HTTPException(status_code=404, detail=detail) from exc
        raise HTTPException(status_code=422, detail=detail) from exc

    log_event(
        db=db,
        event_type="admin.order_draft.build_summary",
        client_id=authorized_client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"draft_id": draft_id},
    )
    return DraftSummaryOut(summary=summary)


@router.post("/{draft_id}/build_declaration_dataset", response_model=DraftDeclarationDatasetBuildOut)
def admin_build_order_draft_declaration_dataset(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DraftDeclarationDatasetBuildOut:
    try:
        dataset = build_declaration_dataset(
            draft_id=draft_id,
            actor_user_id=current_user.id,
        )
    except ValueError as exc:
        if str(exc) == "draft_not_found":
            raise HTTPException(status_code=404, detail="draft_not_found") from exc
        raise

    validation = validate_declaration_dataset(dataset)

    log_event(
        db=db,
        event_type="declaration_dataset_build_requested",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "draft_id": draft_id,
            "actor_user_id": current_user.id,
            "validation_ok": bool(validation.get("ok")),
        },
    )
    return DraftDeclarationDatasetBuildOut(dataset=dataset, validation=validation)


@router.get("/{draft_id}/declaration_xml")
def admin_get_order_draft_declaration_xml(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> Response:
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()
    try:
        dataset = build_declaration_dataset(
            draft_id=draft_id,
            actor_user_id=current_user.id,
        )
    except ValueError as exc:
        if str(exc) == "draft_not_found":
            raise HTTPException(status_code=404, detail="draft_not_found") from exc
        raise

    validation = validate_declaration_dataset(dataset)
    xml = generate_declaration_xml(dataset)

    log_event(
        db=db,
        event_type="declaration_xml_generated",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "draft_id": draft_id,
            "actor_user_id": current_user.id,
            "validation_ok": bool(validation.get("ok")),
        },
    )

    response = Response(content=xml, media_type="application/xml")
    response.headers["X-Validation-Ok"] = "true" if validation.get("ok") else "false"
    return response


def _attachment_operation(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except DeclarationAttachmentAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except DeclarationAttachmentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="draft_not_found") from exc
    except DeclarationAttachmentConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DeclarationAttachmentValidationError as exc:
        code = 423 if any("scan" in e or "digest" in e for e in exc.errors) else 422
        raise HTTPException(status_code=code, detail={"errors": exc.errors, "rejected": exc.rejected,
                                                   "package_filename": exc.package_filename}) from exc


@router.put("/{draft_id}/attachment_plan")
def admin_save_attachment_plan(draft_id: int, payload: AttachmentPlanSaveIn,
                               current_user: User = Depends(require_roles("admin", "manager"))):
    return _attachment_operation(save_attachment_plan, draft_id, current_user.id,
        payload.selection.model_dump(mode="json"), payload.expected_fingerprint)


@router.get("/{draft_id}/attachment_plan")
def admin_get_attachment_plan(draft_id: int,
                              current_user: User = Depends(require_roles("admin", "manager"))):
    return _attachment_operation(get_attachment_plan, draft_id, current_user.id)


@router.get("/{draft_id}/preparation")
def admin_inspect_preparation(draft_id: int,
                             current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.service import inspect_preparation
    return _attachment_operation(inspect_preparation, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/sources")
def admin_preparation_sources(draft_id: int, current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.evidence import inspect_sources
    return _attachment_operation(inspect_sources, draft_id, current_user.id)


@router.post("/{draft_id}/preparation/source_choices")
def admin_apply_preparation_sources(draft_id: int, payload: SourceChoicesIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.source_choices import apply_source_choices
    return _attachment_operation(apply_source_choices, draft_id, current_user.id, **payload.model_dump())


@router.get("/{draft_id}/preparation/source_choices")
def admin_inspect_preparation_source_choices(draft_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.source_choices import inspect_source_choices
    return _attachment_operation(inspect_source_choices, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/grouping_proposal")
def admin_inspect_preparation_grouping(draft_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.grouping_proposal import inspect_grouping_proposal
    return _attachment_operation(inspect_grouping_proposal, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/saved_forms")
def admin_inspect_saved_preparation_forms(draft_id: int,
    current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.saved_forms import inspect_saved_forms
    return _attachment_operation(inspect_saved_forms, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/invoice_lines")
def admin_inspect_preparation_invoice_lines(draft_id: int,
    current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.invoice_lines import inspect_invoice_lines
    return _attachment_operation(inspect_invoice_lines, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/line_choices")
def admin_inspect_preparation_line_choices(draft_id: int,
    current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.line_choices import inspect_line_choices
    return _attachment_operation(inspect_line_choices, draft_id, current_user.id)


@router.post("/{draft_id}/preparation/line_choices")
def admin_record_preparation_line_choices(draft_id: int, payload: LineChoicesIn,
    current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.line_choices import record_line_choices
    return _attachment_operation(record_line_choices, draft_id, current_user.id, **payload.model_dump(mode="json"))


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/goods_projection/refresh")
def admin_refresh_preparation_goods(draft_id: int, record_id: int, payload: GoodsProjectionRefreshIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.goods_projection import refresh_goods_projection
    return _attachment_operation(refresh_goods_projection, draft_id, current_user.id, record_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/goods_projection")
def admin_synchronize_preparation_goods(draft_id: int, record_id: int, payload: GoodsProjectionIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.goods_projection import synchronize_initial_goods
    return _attachment_operation(synchronize_initial_goods, draft_id, current_user.id, record_id, **payload.model_dump())


@router.get("/{draft_id}/preparation/saved_forms/{record_id}/preflight")
def admin_inspect_saved_preparation_form_preflight(draft_id: int, record_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.form_preflight import inspect_saved_form_preflight
    return _attachment_operation(inspect_saved_form_preflight, draft_id, current_user.id, record_id)


@router.get("/{draft_id}/preparation/saved_forms/{record_id}/form_review_completion")
def admin_inspect_form_review_completion(draft_id: int, record_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.form_review_completion import inspect_completion
    return _attachment_operation(inspect_completion, draft_id, current_user.id, record_id)


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/form_review_completion")
def admin_complete_form_review(draft_id: int, record_id: int, payload: FormReviewCompletionIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.form_review_completion import complete_form_review
    return _attachment_operation(complete_form_review, draft_id, current_user.id, record_id, **payload.model_dump(mode="json"))


@router.get("/{draft_id}/preparation/saved_forms/{record_id}/draft_reviews")
def admin_inspect_preparation_draft_reviews(draft_id: int, record_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.draft_reviews import inspect_draft_reviews
    return _attachment_operation(inspect_draft_reviews, draft_id, current_user.id, record_id)


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/ie515_preview")
def admin_preview_preparation_ie515(draft_id: int, record_id: int, payload: Ie515PreviewIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.ie515_preview import preview_ie515
    return _attachment_operation(preview_ie515, draft_id, current_user.id, record_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/reference_proposal")
def admin_preview_preparation_reference_proposal(draft_id: int, record_id: int, payload: ReferenceProposalIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.reference_proposal import preview_reference_proposal
    return _attachment_operation(preview_reference_proposal, draft_id, current_user.id, record_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/mass_proposal")
def admin_preview_preparation_mass_proposal(draft_id: int, record_id: int, payload: MassProposalIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.mass_proposal import preview_mass_proposal
    return _attachment_operation(preview_mass_proposal, draft_id, current_user.id, record_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/mass_proposal/apply")
def admin_apply_preparation_mass_proposal(draft_id: int, record_id: int, payload: MassApplyIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.mass_apply import apply_mass_proposal
    return _attachment_operation(apply_mass_proposal, draft_id, current_user.id, record_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/mass_proposal/rebind")
def admin_rebind_preparation_mass_proposal(draft_id: int, record_id: int, payload: MassApplyIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.mass_apply import rebind_mass_proposal
    return _attachment_operation(rebind_mass_proposal, draft_id, current_user.id, record_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/reference_proposal/apply")
def admin_apply_preparation_reference_proposal(draft_id: int, record_id: int, payload: ReferenceApplyIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.reference_apply import apply_reference_proposal
    return _attachment_operation(apply_reference_proposal, draft_id, current_user.id, record_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/saved_forms/{record_id}/draft_reviews")
def admin_record_preparation_draft_review(draft_id: int, record_id: int, payload: DraftReviewIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.draft_reviews import record_draft_review
    return _attachment_operation(record_draft_review, draft_id, current_user.id, record_id, **payload.model_dump())


@router.get("/{draft_id}/preparation/saved_forms/{record_id}")
def admin_load_saved_preparation_form(draft_id: int, record_id: int, db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.saved_forms import inspect_saved_forms
    from app.api.v1.endpoints.record_templates import get_template_draft
    linked = _attachment_operation(inspect_saved_forms, draft_id, current_user.id)
    if not any(item["record_id"] == record_id and item["available"] for item in linked["items"]):
        raise HTTPException(404, "saved_preparation_form_unavailable")
    form = get_template_draft(record_id, db, current_user)
    if form["client_id"] != current_user.client_id or form["customs_form_id"] != "ex-ie515-3.10":
        raise HTTPException(404, "saved_preparation_form_unavailable")
    return form


@router.post("/{draft_id}/preparation/declaration_proposal")
def admin_prepare_declaration_proposal(draft_id: int, payload: DeclarationProposalIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.declaration_proposal import build_declaration_proposal
    return _attachment_operation(build_declaration_proposal, draft_id, current_user.id, **payload.model_dump())


@router.get("/{draft_id}/preparation/declarations")
def admin_preparation_declarations(draft_id: int, q: str = Query(min_length=2, max_length=64),
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.record_adapter import search_frozen_declarations
    return _attachment_operation(search_frozen_declarations, draft_id, current_user.id, q)


@router.get("/{draft_id}/preparation/replies")
def admin_preparation_reply_candidates(draft_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.evidence import list_reply_candidates
    return _attachment_operation(list_reply_candidates, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/replies/{inbound_message_id}")
def admin_preparation_reply_body(draft_id: int, inbound_message_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.evidence import inspect_reply_body
    return _attachment_operation(inspect_reply_body, draft_id, current_user.id, inbound_message_id)


@router.get("/{draft_id}/preparation/clarifications")
def admin_preparation_clarifications(draft_id: int, current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.clarifications import list_clarifications
    return _attachment_operation(list_clarifications, draft_id, current_user.id)


@router.post("/{draft_id}/preparation/clarifications")
def admin_create_preparation_clarification(draft_id: int, payload: ClarificationIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.clarifications import create_clarification
    return _attachment_operation(create_clarification, draft_id, current_user.id, **payload.model_dump())


@router.post("/{draft_id}/preparation/clarifications/{question_id}/answer")
def admin_record_preparation_answer(draft_id: int, question_id: str, payload: ClarificationAnswerIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.clarifications import record_answer
    return _attachment_operation(record_answer, draft_id, current_user.id, question_id, **payload.model_dump())


@router.post("/{draft_id}/preparation/clarifications/{question_id}/review")
def admin_review_preparation_answer(draft_id: int, question_id: str, payload: ClarificationReviewIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.clarifications import review_answer
    return _attachment_operation(review_answer, draft_id, current_user.id, question_id, **payload.model_dump())


# Explicit operator assertions use a separate contract; never forge an email.
@router.post("/{draft_id}/preparation/clarifications/{question_id}/manual_answer")
def admin_record_manual_preparation_answer(draft_id: int, question_id: str,
        payload: ManualClarificationAnswerIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.manual_clarifications import record_manual_answer
    return _attachment_operation(record_manual_answer, draft_id, current_user.id,
                                 question_id, payload.model_dump(mode="json"))


@router.post("/{draft_id}/preparation/review_artifact")
def admin_prepare_declaration_review(draft_id: int, payload: ReviewArtifactIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.review_artifact import build_review_artifact
    values = payload.model_dump(exclude={"reviewed_binding"})
    return _attachment_operation(build_review_artifact, draft_id, current_user.id, **values)


@router.get("/{draft_id}/preparation/review_artifact")
def admin_read_declaration_review(draft_id: int, current_user: User = Depends(require_roles("admin", "manager")),
        missing_ok: bool = False):
    from app.domain.preparation.review_artifact import get_review_artifact
    return _attachment_operation(get_review_artifact, draft_id, current_user.id, missing_ok=missing_ok)


@router.get("/{draft_id}/preparation/business_review")
def admin_read_preparation_business_review(draft_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.business_review import inspect_business_review
    return _attachment_operation(inspect_business_review, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/business_assessments")
def admin_read_business_assessments(draft_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.business_assessments import inspect_business_assessments
    return _attachment_operation(inspect_business_assessments, draft_id, current_user.id)


@router.get("/{draft_id}/preparation/final_authority")
def admin_read_final_preparation_authority(draft_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.final_authority import inspect_final_authority
    return _attachment_operation(inspect_final_authority, draft_id, current_user.id)


@router.post("/{draft_id}/preparation/final_authority/grant")
def admin_grant_final_preparation_authority(draft_id: int, payload: AuthorityChangeIn,
        current_user: User = Depends(require_roles("admin"))):
    from app.domain.preparation.final_authority import grant_final_authority
    return _attachment_operation(grant_final_authority, draft_id, current_user.id, payload.model_dump())


@router.post("/{draft_id}/preparation/final_authority/revoke")
def admin_revoke_final_preparation_authority(draft_id: int, payload: AuthorityChangeIn,
        current_user: User = Depends(require_roles("admin"))):
    from app.domain.preparation.final_authority import revoke_final_authority
    return _attachment_operation(revoke_final_authority, draft_id, current_user.id, payload.model_dump())


@router.post("/{draft_id}/preparation/final_approval_requests")
def admin_request_final_preparation_approval(draft_id: int, payload: FinalApprovalRequestIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.final_authority import request_final_approval
    return _attachment_operation(request_final_approval, draft_id, current_user.id, payload.model_dump())


@router.post("/{draft_id}/preparation/business_assessments")
def admin_record_business_assessment(draft_id: int, payload: BusinessAssessmentIn,
        current_user: User = Depends(require_roles("admin", "manager"))):
    from app.domain.preparation.business_assessments import record_business_assessment
    return _attachment_operation(record_business_assessment, draft_id, current_user.id,
                                 payload.model_dump(mode="json"))


@router.post("/{draft_id}/attachment_package/approve", response_model=DraftDeclarationAttachmentsBuildOut)
def admin_approve_attachment_package(draft_id: int, payload: AttachmentFingerprintIn,
                                     current_user: User = Depends(require_roles("admin", "manager"))):
    return _attachment_operation(approve_attachment_package, draft_id, current_user.id, payload.fingerprint)


@router.post("/{draft_id}/build_declaration_attachments", response_model=DraftDeclarationAttachmentsBuildOut)
def admin_build_order_draft_declaration_attachments(draft_id: int,
        current_user: User = Depends(require_roles("admin", "manager"))):
    return _attachment_operation(build_declaration_attachment_package, draft_id, current_user.id)


@router.get("/{draft_id}/declaration_attachments")
def admin_download_order_draft_declaration_attachments(draft_id: int, request: Request,
        db: Session = Depends(get_db), current_user: User = Depends(require_roles("admin", "manager"))) -> FileResponse:
    package_path = _attachment_operation(get_declaration_attachment_package_path, draft_id, current_user.id)
    log_event(db=db, event_type="declaration_attachments_downloaded", client_id=current_user.client_id,
              user_id=current_user.id, request=request,
              meta_dict={"draft_id": draft_id, "package_filename": package_path.name})
    return FileResponse(path=str(package_path), filename=package_path.name, media_type="application/zip")


@router.get("/{draft_id}", response_model=OrderDraftOut)
def admin_get_order_draft(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderDraftOut:
    draft = db.query(OrderDraft).filter(OrderDraft.id == draft_id).first()
    if draft is None:
        raise HTTPException(status_code=404, detail="Draft not found")

    try:
        target_client_id = require_draft_resource(db, draft, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(404, "Draft not found") from exc
    out = _to_draft_out(db, draft, include_documents=True)
    from app.domain.drafts.working_versions import describe_working
    try:
        out.working_version = describe_working(db, draft, current_user)
    except ValueError as exc:
        raise HTTPException(409, "working_version_source_unavailable") from exc
    from app.domain.drafts.working_sources import relation as working_relation,source_pair
    if working_relation(db,draft.id) is not None:
        from app.domain.document_register.preview import _source
        from app.domain.drafts.working_text_evidence import document_fields,ledger,WorkingTextEvidenceConflict
        try:
            current=ledger(draft)['current']
            for view in out.documents:
                alias=db.get(DraftDocument,view.id);pair=source_pair(db,draft,alias,target_client_id)
                if pair is not None and str(alias.id) in current:
                    base_review,base_job=_source(db,pair[0],pair[1],target_client_id)
                    effective=document_fields(draft,alias,base_review,base_job)
                    if effective is not None:view.extracted_fields=effective
        except (ValueError,OSError) as exc:
            raise HTTPException(409,'working_text_current_source_unavailable') from exc
    if draft.status == "confirmed":
        from app.domain.document_register.saved_review import saved_registry_snapshot
        try:
            out.saved_document_register = saved_registry_snapshot(draft, target_client_id, out.documents)
        except (ValueError, TypeError, KeyError, DeclarationAttachmentConflictError) as exc:
            raise HTTPException(409, "saved_document_register_unavailable") from exc
    if draft.status == "draft":
        from app.domain.document_register.checklist import inspect_checklist
        out.checklist = _attachment_operation(inspect_checklist, db, draft, current_user.id, out.checklist)
    log_event(
        db=db,
        event_type="admin.order_draft.get",
        client_id=target_client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, "draft_id": draft_id},
    )
    return out


@router.patch("/{draft_id}/confirm", response_model=ConfirmDraftOut)
def admin_confirm_order_draft(
    draft_id: int,
    payload: ConfirmDraftIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ConfirmDraftOut:
    try:
        try:
            result = confirm_draft(
                draft_id=draft_id,
                overrides=payload.overrides or {},
                actor_user_id=current_user.id,
                db=db,
            )
        except DraftValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={"missing": exc.missing, "source": exc.source, "hint": exc.hint},
            ) from exc
        except DraftConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except DraftPreconditionError as exc:
            detail = str(exc)
            if detail.startswith("draft_not_found:"):
                raise HTTPException(status_code=404, detail=detail) from exc
            raise HTTPException(status_code=422, detail=detail) from exc

        log_event(
            db=db,
            event_type="admin.order_draft.confirm",
            commit=False,
            client_id=result["client_id"],
            user_id=current_user.id,
            request=request,
            meta_dict={"draft_id": draft_id, "order_id": result.get("order_id"), "actor_client_id": current_user.client_id, "target_client_id": result["client_id"]},
        )
        response = ConfirmDraftOut(
            order_id=int(result["order_id"]),
            summary_warnings=[item for item in (result.get("summary_warnings") or []) if isinstance(item, str)],
        )
        db.commit()
        return response
    except BaseException:
        db.rollback()
        raise


@router.patch("/{draft_id}/reject", response_model=OrderDraftOut)
def admin_reject_order_draft(
    draft_id: int,
    payload: DraftRejectIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> OrderDraftOut:
    draft, authorized_client_id = _require_owned_draft(
        db,
        draft_id,
        current_user,
        not_found_detail="Draft not found",
        lock=True,
    )
    from app.domain.drafts.working_sources import relation as working_relation
    if working_relation(db, draft.id) is not None:
        raise HTTPException(409, "working_version_originals_are_references")
    if draft.status == "confirmed":
        raise HTTPException(status_code=409, detail="draft_already_confirmed")
    if draft.status == "rejected":
        raise HTTPException(status_code=409, detail="draft_already_rejected")

    draft.status = "rejected"
    draft.reviewer_notes = payload.reason.strip()
    db.commit()
    db.refresh(draft)

    out = _to_draft_out(db, draft, include_documents=True)
    log_event(
        db=db,
        event_type="draft_rejected",
        client_id=authorized_client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"draft_id": draft.id, "inbound_message_id": draft.inbound_message_id, "reason": payload.reason.strip()},
    )
    return out


@draft_documents_router.get("/{draft_document_id}/download")
def admin_download_draft_document(
    draft_document_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> FileResponse:
    doc = db.query(DraftDocument).filter(DraftDocument.id == draft_document_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="draft_document_not_found")

    draft = db.get(OrderDraft, doc.draft_id)
    try:
        client_id = require_draft_resource(db, draft, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(404, "draft_document_not_found") from exc

    storage_key = (doc.storage_key or "").strip()
    if not storage_key:
        raise HTTPException(status_code=404, detail="draft_document_file_not_found")

    root = get_imap_storage_dir().resolve()
    candidate_path = root / storage_key
    try:
        job = validated_draft_document_job(db, doc, client_id, candidate_path)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=423, detail="document_scan_required") from exc
    file_path = candidate_path.resolve()
    try:
        file_path.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="draft_document_file_not_found") from exc

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="draft_document_file_not_found")

    from app.services.document_pipeline import verified_bytes
    try:
        verified_bytes(job)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=423, detail="document_scan_required") from exc

    log_event(
        db=db,
        event_type="draft_file_downloaded",
        client_id=client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, 
            "draft_document_id": doc.id,
            "draft_id": doc.draft_id,
            "doc_code": doc.doc_code,
            "storage_key": storage_key,
        },
    )

    filename = doc.filename or Path(storage_key).name
    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type=doc.mime_type or "application/octet-stream",
    )


@draft_documents_router.post("/{draft_document_id}/reprocess", response_model=DraftDocumentReprocessOut)
def admin_reprocess_draft_document(
    draft_document_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> DraftDocumentReprocessOut:
    doc = db.get(DraftDocument, draft_document_id)
    draft = db.get(OrderDraft, doc.draft_id) if doc is not None else None
    try:
        authorized_client_id = require_draft_resource(db, draft, current_user, [doc] if doc else [])
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=404, detail=f"draft_document_not_found:{draft_document_id}") from exc
    try:
        result = reprocess_draft_document(
            draft_document_id=draft_document_id,
            actor_user_id=current_user.id,
            authorized_client_id=authorized_client_id,
        )
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DraftPreconditionError as exc:
        detail = str(exc)
        if detail.startswith("draft_document_not_found:") or detail == "draft_resource_access_denied":
            raise HTTPException(status_code=404, detail=detail) from exc
        raise HTTPException(status_code=422, detail=detail) from exc

    log_event(
        db=db,
        event_type="admin.draft_document.reprocess",
        client_id=authorized_client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "draft_document_id": result.get("draft_document_id"),
            "doc_code": result.get("doc_code"),
            "status": result.get("status"),
        },
    )
    return DraftDocumentReprocessOut(
        draft_document_id=int(result["draft_document_id"]),
        doc_code=str(result["doc_code"]),
        status=str(result["status"]),
    )
