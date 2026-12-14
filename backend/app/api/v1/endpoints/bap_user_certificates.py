import io
import zipfile
from pathlib import Path
from typing import List
from fastapi import APIRouter, Depends, File, HTTPException, Request, status, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_roles
from app.domain.bap.storage import save_bap_file, get_artifact_path, list_request_artifacts, BapStorageError, BapFileTooLarge, BapUnsupportedFileType
from app.domain.bap.windows_package import add_windows_helper
from app.models.audit_log import AuditLog
from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.user import User
from app.schemas.bap_user_certificates import (
    BapUserCertRequestCreate,
    BapUserCertRequestOut,
    BapUserCertRequestList,
    BapUserCertGenerateRequest,
    BapUserCertGenerateResponse,
    BapUserCertUploadCrtResponse,
    BapUserCertGeneratePfxRequest,
    BapUserCertGeneratePfxResponse,
    BapUserCertArtifactResponse,
    BapUserCertWindowsInfResponse,
    BapUserCertInstructionsResponse,
    BapUserCertSetupWizardResponse,
)
from app.services.audit import log_event

router = APIRouter()


@router.post("/admin/bap-cert-requests", response_model=BapUserCertRequestOut, status_code=status.HTTP_201_CREATED)
def create_bap_cert_request(
    payload: BapUserCertRequestCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> BapUserCertRequestOut:
    """Create a new BAP user certificate request."""
    cert_req = BapUserCertRequest(
        client_id=current_user.client_id,
        created_by_user_id=current_user.id,
        first_name=payload.first_name,
        last_name=payload.last_name,
        full_name=payload.full_name,
        email=payload.email,
        generator_mode=payload.generator_mode,
        label=payload.label,
        status=payload.status,
        subject_cn=payload.full_name,
        subject_given_name=payload.first_name,
        subject_surname=payload.last_name,
        san_email=payload.email,
    )
    db.add(cert_req)
    db.commit()
    db.refresh(cert_req)

    log_event(
        db=db,
        event_type="bap_user_cert.request_created",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": cert_req.id,
            "status": cert_req.status,
            "generator_mode": cert_req.generator_mode,
        },
    )

    return BapUserCertRequestOut.model_validate(cert_req)


