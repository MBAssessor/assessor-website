"""Explicit document worker CLI. Never started automatically by the web app."""
import argparse
import signal
import time

from sqlalchemy import text

from app.db.session import SessionLocal, engine
from app.core.config import settings
from app.services.document_pipeline import run_one
from app.services.document_scanner import configured_scanner
from app.workers.document_attachment_jobs import AttachmentJobBatch
from app.domain.document_register import automation_policy


# A bounded scheduler invocation shares the existing runtime; no new service.
SCHEDULER_LOCK = 726513029819955


def _reconcile_completed(limit=5):
    from app.services.imap_pipeline_recovery import reconcile_completed
    from app.services.imap_ingest import ImapIngestService
    return reconcile_completed(SessionLocal, ImapIngestService, limit=limit)


def _reconciliation_step(*, deadline, scheduler_locked=False):
    """Opted-in review tasks share this scheduler, never a new runtime service.

    Scheduled batches already hold SCHEDULER_LOCK. The continuous CLI acquires
    that same lock for this step so two entry points cannot race the scheduler.
    Individual claims still have row locks, tokens and bounded leases.
    """
    if not settings.D2_DOCUMENT_JOBS_ENABLED or not automation_policy.automatic_allowed('discrepancy_draft'):
        return False
    from app.domain.document_register import reconciliation_jobs
    if scheduler_locked:
        return reconciliation_jobs.run_one(deadline=deadline).get('worked') is True
    if engine.dialect.name != 'postgresql':
        raise ValueError('document_reconciliation_scheduler_requires_postgresql')
    with engine.connect() as lock:
        try:
            acquired = lock.execute(text('SELECT pg_try_advisory_lock(:key)'),
                                    {'key': SCHEDULER_LOCK}).scalar_one()
            lock.commit()
        except BaseException:
            lock.invalidate(); raise
        if acquired is not True:
            return False
        try:
            return reconciliation_jobs.run_one(deadline=deadline).get('worked') is True
        finally:
            try:
                released = lock.execute(text('SELECT pg_advisory_unlock(:key)'),
                                        {'key': SCHEDULER_LOCK}).scalar_one()
                lock.commit()
                if released is not True:
                    raise RuntimeError('document_reconciliation_scheduler_lock_lost')
            except BaseException:
                lock.invalidate(); raise


def _description_step(*, deadline, scheduler_locked=False):
    """Explicitly opted-in description jobs share the existing scheduler lock."""
    if (not settings.D2_DOCUMENT_JOBS_ENABLED or time.monotonic() >= deadline
            or not automation_policy.automatic_allowed('description_proposal')):
        return False
    from app.domain.document_register import descriptions
    if scheduler_locked:
        return descriptions.run_one(deadline=deadline).get('worked') is True
    if engine.dialect.name != 'postgresql':
        raise ValueError('document_description_scheduler_requires_postgresql')
    with engine.connect() as lock:
        try:
            acquired = lock.execute(text('SELECT pg_try_advisory_lock(:key)'), {'key': SCHEDULER_LOCK}).scalar_one()
            lock.commit()
        except BaseException:
            lock.invalidate(); raise
        if acquired is not True:
            return False
        try:
            return descriptions.run_one(deadline=deadline).get('worked') is True
        finally:
            try:
                released = lock.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': SCHEDULER_LOCK}).scalar_one()
                lock.commit()
                if released is not True:
                    raise RuntimeError('document_description_scheduler_lock_lost')
            except BaseException:
                lock.invalidate(); raise


