from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import os
import stat
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class OrderSubmissionMessage:
    id: int
    order_submission_id: int
    direction: str
    system: str
    message_type: str | None
    lrn: str | None
    mrn: str | None
    remote_message_id: str | None
    payload_content_type: str
    payload_sha256: str | None
    payload_size_bytes: int | None
    payload_path: str | None
    summary_json: str | None
    created_at: str | None


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _messages_base_dir() -> Path:
    return _backend_root() / "storage" / "runtime" / "submissions" / "messages"


def _coerce_summary(summary: dict[str, Any] | None) -> str | None:
    if summary is None:
        return None
    return json.dumps(summary, ensure_ascii=True)


def _normalize_payload_path(path: Path) -> str:
    root = _backend_root()
    try:
        return str(path.resolve().relative_to(root.resolve())).replace("\\", "/")
    except ValueError:
        return str(path.resolve()).replace("\\", "/")


def _write_payload(order_submission_id: int, message_id: int, payload_bytes: bytes) -> str:
    payload_dir = _messages_base_dir() / str(order_submission_id)
    payload_dir.mkdir(parents=True, exist_ok=True)
    payload_path = payload_dir / f"{message_id}.xml"
    payload_path.write_bytes(payload_bytes)
    return _normalize_payload_path(payload_path)


@dataclass(frozen=True)
class OwnedPayload:
    path: Path
    sha256: str
    device: int
    inode: int


def _safe_directory(path: Path) -> None:
    for parent in [path, *path.parents]:
        try:
            info = parent.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('PAYLOAD_REPARSE_POINT_OR_NOT_DIRECTORY')