@router.get("/admin/bap-cert-requests", response_model=BapUserCertRequestList)
def list_bap_cert_requests(
    skip: int = 0,
    limit: int = 100,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> BapUserCertRequestList:
    """List all BAP user certificate requests."""
    rows = db.execute(
        select(BapUserCertRequest).offset(skip).limit(limit)
    ).scalars().all()

    return BapUserCertRequestList(
        items=[BapUserCertRequestOut.model_validate(r) for r in rows],
        total=len(rows),
    )


@router.get("/admin/bap-cert-requests/{request_id}", response_model=BapUserCertRequestOut)
def get_bap_cert_request(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> BapUserCertRequestOut:
    """Get a specific BAP user certificate request by ID."""
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    return BapUserCertRequestOut.model_validate(cert_req)


# Phase 28A.2.2 scaffold
@router.post("/admin/bap-cert-requests/{request_id}/generate", response_model=BapUserCertGenerateResponse)
def generate_bap_cert_request(
    request_id: int,
    payload: BapUserCertGenerateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> BapUserCertGenerateResponse:
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    if payload.generator_mode not in ("windows_inf", "openssl_linux"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_GENERATOR_MODE",
                "message": "Neteisingas generatoriaus režimas",
                "hint": "Naudokite: windows_inf arba openssl_linux",
                "fields": ["generator_mode"],
            },
        )

    response = BapUserCertGenerateResponse(
        request_id=request_id,
        status="generation_planned",
        generator_mode=payload.generator_mode,
        phase="28A.2.2",
        artifacts_planned=["csr", "private_key", "request_manifest"],
        message="Scaffold only. Real key/CSR generation is not enabled in this phase.",
    )

    log_event(
        db=db,
        event_type="bap_user_cert.generation_planned",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "status": response.status,
            "generator_mode": payload.generator_mode,
        },
    )

    return response


@router.post(
    "/admin/bap-cert-requests/{request_id}/upload-crt",
    response_model=BapUserCertUploadCrtResponse,
    status_code=status.HTTP_200_OK,
)
async def upload_crt_bap_cert_request(
    request_id: int,
    file: UploadFile = File(...),
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    """Upload CRT certificate file for BAP certificate request."""
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    if not file.filename or not file.filename.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_CRT_FILENAME",
                "message": "CRT failo pavadinimas negali būti tuščias",
                "hint": "Įkelkite galiojantį .cer, .crt arba .pem failo pavadinimą.",
                "fields": ["filename"],
            },
        )

    try:
        file_info = await save_bap_file(request_id, "crt", file)
    except BapFileTooLarge:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "CRT_FILE_TOO_LARGE",
                "message": "CRT failas yra per didelis",
                "hint": "Įkelkite failą, kurio dydis neviršija nustatyto limito.",
                "fields": ["file"],
            },
        )
    except BapUnsupportedFileType:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_CRT_FILE",
                "message": "Neteisingas CRT failo tipas arba plėtinys",
                "hint": "Įkelkite galiojantį .cer, .crt arba .pem failą su tinkamu MIME tipu.",
                "fields": ["file"],
            },
        )
    except BapStorageError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "CRT_STORAGE_ERROR",
                "message": "Nepavyko išsaugoti CRT failo",
                "hint": "Bandykite dar kartą arba susisiekite su administratoriumi.",
            },
        )

    cert_req.crt_parse_meta_json = {
        "filename": file_info["filename"],
        "content_type": file.content_type,
        "size": file_info["size"],
        "sha256": file_info["sha256"],
        "stored": True,
    }
    cert_req.generation_meta_json = {
        **(cert_req.generation_meta_json or {}),
        "crt_uploaded": True,
        "crt_filename": file_info["filename"],
    }
    cert_req.status = "crt_uploaded"
    db.commit()

    log_event(
        db=db,
        event_type="bap_user_cert.crt_uploaded",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "status": "crt_uploaded",
            "filename": file_info["filename"],
            "content_type": file.content_type,
            "size": file_info["size"],
            "artifact_type": file_info["artifact_type"],
        },
    )

    return BapUserCertUploadCrtResponse(
        request_id=request_id,
        status="crt_uploaded",
        phase="28A.7.1",
        filename=file_info["filename"],
        content_type=file.content_type,
        message="CRT certificate uploaded and stored.",
    )


