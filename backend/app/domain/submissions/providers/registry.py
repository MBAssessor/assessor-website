from __future__ import annotations

from app.domain.submissions.providers.base import SubmissionProvider
from app.domain.submissions.providers.file_provider import FileSubmissionProvider
from app.domain.submissions.providers.imdas_provider import ImdasEmVartaiProvider
from app.em_vartai_direct_provider import EmVartaiDirectProvider


def get_provider(provider_key: str = "file") -> SubmissionProvider | ImdasEmVartaiProvider | EmVartaiDirectProvider:
    key = (provider_key or "file").strip().lower()
    if key == "file":
        return FileSubmissionProvider()
    if key == "imdas":
        return ImdasEmVartaiProvider()
    if key == "em_vartai_direct":
        return EmVartaiDirectProvider()
    raise ValueError(f"Unsupported provider_key: {provider_key}")