def _sync_directory(path: Path) -> None:
    # Required for publication durability on the intended Linux host. Refuse
    # unsupported hosts rather than imply a portable crash-durability proof.
    if os.name != 'posix':
        raise OSError('POSIX_DIRECTORY_DURABILITY_REQUIRED')
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | getattr(os, 'O_NOFOLLOW', 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_owned_payload(submission_id: int, message_id: int, data: bytes,
                         owned: list[OwnedPayload]) -> str:
    root = _messages_base_dir().absolute()
    _safe_directory(root)
    if not root.is_dir():
        raise ValueError('EXISTING_MESSAGES_ROOT_REQUIRED')
    directory = root / str(int(submission_id))
    directory.mkdir(exist_ok=True)
    _safe_directory(directory)
    # Directory creation itself must also be durable. This intentionally fails
    # before publishing on unsupported hosts; no host settings are changed.
    _sync_directory(directory.parent)
    final = directory / f'{int(message_id)}.{uuid.uuid4().hex}.xml'
    part = directory / (final.name + '.part')
    digest = sha256(data).hexdigest()
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    part_info = os.fstat(fd)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        # Exclusive publication: unlike replace/rename, link cannot overwrite.
        os.link(part, final, follow_symlinks=False)
        info = final.lstat()
        owned.append(OwnedPayload(final, digest, info.st_dev, info.st_ino))
        part.unlink()
        _sync_directory(directory)
    finally:
        try:
            current = part.lstat()
        except FileNotFoundError:
            current = None
        if current and (current.st_dev, current.st_ino) == (part_info.st_dev, part_info.st_ino):
            part.unlink()
    return _normalize_payload_path(final)


def discard_uncommitted_owned(owned: list[OwnedPayload]) -> None:
    """Only call after a proven pre-commit rollback, never ambiguous commit."""
    root = _messages_base_dir().resolve()
    for item in owned:
        if not item.path.exists():
            continue
        _safe_directory(item.path.parent)
        if not item.path.resolve().is_relative_to(root):
            raise ValueError('PAYLOAD_OUTSIDE_OWN_ROOT')
        info = item.path.lstat()
        if ((info.st_dev, info.st_ino) != (item.device, item.inode) or
                sha256(item.path.read_bytes()).hexdigest() != item.sha256):
            raise ValueError('PAYLOAD_OWNERSHIP_CHANGED')
        item.path.unlink()


def _read_payload(payload_path: str | None) -> bytes | None:
    if not payload_path:
        return None
    root = _backend_root().resolve()
    candidate = Path(payload_path)
    if not candidate.is_absolute():
        candidate = (root / candidate).resolve()
    if not candidate.exists() or not candidate.is_file():
        return None
    return candidate.read_bytes()


def record_submission_message(
    db: Session,
    *,
    order_submission_id: int,
    direction: str,
    system: str,
    message_type: str | None,
    lrn: str | None,
    mrn: str | None,
    remote_message_id: str | None,
    payload_bytes: bytes,
    content_type: str = "application/xml",
    summary: dict[str, Any] | None = None,
    _owned_files: list[OwnedPayload] | None = None,
) -> int:
    if not payload_bytes:
        payload_bytes = b""
    payload_hash = sha256(payload_bytes).hexdigest() if payload_bytes else None
    payload_size = len(payload_bytes)
    summary_json = _coerce_summary(summary)
    now_utc = datetime.now(timezone.utc)

    params = {
        "order_submission_id": int(order_submission_id),
        "direction": direction,
        "system": system,
        "message_type": message_type,
        "lrn": lrn,
        "mrn": mrn,
        "remote_message_id": remote_message_id,
        "payload_content_type": content_type,
        "payload_sha256": payload_hash,
        "payload_size_bytes": payload_size,
        "summary_json": summary_json,
        "created_at": now_utc,
    }
    dialect_name = str(db.get_bind().dialect.name).lower() if db.get_bind() is not None else ""
    if dialect_name == "postgresql":
        message_id = int(
            db.execute(
                text(
                    """
                    INSERT INTO order_submission_messages (
                        order_submission_id,
                        direction,
                        system,
                        message_type,
                        lrn,
                        mrn,
                        remote_message_id,
                        payload_content_type,
                        payload_sha256,
                        payload_size_bytes,
                        payload_path,
                        summary_json,
                        created_at
                    ) VALUES (
                        :order_submission_id,
                        :direction,
                        :system,
                        :message_type,
                        :lrn,
                        :mrn,
                        :remote_message_id,
                        :payload_content_type,
                        :payload_sha256,
                        :payload_size_bytes,
                        NULL,
                        :summary_json,
                        :created_at
                    )
                    RETURNING id
                    """
                ),
                params,
            ).scalar_one()
        )
    else:
        db.execute(
            text(
                """
                INSERT INTO order_submission_messages (
                    order_submission_id,
                    direction,
                    system,
                    message_type,
                    lrn,
                    mrn,
                    remote_message_id,
                    payload_content_type,
                    payload_sha256,
                    payload_size_bytes,
                    payload_path,
                    summary_json,
                    created_at
                ) VALUES (
                    :order_submission_id,
                    :direction,
                    :system,
                    :message_type,
                    :lrn,
                    :mrn,
                    :remote_message_id,
                    :payload_content_type,
                    :payload_sha256,
                    :payload_size_bytes,
                    NULL,
                    :summary_json,
                    :created_at
                )
                """
            ),
            params,
        )
        message_id = int(db.execute(text("SELECT last_insert_rowid()")).scalar_one())

    payload_path = (_write_payload(int(order_submission_id), message_id, payload_bytes)
                    if _owned_files is None else
                    _write_owned_payload(int(order_submission_id), message_id, payload_bytes, _owned_files))
    db.execute(
        text(
            """
            UPDATE order_submission_messages
            SET payload_path = :payload_path
            WHERE id = :message_id
            """
        ),
        {"payload_path": payload_path, "message_id": message_id},
    )
    db.flush()
    return message_id


def list_submission_messages(db: Session, *, order_submission_id: int) -> list[OrderSubmissionMessage]:
    rows = db.execute(
        text(
            """
            SELECT
                id,
                order_submission_id,
                direction,
                system,
                message_type,
                lrn,
                mrn,
                remote_message_id,
                payload_content_type,
                payload_sha256,
                payload_size_bytes,
                payload_path,
                summary_json,
                created_at
            FROM order_submission_messages
            WHERE order_submission_id = :order_submission_id
            ORDER BY created_at DESC, id DESC
            """
        ),
        {"order_submission_id": int(order_submission_id)},
    ).all()
    return [
        OrderSubmissionMessage(
            id=int(row[0]),
            order_submission_id=int(row[1]),
            direction=str(row[2]),
            system=str(row[3]),
            message_type=(str(row[4]) if row[4] is not None else None),
            lrn=(str(row[5]) if row[5] is not None else None),
            mrn=(str(row[6]) if row[6] is not None else None),
            remote_message_id=(str(row[7]) if row[7] is not None else None),
            payload_content_type=str(row[8]),
            payload_sha256=(str(row[9]) if row[9] is not None else None),
            payload_size_bytes=(int(row[10]) if row[10] is not None else None),
            payload_path=(str(row[11]) if row[11] is not None else None),
            summary_json=(str(row[12]) if row[12] is not None else None),
            created_at=(row[13].isoformat() if getattr(row[13], "isoformat", None) else (str(row[13]) if row[13] else None)),
        )
        for row in rows
    ]


def get_submission_message(db: Session, *, message_id: int) -> OrderSubmissionMessage | None:
    row = db.execute(
        text(
            """
            SELECT
                id,
                order_submission_id,
                direction,
                system,
                message_type,
                lrn,
                mrn,
                remote_message_id,
                payload_content_type,
                payload_sha256,
                payload_size_bytes,
                payload_path,
                summary_json,
                created_at
            FROM order_submission_messages
            WHERE id = :message_id
            """
        ),
        {"message_id": int(message_id)},
    ).first()
    if row is None:
        return None
    return OrderSubmissionMessage(
        id=int(row[0]),
        order_submission_id=int(row[1]),
        direction=str(row[2]),
        system=str(row[3]),
        message_type=(str(row[4]) if row[4] is not None else None),
        lrn=(str(row[5]) if row[5] is not None else None),
        mrn=(str(row[6]) if row[6] is not None else None),
        remote_message_id=(str(row[7]) if row[7] is not None else None),
        payload_content_type=str(row[8]),
        payload_sha256=(str(row[9]) if row[9] is not None else None),
        payload_size_bytes=(int(row[10]) if row[10] is not None else None),
        payload_path=(str(row[11]) if row[11] is not None else None),
        summary_json=(str(row[12]) if row[12] is not None else None),
        created_at=(row[13].isoformat() if getattr(row[13], "isoformat", None) else (str(row[13]) if row[13] else None)),
    )


def get_message_payload_bytes(db: Session, *, message_id: int) -> bytes | None:
    message = get_submission_message(db, message_id=message_id)
    if message is None:
        return None
    return _read_payload(message.payload_path)
