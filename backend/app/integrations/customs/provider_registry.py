from __future__ import annotations

from app.domain.submissions.providers.avilda_provider import AvildaProvider
from app.integrations.customs.direct_emvartai_adapter import DirectEmVartaiAdapter


PROVIDERS = {
    "avilda": AvildaProvider,
    "avilda_gateway": AvildaProvider,
    "direct_emvartai": DirectEmVartaiAdapter,
}


def get_provider(provider_key: str = "avilda"):
    key = (provider_key or "avilda").strip().lower()
    provider_cls = PROVIDERS.get(key)
    if provider_cls is None:
        raise ValueError(f"Unsupported customs provider: {provider_key}")
    return provider_cls()
