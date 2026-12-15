from pathlib import Path
import argparse
import os
import traceback

try:
    from dotenv import load_dotenv
    # backend/.env
    dotenv_path = Path(__file__).resolve().parents[2] / ".env"
    if dotenv_path.exists():
        load_dotenv(dotenv_path=dotenv_path)
        # Backward/alias compatibility: allow IMAP_USER as IMAP_USERNAME
        if not os.getenv("IMAP_USERNAME") and os.getenv("IMAP_USER"):
            os.environ["IMAP_USERNAME"] = os.getenv("IMAP_USER")
except Exception as e:
    print(f"[imap_poller] dotenv load skipped: {e}")

import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

# Ensure FK-referenced tables are registered in SQLAlchemy metadata in CLI context
# (FastAPI imports many models implicitly; CLI does not).
try:
    import importlib

    for mod in (
        "app.models.client",
        "app.models.order",
        "app.models.order_document",
        "app.models.order_documents",
    ):
        try:
            importlib.import_module(mod)
        except Exception:
            # Different repos may name modules slightly differently; ignore if not present.
            pass
except Exception:
    pass

from app.db.session import SessionLocal
from app.models.imap_mailbox import ImapMailbox
from app.services.imap_ingest import ImapIngestService
from app.services.audit import log_event_system
from app.services.ops_runtime import set_worker_heartbeat


def get_or_create_mailbox(db: Session, *, host: str, port: int, username: str, mailbox: str) -> ImapMailbox:
    row = (
        db.query(ImapMailbox)
        .filter(
            ImapMailbox.host == host,
            ImapMailbox.port == port,
            ImapMailbox.username == username,
            ImapMailbox.mailbox == mailbox,
        )
        .first()
    )

    if row:
        return row

    created = ImapMailbox(
        host=host,
        port=port,
        username=username,
        mailbox=mailbox,
        last_uid=None,
        is_enabled=1,
    )
    db.add(created)
    db.commit()
    db.refresh(created)

    log_event_system(
        db,
        event_type="admin.imap.mailbox_created",
        meta_dict={
            "host": host,
            "port": port,
            "username": username,
            "mailbox": mailbox,
        },
    )

    return created


def run_one_mailbox(
    *,
    db: Session,
    mb: ImapMailbox,
    password: str,
    use_starttls: bool,
    timeout_seconds: int,
    storage_root: Path,
    debug: bool,
) -> None:
    host = mb.host
    username = mb.username
    mailbox = mb.mailbox
    since_uid = mb.last_uid

    t0 = time.monotonic()

    print(f"[imap-poller] mailbox_id={mb.id} started for {username}@{host} mailbox={mailbox}")
    print(f"[imap-poller] mailbox_id={mb.id} last_uid before ingest: {since_uid}")

    try:
        ingest = ImapIngestService(
            host=host,
            port=mb.port,
            username=username,
            password=password,
            mailbox=mailbox,
            storage_root=storage_root,
            use_ssl=not use_starttls,
            use_starttls=use_starttls,
            timeout_seconds=timeout_seconds,
            mailbox_id=mb.id,
        )
        stats = ingest.ingest(db=db, since_uid=since_uid)
        duration_ms = int((time.monotonic() - t0) * 1000)

        last_uid_after = stats.get("last_uid")
        # The ingest lease commits each UID atomically with its receipt. A
        # stale poller object must not lower a cursor after that lease ends.
        mb.last_sync_at = datetime.now(timezone.utc)
        db.commit()

        log_event_system(
            db,
            event_type="imap_poller.run",
            meta_dict={
                "mailbox_id": mb.id,
                "host": host,
                "username": username,
                "mailbox": mailbox,
                "since_uid": since_uid,
                "uids_found": stats.get("uids_found"),
                "messages_processed": stats.get("processed"),
                "last_uid_after": last_uid_after,
                "duration_ms": duration_ms,
            },
        )
    except Exception as exc:
        db.rollback()
        duration_ms = int((time.monotonic() - t0) * 1000)
        err_msg = str(exc)[:300]

        print(f"[imap-poller] mailbox_id={mb.id} ERROR: {err_msg}")
        if debug:
            print(traceback.format_exc())

        log_event_system(
            db,
            event_type="admin.imap.poll_error",
            meta_dict={"error": str(exc), "mailbox_id": mb.id},
        )
        log_event_system(
            db,
            event_type="imap_poller.error",
            meta_dict={
                "mailbox_id": mb.id,
                "host": host,
                "username": username,
                "mailbox": mailbox,
                "since_uid": since_uid,
                "error_type": exc.__class__.__name__,
                "error_message": err_msg,
                "duration_ms": duration_ms,
            },
        )


