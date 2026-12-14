import hashlib
import os
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import UploadFile

from app.core.config import get_bap_storage_dir, settings


class BapStorageError(Exception):
    pass


class BapFileTooLarge(BapStorageError):
    pass


class BapUnsupportedFileType(BapStorageError):
    pass


class BapStoragePathError(BapStorageError):
    pass


_ALLOWED_EXTENSIONS = {".csr", ".req", ".crt", ".cer", ".pem", ".pfx", ".zip"}
_ALLOWED_MIME_TYPES = {
    "application/octet-stream",
    "application/pkcs10",
    "application/x-x509-ca-cert",
    "application/pkix-cert",
    "application/x-pem-file",
    "application/x-pkcs12",
    "application/zip",
    "text/plain",
}


def _safe_filename(name: str | None) -> str:
    raw = (name or "file").replace("\x00", "")
    if ".." in raw or ":" in raw or "/" in raw or "\\" in raw:
        raise BapUnsupportedFileType("unsafe_filename")
    base = os.path.basename(raw).strip()
    if not base:
        return "file"
    return base


def _validate_file_type(filename: str, mime_type: str | None) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise BapUnsupportedFileType("unsupported_file_type")

    normalized_mime = (mime_type or "").strip().lower()
    if normalized_mime and normalized_mime not in _ALLOWED_MIME_TYPES:
        raise BapUnsupportedFileType("unsupported_mime_type")


def _get_request_storage_dir(request_id: int) -> Path:
    base_dir = get_bap_storage_dir()
    request_dir = base_dir / str(request_id)
    request_dir.mkdir(parents=True, exist_ok=True)
    return request_dir


def generate_safe_filename(
    request_id: int,
    artifact_type: Literal["csr", "crt", "bundle"],
    original_filename: str | None = None,
) -> str:
    uuid_part = uuid4().hex

    if original_filename:
        safe_orig = _safe_filename(original_filename)
        ext = Path(safe_orig).suffix.lower()
        if ext in _ALLOWED_EXTENSIONS:
            extension = ext
        else:
            extension = f".{artifact_type}"
    else:
        extension = f".{artifact_type}"

    return f"{uuid_part}_{artifact_type}{extension}"


def get_artifact_path(
    request_id: int,
    artifact_type: Literal["csr", "crt", "bundle"],
    filename: str | None = None,
) -> Path:
    request_dir = _get_request_storage_dir(request_id)

    if filename:
        safe_name = _safe_filename(filename)
        if not safe_name:
            raise BapStoragePathError("invalid_filename")
    else:
        safe_name = generate_safe_filename(request_id, artifact_type)

    full_path = (request_dir / safe_name).resolve()
    if request_dir not in full_path.parents and full_path != request_dir:
        raise BapStoragePathError("path_traversal_attempted")

    return full_path


async def save_bap_file(
    request_id: int,
    artifact_type: Literal["csr", "crt", "bundle"],
    upload_file: UploadFile,
) -> dict:
    safe_filename = _safe_filename(upload_file.filename)
    _validate_file_type(safe_filename, upload_file.content_type)
    allowed = {"csr": {".csr", ".req", ".pem"}, "crt": {".crt", ".cer", ".pem"}, "bundle": {".zip"}}
    if Path(safe_filename).suffix.lower() not in allowed[artifact_type]:
        raise BapUnsupportedFileType("wrong_artifact_type")

    max_bytes = int(getattr(settings, "BAP_CERT_MAX_FILE_BYTES", 5 * 1024 * 1024))
    predeclared_size = getattr(upload_file, "size", None)
    if isinstance(predeclared_size, int) and predeclared_size > max_bytes:
        raise BapFileTooLarge("file_too_large")

    storage_path = get_artifact_path(request_id, artifact_type, safe_filename)

    total_bytes = 0
    digest = hashlib.sha256()
    temporary = storage_path.with_name(f".{uuid4().hex}.upload")
    try:
        with temporary.open("xb") as out:
            while True:
                chunk = await upload_file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise BapFileTooLarge("file_too_large")
                digest.update(chunk)
                out.write(chunk)
        if not total_bytes:
            raise BapStorageError("empty_file")
        os.replace(temporary, storage_path)
    finally:
        temporary.unlink(missing_ok=True)

    return {
        "path": str(storage_path),
        "filename": storage_path.name,
        "size": total_bytes,
        "sha256": digest.hexdigest(),
        "artifact_type": artifact_type,
    }


def list_request_artifacts(request_id: int) -> list[dict]:
    request_dir = _get_request_storage_dir(request_id)
    artifacts = []

    if request_dir.exists():
        for file_path in request_dir.iterdir():
            if file_path.is_file():
                try:
                    stat = file_path.stat()
                    artifacts.append(
                        {
                            "filename": file_path.name,
                            "path": str(file_path),
                            "size": stat.st_size,
                            "modified": stat.st_mtime,
                        }
                    )
                except OSError:
                    continue

    return artifacts