def run_scheduled(*, batch_size=5, max_seconds=300, stop_requested=None):
    """Process a bounded batch under a PostgreSQL session advisory lock.

    The lock connection stays checked out until processing finishes. A competing
    invocation exits without claiming work. A time limit stops new claims, never
    interrupts a scan or publishes a partially processed document.
    """
    if type(batch_size) is not int or not 1 <= batch_size <= 20:
        raise ValueError("document_worker_batch_invalid")
    if type(max_seconds) is not int or not 1 <= max_seconds <= 300:
        raise ValueError("document_worker_duration_invalid")
    if engine.dialect.name != "postgresql":
        raise ValueError("document_worker_scheduler_requires_postgresql")
    def claim_window_open():
        return not (stop_requested is not None and stop_requested()) and time.monotonic() < deadline
    with engine.connect() as lock:
        try:
            acquired = lock.execute(text("SELECT pg_try_advisory_lock(:key)"),
                                    {"key": SCHEDULER_LOCK}).scalar_one()
            lock.commit()
        except BaseException:
            lock.invalidate()
            raise
        if acquired is not True:
            return 0
        try:
            from app.services.eori_automation import tick as eori_tick
            eori_tick(SessionLocal)
            _reconcile_completed(limit=batch_size)
            scanner = configured_scanner()
            deadline = time.monotonic() + max_seconds
            processed = 0
            from app.domain.document_register.descriptions import _worker_ready
            descriptions_ready = settings.D2_DOCUMENT_JOBS_ENABLED and _worker_ready()
            # Reserve one slot for the second model. With batch_size=1 the
            # description phase runs first; an empty queue yields to D2 below.
            if batch_size == 1 and descriptions_ready and claim_window_open():
                processed += int(_description_step(deadline=deadline, scheduler_locked=True))
            phase_limit = batch_size - int(bool(descriptions_ready and batch_size > 1))
            with AttachmentJobBatch(deadline=deadline) as d2:
                while processed < phase_limit and claim_window_open():
                    worked = False
                    if automation_policy.automatic_allowed('original_safety_ocr'):
                        with SessionLocal() as db:
                            worked = run_one(db, scanner)
                    _reconcile_completed(limit=batch_size)
                    processed += int(bool(worked))
                    copied = processed < phase_limit and claim_window_open() and d2.step(scanner)
                    processed += int(bool(copied))
                    reconciled = processed < phase_limit and claim_window_open() and _reconciliation_step(deadline=deadline, scheduler_locked=True)
                    processed += int(bool(reconciled))
                    if not worked and not copied and not reconciled:
                        break
            # Exiting AttachmentJobBatch stops model A before model B starts.
            # The outer PostgreSQL session lock remains held across both phases.
            while descriptions_ready and processed < batch_size and claim_window_open():
                if not _description_step(deadline=deadline, scheduler_locked=True):
                    break
                processed += 1
            return processed
        finally:
            # Explicitly release before returning this connection to the pool.
            try:
                released = lock.execute(text("SELECT pg_advisory_unlock(:key)"),
                                        {"key": SCHEDULER_LOCK}).scalar_one()
                lock.commit()
                if released is not True:
                    raise RuntimeError("document_worker_scheduler_lock_lost")
            except BaseException:
                # A failed unlock must not leak a session lock into the pool.
                lock.invalidate()
                raise


def main(once=False):
    stopping = False
    def stop(*_):
        nonlocal stopping
        stopping = True
    previous = {}
    try:
        # Finish the claimed document on ordinary shutdown, then take no more
        # work. Forced termination still uses the existing lease failure path.
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, stop)
        if settings.D2_DOCUMENT_JOBS_ENABLED:
            # Every enabled entry point shares the same session lock across
            # both model phases. A process-local semaphore is not sufficient.
            while not stopping:
                processed = run_scheduled(batch_size=1 if once else 5, max_seconds=300,
                                          stop_requested=lambda: stopping)
                if once:
                    return
                if not processed and not stopping:
                    time.sleep(2)
            return
        _reconcile_completed()
        scanner = configured_scanner()
        while not stopping:
            idle = False
            with AttachmentJobBatch() as d2:
                for _ in range(5):
                    if stopping:
                        break
                    worked = False
                    if automation_policy.automatic_allowed('original_safety_ocr'):
                        with SessionLocal() as db:
                            worked = run_one(db, scanner)
                    _reconcile_completed()
                    copied = not stopping and d2.step(scanner)
                    reconciled = not stopping and _reconciliation_step(deadline=d2.deadline)
                    if once or not worked and not copied and not reconciled:
                        idle = True
                        break
            # Never retain the D2 model while invoking the description role.
            described = not stopping and _description_step(deadline=d2.deadline)
            if once:
                return
            idle = idle and not described
            if idle and not stopping:
                time.sleep(2)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--scheduled", action="store_true")
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--max-seconds", type=int, default=300)
    args = parser.parse_args()
    if args.scheduled:
        run_scheduled(batch_size=args.batch_size, max_seconds=args.max_seconds)
    else:
        main(args.once)
