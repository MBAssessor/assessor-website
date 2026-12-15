import hashlib
import os
from pathlib import Path
from pathlib import PurePosixPath
from uuid import uuid4

from fastapi import UploadFile

from app.core.config import get_imap_storage_dir, settings


class DraftUploadStorageError(Exception):
    pass


class DraftUploadTooLarge(DraftUploadStorageError):
    pass


class DraftUnsupportedFileType(DraftUploadStorageError):
    pass


class DraftStoragePathError(DraftUploadStorageError):
    pass


_ALLOWED_EXTENSIONS = {".pdf", ".txt", ".json", ".csv", ".png", ".jpg", ".jpeg", ".doc", ".docx", ".xls", ".xlsx"}
_DISALLOWED_MIME_TYPES = {
    "application/x-msdownload",
    "application/x-dosexec",
    "application/x-msi",
    "application/x-sh",
}


def _safe_filename(name: str | None) -> str:
    raw = (name or "file").replace("\x00", "")
    if ".." in raw or ":" in raw:
        raise DraftUnsupportedFileType("unsupported_file_type")
    base = os.path.basename(raw).strip()
    if not base:
        return "file"
    return base


def _draft_upload_root() -> Path:
    # Reuse runtime storage root; uploads are isolated under uploads/drafts.
    return get_imap_storage_dir() / "uploads" / "drafts"


def _validate_file_type(filename: str, mime_type: str | None) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise DraftUnsupportedFileType("unsupported_file_type")

    normalized_mime = (mime_type or "").strip().lower()
    if normalized_mime in _DISALLOWED_MIME_TYPES:
        raise DraftUnsupportedFileType("unsupported_file_type")


def _validate_storage_key(storage_key: str) -> None:
    key = storage_key.strip()
    if not key or ":" in key:
        raise DraftStoragePathError("invalid_upload_path")
    if key.startswith("/") or key.startswith("\\"):
        raise DraftStoragePathError("invalid_upload_path")
    parts = PurePosixPath(key).parts
    if any(part in {"..", "."} for part in parts):
        raise DraftStoragePathError("invalid_upload_path")
    if not key.startswith("uploads/drafts/"):
        raise DraftStoragePathError("invalid_upload_path")


async def save_upload(draft_id: int, upload_file: UploadFile, *, authorized_client_id: int) -> dict:
    filename = _safe_filename(upload_file.filename)
    _validate_file_type(filename, upload_file.content_type)

    from app.services.document_pipeline import store_upload
    try:
        meta = await store_upload(upload_file, max_bytes=settings.DRAFT_UPLOAD_MAX_BYTES,
                                  quota_context={'client_id': authorized_client_id})
    except ValueError as exc:
        if str(exc) == "file_size_limit":
            raise DraftUploadTooLarge("file_too_large") from exc
        raise DraftUploadStorageError(str(exc)) from exc
    path = Path(meta["storage_path"])
    return {"storage_key": path.relative_to(get_imap_storage_dir().resolve()).as_posix(),
            "sha256": meta["sha256"], "size_bytes": meta["size_bytes"],
            "mime_type": meta["mime"], "filename": meta["filename"], "ingest_metadata": meta}
