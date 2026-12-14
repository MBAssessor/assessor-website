from __future__ import annotations

from app.models.declaration import Declaration
from app.submission.providers.base import SubmissionResult


class NullProvider:
    name = "null"

    def submit(self, declaration: Declaration, *, dry_run: bool) -> SubmissionResult:
        _ = declaration
        if dry_run:
            return SubmissionResult(
                provider=self.name,
                mode="dry_run",
                ok=True,
                message="Dry-run: no transport executed",
            )
        return SubmissionResult(
            provider=self.name,
            mode="real",
            ok=False,
            message="Transport not configured",
        )