# Phase 28A.7.1 - BAP storage hardening
@router.post("/admin/bap-cert-requests/{request_id}/upload-csr")
async def upload_csr_bap_cert_request(
    request_id: int,
    file: UploadFile = File(...),
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    """Upload CSR certificate signing request file for BAP certificate request."""
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    try:
        info = await save_bap_file(request_id, "csr", file)
    except BapStorageError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_CSR_FILE", "message": "Nepavyko išsaugoti CSR failo."}) from exc
    cert_req.generation_meta_json = {
        **(cert_req.generation_meta_json or {}),
        "csr_uploaded": True, "csr_filename": info["filename"], "csr_sha256": info["sha256"],
    }
    db.commit()
    log_event(db=db, event_type="bap_user_cert.csr_uploaded", client_id=current_user.client_id,
              user_id=current_user.id, request=request,
              meta_dict={"request_id": request_id, "filename": info["filename"], "size": info["size"]})
    return {"request_id": request_id, "status": "csr_uploaded", "filename": info["filename"],
            "size": info["size"], "message": "CSR file stored; cryptographic verification is pending."}


# Phase 28A.2.4 scaffold
@router.post("/admin/bap-cert-requests/{request_id}/generate-pfx", response_model=BapUserCertGeneratePfxResponse)
def generate_pfx_bap_cert_request(
    request_id: int,
    payload: BapUserCertGeneratePfxRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> BapUserCertGeneratePfxResponse:
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    response = BapUserCertGeneratePfxResponse(
        request_id=request_id,
        status="pfx_generation_planned",
        phase="28A.2.4",
        artifacts_planned=["pfx_bundle", "bundle_manifest"],
        message="Scaffold only. Real PFX generation is not enabled in this phase.",
    )

    log_event(
        db=db,
        event_type="bap_user_cert.pfx_generation_planned",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "status": response.status,
            "include_chain": payload.include_chain,
            "password_mode": payload.password_mode,
        },
    )

    return response


# Phase 28A.2.5 scaffold
ALLOWED_ARTIFACTS = {"csr", "private_key", "request_manifest", "crt_file", "pfx_bundle", "bundle_manifest"}


def generate_inf_text(cert_req: BapUserCertRequest) -> str:
    return f"""[Version]
Signature="$Windows NT$"

[NewRequest]
Subject = "CN={cert_req.full_name}, G={cert_req.first_name}, SN={cert_req.last_name}"
KeySpec = 1
KeyLength = 2048
Exportable = TRUE
MachineKeySet = FALSE
SMIME = FALSE
PrivateKeyArchive = FALSE
UserProtected = TRUE
UseExistingKeySet = FALSE
ProviderName = "Microsoft RSA SChannel Cryptographic Provider"
ProviderType = 12
RequestType = PKCS10
KeyUsage = 0xa0

[Extensions]
2.5.29.17 = "{{text}}"
_continue_ = "email={cert_req.email}"

[EnhancedKeyUsageExtension]
OID=1.3.6.1.5.5.7.3.2
"""


@router.get("/admin/bap-cert-requests/{request_id}/bundle")
def get_bap_cert_request_bundle(request_id: int, request: Request = None, db: Session = Depends(get_db), current_user: User = Depends(require_roles("admin", "manager"))):
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    bundle_filename = f"bap_cert_{request_id}_bundle.zip"
    bundle_entries = [f"bap_cert_{request_id}.inf"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        # Add INF file
        inf_text = generate_inf_text(cert_req)
        zf.writestr(f"bap_cert_{request_id}.inf", inf_text.encode("utf-16"))

        # Include only the current public CSR and certificate, never stale files or keys.
        meta = cert_req.generation_meta_json or {}
        artifacts = []
        current = {}
        reserved = {"request.inf", "request.json", "request.csr", "certificate.cer", "README.txt"}
        for kind, field, extensions in [("csr", "csr_filename", {".csr", ".req", ".pem"}),
                                         ("crt", "crt_filename", {".crt", ".cer", ".pem"})]:
            name = meta.get(field)
            if not name:
                continue
            if Path(name).suffix.lower() not in extensions:
                raise HTTPException(status_code=422, detail="Invalid public artifact extension")
            path = get_artifact_path(request_id, kind, name)
            if not path.is_file():
                raise HTTPException(status_code=409, detail="Trūksta saugomo failo. Įkelkite CSR / sertifikatą iš naujo.")
            data = path.read_bytes()
            if b"PRIVATE KEY" in data:
                raise HTTPException(status_code=422, detail="Privatus raktas negali būti ZIP pakete.")
            current[kind] = data
            artifacts.append(name)
            if name not in reserved:
                zf.writestr(name, data)
        add_windows_helper(zf, cert_req, inf_text.encode("utf-16"), current.get("csr"), current.get("crt"))
        bundle_entries = zf.namelist()

    buffer.seek(0)
    content = buffer.read()
    cert_req.generation_meta_json = {**(cert_req.generation_meta_json or {}), "inf_generated": True}
    cert_req.bundle_manifest_json = {
        "bundle_filename": bundle_filename,
        "entries": bundle_entries,
        "artifact_count": len(artifacts),
        "includes_private_key": False,
    }
    db.commit()

    log_event(
        db=db,
        event_type="bap_user_cert.bundle_downloaded",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "bundle_size": len(content),
            "artifact_count": len(artifacts),
            "bundle_filename": bundle_filename,
            "entries": bundle_entries,
            "includes_private_key": False,
            "message": "ZIP bundle generated without private key.",
        },
    )

    return Response(
        content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{bundle_filename}"'
        },
    )


