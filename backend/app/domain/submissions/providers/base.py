from __future__ import annotations

import io
from pathlib import Path
from typing import Protocol

from app.services.submission_store import SubmissionRecord


class SubmissionProvider(Protocol):
    def create_submission(
        self,
        *,
        order_id: int,
        payload: dict,
        idempotency_key: str | None,
        user_id: int,
    ) -> SubmissionRecord: ...

    def list_submissions(self, order_id: int) -> list[SubmissionRecord]: ...

    def get_submission(self, submission_id: int) -> SubmissionRecord | None: ...

    def generate_xml(self, submission_id: int) -> SubmissionRecord: ...

    def export_bundle(self, submission_id: int) -> SubmissionRecord: ...

    def get_artifact_path(self, submission_id: int, artifact: str) -> Path: ...

    def get_bundle_zip_stream(self, submission_id: int) -> tuple[io.BytesIO, str]: ...
