from __future__ import annotations

import os
from pathlib import Path

from app.services.imdas_classifiers import CLASSIFIER_MAP, CLASSIFIERS_DIR, download_classifier


def _get_url(env_key: str) -> str | None:
    val = os.environ.get(env_key)
    return val.strip() if val else None


def main() -> int:
    urls = {
        "countries": _get_url("IMDAS_COUNTRIES_URL"),
        "currencies": _get_url("IMDAS_CURRENCIES_URL"),
    }

    missing = [k for k, v in urls.items() if not v]
    if missing:
        print("Missing URLs for:", ", ".join(missing))
        print("Set env vars: IMDAS_COUNTRIES_URL, IMDAS_CURRENCIES_URL")
        return 2

    for name, url in urls.items():
        cfg = CLASSIFIER_MAP[name]
        dest = CLASSIFIERS_DIR / cfg["filename"]
        download_classifier(url, dest)
        print(f"OK: saved {dest}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