def main(once: bool = False, sleep_seconds: int = 30) -> None:
    # ------------------------
    # ENV configuration
    # ------------------------
    from app.core.config import Settings, get_imap_storage_dir

    # Global app settings (DB, etc.) — NO kwargs here!
    _settings = Settings()

    # IMAP settings — read from env directly (dotenv already loaded)
    use_starttls = os.getenv("IMAP_USE_STARTTLS", "").strip() in ("1", "true", "TRUE", "yes", "YES")
    timeout_seconds = int(os.getenv("IMAP_TIMEOUT_SECONDS", "5"))
    debug = os.getenv("IMAP_POLLER_DEBUG", "0").strip().lower() in ("1", "true", "yes", "on")
    password = os.getenv("IMAP_PASSWORD")
    storage_root = get_imap_storage_dir(_settings)

    if not password:
        raise RuntimeError("IMAP_PASSWORD must be set")

    storage_root.mkdir(parents=True, exist_ok=True)
    print(f"[imap-poller] storage_root={storage_root}")
    set_worker_heartbeat(
        "imap_poller",
        status="starting",
        details={"once": once, "sleep_seconds": sleep_seconds},
    )

    next_correspondence_check = time.monotonic()
    while True:
        set_worker_heartbeat("imap_poller", status="running")
        with SessionLocal() as db:
            mailboxes = (
                db.query(ImapMailbox)
                .filter(ImapMailbox.is_enabled == 1)
                .order_by(ImapMailbox.id.asc())
                .all()
            )
            set_worker_heartbeat(
                "imap_poller",
                status="running",
                details={"enabled_mailboxes": len(mailboxes)},
            )
            for mb in mailboxes:
                if not mb.is_enabled:
                    log_event_system(
                        db,
                        event_type="admin.imap.poll_skipped",
                        meta_dict={"reason": "mailbox disabled", "mailbox_id": mb.id},
                    )
                    continue

                run_one_mailbox(
                    db=db,
                    mb=mb,
                    password=password,
                    use_starttls=use_starttls,
                    timeout_seconds=timeout_seconds,
                    storage_root=storage_root,
                    debug=debug,
                )
        if _settings.CORRESPONDENCE_MONITOR_ENABLED and time.monotonic() >= next_correspondence_check:
            next_correspondence_check = time.monotonic() + 300
            try:
                from app.domain.preparation.correspondence_waiting import monitor_tick
                from app.domain.preparation.correspondence_dispatch import dispatch_tick, reconcile_tick
                reconcile_tick(SessionLocal)
                dispatch_tick(SessionLocal)
                result = monitor_tick(SessionLocal)
                print(f"[imap-poller] correspondence_monitor={result['state']} interval_seconds=300")
            except Exception as exc:
                # No credentials, message bodies, or destinations in this log.
                print(f"[imap-poller] correspondence_monitor_error={type(exc).__name__}")
        set_worker_heartbeat("imap_poller", status="idle")

        if once:
            set_worker_heartbeat("imap_poller", status="stopped", details={"once": True})
            break

        time.sleep(sleep_seconds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="IMAP poller")
    parser.add_argument("--once", action="store_true", help="Run single poll cycle and exit")
    parser.add_argument(
        "--sleep-seconds",
        type=int,
        default=int(os.getenv("IMAP_POLL_INTERVAL_SECONDS", "30")),
    )
    args = parser.parse_args()

    main(once=args.once, sleep_seconds=args.sleep_seconds)
