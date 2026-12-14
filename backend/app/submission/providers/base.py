from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.models.declaration import Declaration


@dataclass
class SubmissionResult:
    provider: str
    mode: str
    ok: bool
    external_reference: str | None = None
    message: str = ""
    error_code: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


class SubmissionProvider(Protocol):
    def submit(self, declaration: Declaration, *, dry_run: bool) -> SubmissionResult:
        ...
