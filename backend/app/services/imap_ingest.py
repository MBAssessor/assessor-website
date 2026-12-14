import hashlib
import imaplib
import ssl
import email
import os
from email.message import Message
from email.utils import parseaddr
from pathlib import Path
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.client_contact import ClientContact
from app.models.client_email import ClientEmail
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.user import User
from app.services.audit import log_event_system
from app.services.document_classifier import classify_document_type
from app.services.mime_attachment_filename import attachment_filename


class ImapIngestError(Exception):
    pass


class ImapIngestService:
    """
    Deterministic IMAP ingest service (no AI).
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        mailbox: str = "INBOX",
        storage_root: Path,
        use_ssl: bool = True,
        use_starttls: bool = False,
        timeout_seconds: int | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.mailbox = mailbox
        self.storage_root = storage_root
        self.use_ssl = use_ssl
        self.use_starttls = use_starttls
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _normalize_key_part(value: str | None) -> str:
        return (value or "").strip().lower()

    def _provider_message_id(self, uid: int) -> str:
        host = self._normalize_key_part(self.host)
        username = self._normalize_key_part(self.username)
        mailbox = self._normalize_key_part(self.mailbox)
        return f"imap:{host}:{username}:{mailbox}:{uid}"

    @staticmethod
    def _normalize_sender_email(value: str | None) -> str:
        raw = (value or "").strip()
        _, parsed = parseaddr(raw)
        candidate = parsed or raw
        return candidate.strip().lower()

    def _resolve_suggested_client_id(self, db: Session, from_email: str | None) -> int | None:
        normalized = self._normalize_sender_email(from_email)
        if not normalized or "@" not in normalized:
            return None

        email_client_ids = {
            int(cid)
            for (cid,) in db.query(ClientEmail.client_id)
            .filter(
                ClientEmail.is_active.is_(True),
                func.lower(ClientEmail.email) == normalized,
            )
            .all()
        }
        contact_client_ids = {
            int(cid)
            for (cid,) in db.query(ClientContact.client_id)
            .filter(
                ClientContact.is_active.is_(True),
                func.lower(ClientContact.email) == normalized,
            )
            .all()
        }

        client_ids = email_client_ids | contact_client_ids
        if len(client_ids) != 1:
            return None
        return next(iter(client_ids))

    @staticmethod
    def _generate_order_no(db: Session) -> str:
        year = datetime.utcnow().year
        last_id_row = db.query(Order.id).order_by(Order.id.desc()).first()
        next_seq = (int(last_id_row[0]) if last_id_row and last_id_row[0] is not None else 0) + 1
        return f"ASS-{year}-{next_seq:06d}"

    @staticmethod
    def _resolve_system_user_id(db: Session) -> int | None:
        row = db.query(User.id).filter(User.is_active.is_(True)).order_by(User.id.asc()).first()
        if not row:
            return None
        return int(row[0])

    def _maybe_auto_assign_client(
        self,
        db: Session,
        *,
        inbound: InboundMessage,
    ) -> int | None:
        if not settings.INBOUND_AUTO_ASSIGN_CLIENT:
            return None
        if inbound.client_id is not None:
            return None

        suggested_client_id = self._resolve_suggested_client_id(db, inbound.from_email)
        if suggested_client_id is None:
            return None

        inbound.client_id = suggested_client_id
        log_event_system(
            db,
            event_type="system.inbound_message.auto_assign_client",
            client_id=int(suggested_client_id),
            meta_dict={
                "message_id": inbound.id,
                "assigned_client_id": suggested_client_id,
                "previous_client_id": None,
                "from_email": inbound.from_email,
                "reason": "suggested_contact_match",
            },
        )
        return int(suggested_client_id)

    def _maybe_auto_create_order(
        self,
        db: Session,
        *,
        inbound: InboundMessage,
        attachments_count: int,
    ) -> int | None:
        if inbound.client_id is None:
            return None
        if settings.CORRESPONDENCE_MONITOR_ENABLED:
            from app.domain.preparation.correspondence_waiting import bind_inbound_reply
            reply=bind_inbound_reply(db,inbound)
            if reply['state']=='linked':return int(reply['order_id'])
            if reply['state'] in {'ambiguous_reply','reply_order_conflict','source_unavailable','automatic_reply'}:
                # Do not manufacture a new order from unresolved correspondence.
                return None
        if not settings.INBOUND_AUTO_CREATE_ORDER:
            return None
        if inbound.order_id is not None:
            return None
        if not (inbound.subject or "").strip() and attachments_count <= 0:
            return None
        if str(inbound.status or "").strip().lower() == "closed":
            return None

        actor_user_id = self._resolve_system_user_id(db)
        if actor_user_id is None:
            log_event_system(
                db,
                event_type="system.order.auto_create_from_inbound_skipped",
                meta_dict={
                    "message_id": inbound.id,
                    "client_id": inbound.client_id,
                    "reason": "no_active_user",
                },
            )
            return None

        order = Order(
            client_id=int(inbound.client_id),
            order_no=self._generate_order_no(db),
            title=(inbound.subject or "Auto-created from inbound").strip() or "Auto-created from inbound",
            # Keep compatibility with existing order lifecycle where "new" is the initial state.
            status="new",
            created_by_user_id=actor_user_id,
        )
        db.add(order)
        db.flush()

        inbound.order_id = int(order.id)
        log_event_system(
            db,
            event_type="system.order.auto_create_from_inbound",
            client_id=int(inbound.client_id),
            meta_dict={
                "message_id": inbound.id,
                "client_id": inbound.client_id,
                "order_id": order.id,
                "attachments_count": attachments_count,
                "reason": "inbound_auto_create_order",
            },
        )
        return int(order.id)

    def _maybe_link_attachments_to_order(
        self,
        db: Session,
        *,
        inbound: InboundMessage,
        attachments: list[InboundMessageAttachment],
    ) -> int:
        if not settings.INBOUND_AUTO_LINK_DOCUMENTS:
            return 0
        if inbound.order_id is None or inbound.client_id is None:
            return 0
        if not attachments:
            return 0

        actor_user_id = self._resolve_system_user_id(db)
        if actor_user_id is None:
            log_event_system(
                db,
                event_type="system.order_document.link_from_inbound_skipped",
                client_id=int(inbound.client_id),
                meta_dict={
                    "message_id": inbound.id,
                    "order_id": inbound.order_id,
                    "reason": "no_active_user",
                },
            )
            return 0

        linked_count = 0
        for attachment in attachments:
            if attachment.attached_order_id is not None or attachment.linked_document_id is not None:
                continue

            from app.services.document_pipeline import clean_job_for_path
            try:
                clean_job_for_path(db, attachment.storage_path, attachment.sha256)
            except (ValueError, OSError):
                continue

            doc = OrderDocument(
                order_id=int(inbound.order_id),
                client_id=int(inbound.client_id),
                doc_type="other",
                filename_original=attachment.filename,
                mime=attachment.content_type or "application/octet-stream",
                size=attachment.size,
                sha256=attachment.sha256,
                storage_path=attachment.storage_path,
                uploaded_by_user_id=actor_user_id,
            )
            db.add(doc)
            db.flush()

            self._maybe_auto_classify_document(
                db,
                inbound=inbound,
                doc=doc,
            )

            attachment.linked_document_id = int(doc.id)
            attachment.attached_order_id = int(inbound.order_id)
            attachment.attached_at = datetime.now(timezone.utc)
            linked_count += 1

        if linked_count > 0:
            log_event_system(
                db,
                event_type="system.order_document.link_from_inbound",
                client_id=int(inbound.client_id),
                meta_dict={
                    "message_id": inbound.id,
                    "order_id": inbound.order_id,
                    "attachments_linked_count": linked_count,
                    "reason": "inbound_auto_link_documents",
                },
            )
        return linked_count

    def _maybe_auto_classify_document(
        self,
        db: Session,
        *,
        inbound: InboundMessage,
        doc: OrderDocument,
    ) -> bool:
        if not settings.INBOUND_AUTO_CLASSIFY_DOCUMENTS:
            return False
        if inbound.client_id is None:
            return False
        if doc.doc_type_code:
            return False

        suggested_code = classify_document_type(
            filename=doc.filename_original,
            subject=inbound.subject,
            content_type=doc.mime,
        )
        if not suggested_code:
            return False

        doc.doc_type_code = suggested_code
        log_event_system(
            db,
            event_type="system.order_document.auto_classify_type",
            client_id=int(inbound.client_id),
            meta_dict={
                "order_id": inbound.order_id,
                "message_id": inbound.id,
                "order_document_id": doc.id,
                "filename": doc.filename_original,
                "doc_type_code": suggested_code,
                "reason": "filename_rules",
            },
        )
        return True

    @staticmethod
    def _clip(value: str | None, max_len: int = 200) -> str:
        text = (value or "").replace("\r", " ").replace("\n", " ").strip()
        if len(text) <= max_len:
            return text
        return text[: max_len - 3] + "..."

    def _log_skip(
        self,
        db: Session,
        *,
        uid: int,
        reason: str,
        msg: Message | None = None,
        extra: dict | None = None,
    ) -> None:
        message_id = self._clip(msg.get("Message-ID")) if msg else ""
        subject = self._clip(msg.get("Subject")) if msg else ""
        from_email = self._clip(msg.get("From")) if msg else ""
        to_email = self._clip(msg.get("To")) if msg else ""
        extra_dict = extra or {}

        line = (
            f"[imap-ingest] uid={uid} reason={reason}"
            f' msgid="{message_id}"'
            f' subject="{subject}"'
            f' from="{from_email}"'
            f' to="{to_email}"'
        )
        if extra_dict:
            extra_parts = [f"{k}={self._clip(str(v), 120)}" for k, v in extra_dict.items()]
            line = line + " " + " ".join(extra_parts)

        if settings.IMAP_INGEST_LOG_SKIPS:
            print(line)

        meta = {
            "uid": uid,
            "reason": reason,
            "message_id": message_id or None,
            "subject": subject or None,
            "from": from_email or None,
            "to": to_email or None,
            "mailbox": self.mailbox,
        }
        if extra_dict:
            meta["extra"] = extra_dict
        log_event_system(
            db,
            event_type="admin.imap.message_skipped",
            meta_dict=meta,
        )

    # ------------------------
    # IMAP low-level helpers
    # ------------------------

    def _connect(self) -> imaplib.IMAP4:
        host = self.host

        # timeout seconds (used by imaplib)
        timeout_seconds = self.timeout_seconds or int(os.getenv("IMAP_TIMEOUT_SECONDS", "45"))

        use_starttls = os.getenv("IMAP_USE_STARTTLS", "0").strip().lower() in ("1", "true", "yes", "on")

        if use_starttls:
            # STARTTLS always uses port 143
            imap = imaplib.IMAP4(host, 143, timeout=timeout_seconds)
            context = ssl.create_default_context()
            imap.starttls(ssl_context=context)
        else:
            # Implicit SSL always uses port 993
            imap = imaplib.IMAP4_SSL(host, 993, timeout=timeout_seconds)

        imap.login(self.username, self.password)
        imap.select(self.mailbox)
        return imap

    def _search_uids(self, imap: imaplib.IMAP4, since_uid: int | None) -> list[int]:
        maximum = 2**32 - 1
        if since_uid is not None and (type(since_uid) is not int or not 1 <= since_uid <= maximum):
            raise ImapIngestError("invalid_imap_uid_cursor")
        if since_uid == maximum:
            return []
        if since_uid is None:
            criteria = "ALL"
        else:
            # UID strictly greater than since_uid
            criteria = f"UID {since_uid + 1}:*"

        typ, data = imap.uid("SEARCH", None, criteria)
        if typ != "OK":
            raise ImapIngestError("IMAP UID SEARCH failed")

        if not isinstance(data, (list, tuple)) or len(data) != 1 or not isinstance(data[0], bytes):
            raise ImapIngestError("invalid_imap_uid_search_response")
        tokens = data[0].split(b" ")
        if data[0] == b"":
            return []
        values = set()
        for token in tokens:
            if not token or len(token) > 10 or not all(48 <= c <= 57 for c in token):
                raise ImapIngestError("invalid_imap_uid_search_response")
            value = int(token)
            if not 1 <= value <= maximum:
                raise ImapIngestError("invalid_imap_uid_search_response")
            # RFC 9051 sequence ranges reverse at the mailbox tail: 104:*
            # can return UID 103. The local cursor remains strictly exclusive.
            if since_uid is None or value > since_uid:
                values.add(value)
        return sorted(values)

    def _fetch_message(self, imap: imaplib.IMAP4, uid: int) -> bytes:
        from app.services.document_pipeline import MAX_MESSAGE_BYTES
        typ, data = imap.uid("FETCH", str(uid), f"(BODY.PEEK[]<0.{MAX_MESSAGE_BYTES + 1}>)")
        if typ != "OK" or not data or not data[0]:
            raise ImapIngestError(f"IMAP FETCH failed for UID={uid}")

        raw = data[0][1]
        if not isinstance(raw, bytes) or len(raw) > MAX_MESSAGE_BYTES:
            raise ImapIngestError("message_size_limit")
        return raw

    # ------------------------
    # MIME parsing
    # ------------------------

    def _iter_attachments(self, msg: Message) -> Iterable[Message]:
        for part in msg.walk():
            if part.is_multipart():
                continue
            filename = part.get_filename()
            if filename:
                yield part

    # ------------------------
    # Public API
    # ------------------------

    def ingest(
        self,
        *,
        db: Session,
        since_uid: int | None,
    ) -> dict[str, int | None]:
        """
        Ingest new messages from IMAP.
        Returns last processed UID (or None if nothing processed).
        """
        imap = None
        last_uid: int | None = None
        processed_count = 0
        uids_found = 0

        try:
            imap = self._connect()
            uids = self._search_uids(imap, since_uid)
            uids_found = len(uids)
            print(f"[imap-ingest] mailbox={self.mailbox} since_uid={since_uid} uids={len(uids)}")

            if not uids:
                print("[imap-ingest] no new messages")
                log_event_system(
                    db,
                    event_type="admin.imap.poll_ok",
                    meta_dict={"message": "no new messages"},
                )
                return {
                    "uids_found": 0,
                    "processed": 0,
                    "last_uid": None,
                }

            for uid in uids:
                try:
                    raw_bytes = self._fetch_message(imap, uid)
                except Exception as exc:
                    self._log_skip(
                        db,
                        uid=uid,
                        reason="skip_fetch_failed",
                        extra={"error": exc.__class__.__name__},
                    )
                    last_uid = uid
                    continue

                try:
                    msg = email.message_from_bytes(raw_bytes)
                except Exception as exc:
                    self._log_skip(
                        db,
                        uid=uid,
                        reason="skip_parse_error",
                        extra={"error": exc.__class__.__name__},
                    )
                    last_uid = uid
                    continue

                provider_message_id = self._provider_message_id(uid)

                # Validate the complete MIME attachment set before any message
                # row or audit can commit a partial oversized/unsupported mail.
                from app.services.document_pipeline import (MAX_ATTACHMENTS, MAX_FILE_BYTES,
                    MAX_MESSAGE_BYTES, ALLOWED_EXTENSIONS)
                if len(raw_bytes) > MAX_MESSAGE_BYTES:
                    raise ImapIngestError("message_size_limit")
                parts = list(self._iter_attachments(msg))
                if len(parts) > MAX_ATTACHMENTS:
                    raise ImapIngestError("attachment_count_limit")
                for part in parts:
                    filename = attachment_filename(part)
                    if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
                        raise ImapIngestError("unsupported_file_type")
                    payload = part.get_payload(decode=True) or b""
                    if not payload or len(payload) > MAX_FILE_BYTES:
                        raise ImapIngestError("file_size_limit")

                from app.services.imap_pipeline_recovery import provider_lock, ingest_message
                with provider_lock(db, provider_message_id):
                    changed = ingest_message(db, self, msg, raw_bytes, parts, provider_message_id)
                if not changed:
                    self._log_skip(db, uid=uid, reason="skip_duplicate_or_seen", msg=msg,
                                   extra={"provider_message_id": provider_message_id})
                    last_uid = uid
                    continue

                last_uid = uid
                processed_count += 1

            db.commit()

            log_event_system(
                db,
                event_type="admin.imap.poll_ok",
                meta_dict={"processed": processed_count, "last_uid": last_uid},
            )
            print(f"[imap-ingest] processed={processed_count} last_uid={last_uid}")

            return {
                "uids_found": uids_found,
                "processed": processed_count,
                "last_uid": last_uid,
            }

        except Exception as exc:
            db.rollback()
            log_event_system(
                db,
                event_type="admin.imap.poll_error",
                meta_dict={"error": str(exc)},
            )
            raise

        finally:
            if imap is not None:
                try:
                    imap.logout()
                except Exception:
                    pass

    @staticmethod
    def _parse_date(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return email.utils.parsedate_to_datetime(value)
        except Exception:
            return None