# Phase 28A.3 Windows INF generator scaffold
@router.get("/admin/bap-cert-requests/{request_id}/artifacts/windows-inf", response_model=BapUserCertWindowsInfResponse)
def get_bap_cert_request_windows_inf(request_id: int, request: Request = None, db: Session = Depends(get_db), current_user: User = Depends(require_roles("admin", "manager"))):
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    if cert_req.generator_mode != "windows_inf":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_GENERATOR_MODE",
                "message": "Neteisingas generatoriaus režimas",
                "hint": "PraÅ¡ymui turi bÅ«ti windows_inf reÅ¾imas.",
                "fields": ["generator_mode"],
            },
        )

    inf_content = generate_inf_text(cert_req)

    cert_req.generation_meta_json = {**(cert_req.generation_meta_json or {}), "inf_generated": True}
    db.commit()

    response = BapUserCertWindowsInfResponse(
        request_id=request_id,
        status="windows_inf_ready",
        phase="28A.3",
        generator_mode="windows_inf",
        filename=f"bap_cert_{request_id}.inf",
        content_type="text/plain",
        inf_text=inf_content,
        message="Scaffold only. INF prepared for local Windows certificate request workflow.",
    )

    log_event(
        db=db,
        event_type="bap_user_cert.windows_inf_generated",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "generator_mode": cert_req.generator_mode,
            "filename": response.filename,
        },
    )

    return response


# Phase 28A.4 Windows INF instructions
@router.get("/admin/bap-cert-requests/{request_id}/instructions/windows-inf", response_model=BapUserCertInstructionsResponse)
def get_bap_cert_request_windows_inf_instructions(
    request_id: int,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    if cert_req.generator_mode != "windows_inf":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_GENERATOR_MODE",
                "message": "Neteisingas generatoriaus režimas",
                "hint": "PraÅ¡ymui turi bÅ«ti windows_inf reÅ¾imas.",
                "fields": ["generator_mode"],
            },
        )

    filename = f"bap_cert_{request_id}.inf"

    steps = [
        "1. Atsisiųskite šio asmens INF į vartotojo kompiuterio Downloads aplanką (UTF-16 LE su BOM).",
        "2. Patikrinkite asmens vardą, pavardę ir el. paštą. Skirtingų asmenų failų nemaišykite.",
        "3. Windows PowerShell paleiskite certreq komandą; sukuriamas .csr ir vietinis privatus raktas.",
        "4. Patikrinkite CSR Subject laukus ir pateikite .csr muitinės BAP portale.",
        "5. Atsisiųskite BAP išduotą .crt arba .cer ir įkelkite į Web Assessor prie to paties CSR.",
        "Privatus raktas lieka vartotojo kompiuteryje. Įkėlimas nereiškia patikros ar aktyvavimo.",
    ]
    commands = [
        f'certreq -new "$env:USERPROFILE\\Downloads\\{filename}" "$env:USERPROFILE\\Downloads\\bap_cert_{request_id}.csr"'
    ]

    log_event(
        db=db,
        event_type="bap_user_cert.instructions_viewed",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "generator_mode": cert_req.generator_mode,
        },
    )

    return BapUserCertInstructionsResponse(
        request_id=request_id,
        generator_mode=cert_req.generator_mode,
        filename=filename,
        steps=steps,
        commands=commands,
        message="Follow steps to generate CSR locally using Windows certreq",
    )


