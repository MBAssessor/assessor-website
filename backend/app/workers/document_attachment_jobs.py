"""Optional D2 batch inside the existing worker; no service or web startup hook."""
from contextlib import ExitStack, contextmanager
import time

from sqlalchemy import text
from app.core.config import settings
from app.db.session import engine

LOCK_ID = 726513029819956


@contextmanager
def _lock():
    if engine.dialect.name != 'postgresql':
        raise ValueError('document_attachment_worker_requires_postgresql')
    with engine.connect() as connection:
        try:
            acquired = connection.execute(text('SELECT pg_try_advisory_lock(:key)'), {'key': LOCK_ID}).scalar_one()
            connection.commit()
        except BaseException:
            connection.invalidate(); raise
        if acquired is not True:
            yield False
            return
        try:
            yield True
        finally:
            try:
                released = connection.execute(text('SELECT pg_advisory_unlock(:key)'), {'key': LOCK_ID}).scalar_one()
                connection.commit()
                if released is not True:
                    raise RuntimeError('document_attachment_worker_lock_lost')
            except BaseException:
                connection.invalidate(); raise


class AttachmentJobBatch:
    """Retain one lock/model per bounded batch; model starts only after a claim.

    ExitStack stops the model BEFORE releasing the database advisory lock.
    Missing or invalid local-model configuration never invokes another provider.
    The task worker can still prepare a clearly marked technical review copy.
    """
    def __init__(self, *, deadline=None):
        self.deadline = deadline if deadline is not None else time.monotonic() + 300
        self.stack = ExitStack()
        self.acquired = None
        self.model_attempted, self.adapter = False, None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return self.stack.__exit__(*args)

    def _ensure_model(self):
        if not self.model_attempted:
            from app.domain.document_register.local_ai_runtime import configured_local_model
            self.adapter = self.stack.enter_context(configured_local_model())
            self.model_attempted = True
        if self.adapter is None:
            raise ValueError('document_local_model_unavailable')
        return self.adapter

    @property
    def identity(self):
        return self._ensure_model().identity

    def step(self, scanner):
        from app.domain.document_register import automation_policy
        if not (automation_policy.automatic_allowed('attachment_proposal')
                and automation_policy.automatic_allowed('technical_copy_generation')):
            return False
        if not settings.D2_DOCUMENT_JOBS_ENABLED or time.monotonic() >= self.deadline:
            return False
        if self.acquired is None:
            self.acquired = self.stack.enter_context(_lock())
        if not self.acquired or time.monotonic() >= self.deadline:
            return False
        from app.domain.document_register import attachment_jobs
        # A lazy callable exposes identity after acquiring the model. Task code
        # may use its explicit identity property, but cannot authorize sending.
        from app.domain.document_register.model_queue import shared_model_slot
        from app.domain.document_register.local_ai_runtime import LocalRuntimeBusyError
        try:
            # Reserve BEFORE claiming a technical-copy job. A busy DI-B must
            # leave DI-A work queued, not consume its claim or mark it blocked.
            with shared_model_slot():
                return attachment_jobs.run_one(ai_adapter=self, scanner=scanner).get('worked') is True
        except LocalRuntimeBusyError:
            return False

    def __call__(self, context):
        return self._ensure_model()(context)
