from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class Tradlog2Match:
    mrn: str | None
    lrn: str | None
    file_path: Path
    filename: str
    sha256: str


_MRN_RE = re.compile(r"\b[A-Z0-9]{18}\b")  # MRN is usually 18 chars (basic guard)


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def file_contains_text(path: Path, needle: str, max_bytes: int = 2_000_000) -> bool:
    """
    Fast substring search in file content.
    Reads up to max_bytes to avoid huge files blocking.
    """
    if not needle:
        return False
    n = needle.encode("utf-8", errors="ignore")
    with path.open("rb") as f:
        data = f.read(max_bytes)
    return n in data


def _is_ie599_filename(name: str) -> bool:
    # Most reliable is filename hint; keep it permissive.
    upper = name.upper()
    return "IE599" in upper


def _contains_mrn_filename(name: str, mrn: str) -> bool:
    return mrn.upper() in name.upper()


def _safe_iterdir(path: Path) -> list[Path]:
    try:
        return list(path.iterdir())
    except FileNotFoundError:
        return []
    except PermissionError:
        return []


def extract_lrn_mrn_from_xml(path: Path, max_bytes: int = 2_000_000) -> tuple[str | None, str | None]:
    try:
        raw = path.read_bytes()[:max_bytes].decode("utf-8", errors="ignore")
    except Exception:
        return None, None
    lrn_match = re.search(r"<\s*lrn\s*>([^<]+)<\s*/\s*lrn\s*>", raw, flags=re.IGNORECASE)
    mrn_match = re.search(r"<\s*mrn\s*>([^<]+)<\s*/\s*mrn\s*>", raw, flags=re.IGNORECASE)
    lrn = lrn_match.group(1).strip() if lrn_match else None
    mrn = mrn_match.group(1).strip() if mrn_match else None
    return lrn, mrn


def find_ie599_for_mrn(
    tradlog2_root: str,
    mrn: str,
    yymmdd: Optional[str] = None,
    limit: int = 50,
) -> list[Tradlog2Match]:
    """
    tradlog2_root example:
      \\\\SERVER-AS\\Avilda\\Muitine.Server\\sqlserver\\storage\\TRADLOG2
    If yymmdd is provided, searches only that date folder; else searches all subfolders (top-level only).
    """
    root = Path(tradlog2_root)

    candidates_dirs: list[Path] = []
    if yymmdd:
        candidates_dirs.append(root / yymmdd)
    else:
        # Search top-level folders (usually YYMMDD)
        candidates_dirs = [p for p in _safe_iterdir(root) if p.is_dir()]

    matches: list[Tradlog2Match] = []
    for d in candidates_dirs:
        for f in _safe_iterdir(d):
            if not f.is_file():
                continue
            if len(matches) >= limit:
                return matches
            name = f.name
            if not _is_ie599_filename(name):
                continue
            # MRN is not reliably in filename in TRADLOG2; check content quickly.
            if not file_contains_text(f, mrn):
                continue

            matches.append(
                Tradlog2Match(
                    mrn=mrn,
                    lrn=None,
                    file_path=f,
                    filename=name,
                    sha256=sha256_file(f),
                )
            )

    return matches


def find_ie599_for_lrn(
    tradlog2_root: str,
    lrn: str,
    yymmdd: Optional[str] = None,
    limit: int = 50,
) -> list[Tradlog2Match]:
    root = Path(tradlog2_root)

    candidates_dirs: list[Path] = []
    if yymmdd:
        candidates_dirs.append(root / yymmdd)
    else:
        candidates_dirs = [p for p in _safe_iterdir(root) if p.is_dir()]

    matches: list[Tradlog2Match] = []
    for d in candidates_dirs:
        for f in _safe_iterdir(d):
            if not f.is_file():
                continue
            if len(matches) >= limit:
                return matches
            name = f.name
            if not _is_ie599_filename(name):
                continue
            if not file_contains_text(f, lrn):
                continue
            _, derived_mrn = extract_lrn_mrn_from_xml(f)
            matches.append(
                Tradlog2Match(
                    mrn=derived_mrn,
                    lrn=lrn,
                    file_path=f,
                    filename=name,
                    sha256=sha256_file(f),
                )
            )

    return matches


def get_tradlog2_root_default() -> str:
    # Default for Windows dev; override by env var in config if needed.
    return os.getenv(
        "TRADLOG2_ROOT",
        r"\\SERVER-AS\Avilda\Muitine.Server\sqlserver\storage\TRADLOG2",
    )