# Phase 28A.5 Windows INF download
@router.get("/admin/bap-cert-requests/{request_id}/artifacts/windows-inf/download")
def download_bap_cert_windows_inf(
    request_id: int,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    if cert_req.generator_mode != "windows_inf":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_GENERATOR_MODE",
                "message": "Neteisingas generatoriaus režimas",
                "hint": "PraÅ¡ymui turi bÅ«ti windows_inf reÅ¾imas.",
                "fields": ["generator_mode"],
            },
        )

    inf_text = generate_inf_text(cert_req)

    filename = f"bap_cert_{request_id}.inf"

    # Both INF download paths must persist progress, preserving uploaded-file metadata.
    cert_req.generation_meta_json = {**(cert_req.generation_meta_json or {}), "inf_generated": True}
    db.commit()

    # Audit
    log_event(
        db=db,
        event_type="bap_user_cert.windows_inf_downloaded",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "filename": filename,
        },
    )

    return Response(
        content=inf_text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16"),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        },
    )


# Phase 28A.X Certificate Setup Wizard
@router.get("/admin/bap-cert-requests/{request_id}/setup-wizard", response_model=BapUserCertSetupWizardResponse)
def get_bap_cert_request_setup_wizard(
    request_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
):
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    # Determine current step based on generation_meta_json
    meta = cert_req.generation_meta_json or {}

    inf_available = "inf_generated" in meta or "inf_text" in meta
    csr_uploaded = meta.get("csr_uploaded", False)
    crt_uploaded = meta.get("crt_uploaded", False)

    if not inf_available:
        step = "generate_inf"
        next_action = "generate_inf"
        message = "Ready to generate INF file"
    elif not csr_uploaded:
        step = "upload_csr"
        next_action = "upload_csr"
        message = "INF generated. Upload CSR file."
    elif not crt_uploaded:
        step = "upload_crt"
        next_action = "upload_crt"
        message = "CSR uploaded. Upload CRT file for verification."
    else:
        step = "ready"
        next_action = "verify_certificate"
        message = "Files stored. Certificate verification and activation are still required."

    # Get last audit event for this request
    last_audit = db.execute(
        select(AuditLog)
        .where(AuditLog.event_type.like("bap_user_cert.%"))
        .where(AuditLog.meta_json.like(f"%{request_id}%"))
        .order_by(AuditLog.ts_utc.desc())
        .limit(1)
    ).scalar_one_or_none()

    last_event = None
    last_event_at = None
    if last_audit:
        last_event = last_audit.event_type
        last_event_at = last_audit.ts_utc.isoformat() + "Z"

    return BapUserCertSetupWizardResponse(
        request_id=request_id,
        step=step,
        generator_mode=cert_req.generator_mode,
        files={
            "inf_available": inf_available,
            "csr_uploaded": csr_uploaded,
            "crt_uploaded": crt_uploaded,
        },
        next_action=next_action,
        message=message,
        last_event=last_event,
        last_event_at=last_event_at,
    )




@router.get("/admin/bap-cert-requests/{request_id}/artifacts/{artifact_name}", response_model=BapUserCertArtifactResponse)
def get_bap_cert_request_artifact(request_id: int, artifact_name: str, request: Request = None, db: Session = Depends(get_db), current_user: User = Depends(require_roles("admin", "manager"))):
    cert_req = db.execute(
        select(BapUserCertRequest).where(BapUserCertRequest.id == request_id)
    ).scalar_one_or_none()

    if not cert_req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BAP_REQUEST_NOT_FOUND",
                "message": "Prašymas nerastas",
                "hint": "Patikrinkite request_id",
            },
        )

    if artifact_name not in ALLOWED_ARTIFACTS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_ARTIFACT_NAME",
                "message": "Neteisingas artefakto pavadinimas",
                "hint": "LeidÅ¾iami artefaktai: csr, private_key, request_manifest, crt_file, pfx_bundle, bundle_manifest.",
                "fields": ["artifact_name"],
            },
        )

    response = BapUserCertArtifactResponse(
        request_id=request_id,
        artifact_name=artifact_name,
        status="artifact_planned",
        phase="28A.2.5",
        message="Scaffold only. Real artifact retrieval is not enabled in this phase.",
    )

    log_event(
        db=db,
        event_type="bap_user_cert.artifact_planned",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "request_id": request_id,
            "artifact_name": artifact_name,
            "status": response.status,
        },
    )

    return response

