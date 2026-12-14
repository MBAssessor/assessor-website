from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.services.tradlog2_reader import sha256_file, file_contains_text  # reuse helpers


@dataclass(frozen=True)
class Arch01SummaryMatch:
    mrn: str
    file_path: Path
    filename: str
    sha256: str


def get_arch01summary_root_default() -> str:
    return os.getenv(
        "ARCH01SUMMARY_ROOT",
        r"\\SERVER-AS\Avilda\Muitine.Server\sqlserver\storage\ARCH_01SUMMARY",
    )


def find_validate_for_mrn(
    arch01_root: str,
    mrn: str,
    yymmdd: str,
    limit: int = 50,
    fallback_all: bool = False,
) -> list[Arch01SummaryMatch]:
    """
    Finds *.validate.xml in:
      \\...\\ARCH_01SUMMARY\\YYMMDD\\
    and filters by MRN presence in file content.
    """
    root = Path(arch01_root) / yymmdd
    if not root.exists():
        return []

    matches: list[Arch01SummaryMatch] = []
    for f in root.iterdir():
        if len(matches) >= limit:
            break
        if not f.is_file():
            continue
        name = f.name
        if not name.endswith(".validate.xml"):
            continue

        # validate.xml files are tiny; content search is safe and fast
        if not file_contains_text(f, mrn, max_bytes=500_000):
            continue

        matches.append(
            Arch01SummaryMatch(
                mrn=mrn,
                file_path=f,
                filename=name,
                sha256=sha256_file(f),
            )
        )

    if matches or not fallback_all:
        return matches

    # Fallback: attach all validate.xml for the given date (MVP-safe when folder is small)
    all_matches: list[Arch01SummaryMatch] = []
    for f in root.iterdir():
        if len(all_matches) >= limit:
            break
        if not f.is_file():
            continue
        name = f.name
        if not name.endswith(".validate.xml"):
            continue
        all_matches.append(
            Arch01SummaryMatch(
                mrn=mrn,
                file_path=f,
                filename=name,
                sha256=sha256_file(f),
            )
        )
    return all_matches
