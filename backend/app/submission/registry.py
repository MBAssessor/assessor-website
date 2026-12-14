from __future__ import annotations

from app.core.config import settings
from app.submission.providers.em_vartai_provider import EmVartaiProvider
from app.submission.providers.base import SubmissionProvider
from app.submission.providers.null_provider import NullProvider


def get_provider() -> SubmissionProvider:
    key = (settings.SUBMISSION_PROVIDER or "null").strip().lower()
    if key == "null":
        return NullProvider()
    if key == "em_vartai":
        return EmVartaiProvider()
    return NullProvider()
