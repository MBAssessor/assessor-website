from __future__ import annotations

import io
from pathlib import Path
import zipfile

from app.services.declaration_storage import load_declaration
from app.services.submission_providers import ProviderError, get_provider
from app.services.submission_store import (
    SubmissionRecord,
    add_artifact,
    artifact_path,
    create_submission,
    get_submission,
    list_submissions,
    update_submission,
    write_artifact_text,
)
from app.services.xml_generate import generate_xml_from_data_json


class FileSubmissionProvider:
    provider_key = "file"

    def create_submission(
        self,
        *,
        order_id: int,
        payload: dict,
        idempotency_key: str | None,
        user_id: int,
    ) -> SubmissionRecord:
        provider = str(payload.get("provider") or self.provider_key)
        provider_config = dict(payload.get("provider_config") or {})
        submission_payload = dict(payload.get("payload") or {})
        return create_submission(
            order_id=order_id,
            provider=provider,
            provider_config=provider_config,
            payload=submission_payload,
            idempotency_key=idempotency_key,
            user_id=user_id,
        )

    def list_submissions(self, order_id: int) -> list[SubmissionRecord]:
        return list_submissions(order_id)

    def get_submission(self, submission_id: int) -> SubmissionRecord | None:
        return get_submission(submission_id)

    def generate_xml(self, submission_id: int) -> SubmissionRecord:
        submission = get_submission(submission_id)
        if not submission:
            raise ProviderError("submission_not_found")
        from app.services.exporter_gate import reject_unbound_export
        reject_unbound_export()

        stored = load_declaration(submission.order_id)
        if not stored:
            update_submission(
                submission_id,
                status="failed",
                error_code="missing_declaration_data",
                error_message="Declaration data not found",
            )
            raise ProviderError("missing_declaration_data")

        try:
            gen = generate_xml_from_data_json(message_type=stored.message_type, data_json=stored.data_json)
        except Exception as exc:
            update_submission(
                submission_id,
                status="failed",
                error_code="xml_generate_failed",
                error_message=str(exc),
            )
            raise ProviderError("xml_generate_failed")

        write_artifact_text(submission_id, "xml/IE513.xml", gen.xml_text)
        add_artifact(submission_id, "xml/IE513.xml")
        return update_submission(
            submission_id,
            status="xml_generated",
            error_code=None,
            error_message=None,
        )

    def export_bundle(self, submission_id: int) -> SubmissionRecord:
        submission = get_submission(submission_id)
        if not submission:
            raise ProviderError("submission_not_found")
        from app.services.exporter_gate import reject_unbound_export
        reject_unbound_export()

        submission = update_submission(
            submission_id,
            retry_count=(submission.retry_count or 0) + 1,
        )

        if "xml/IE513.xml" not in submission.artifacts:
            update_submission(
                submission_id,
                status="failed",
                error_code="missing_xml",
                error_message="XML artifact missing",
            )
            raise ProviderError("missing_xml")

        try:
            export_provider = get_provider(submission.provider, submission.provider_config)
        except ProviderError:
            update_submission(
                submission_id,
                status="failed",
                error_code="provider_config_invalid",
                error_message="Provider config invalid",
            )
            raise

        xml_path = artifact_path(submission_id, "xml/IE513.xml")
        bundle_rel = "bundle/IE513.xml"
        bundle_path = artifact_path(submission_id, bundle_rel)
        bundle_path.parent.mkdir(parents=True, exist_ok=True)
        bundle_path.write_bytes(xml_path.read_bytes())
        add_artifact(submission_id, bundle_rel)
        update_submission(submission_id, status="bundle_ready")

        try:
            export_provider.export_bundle(bundle_path.parent, submission_id)
        except ProviderError:
            update_submission(
                submission_id,
                status="failed",
                error_code="export_failed",
                error_message="Export failed",
            )
            raise

        return update_submission(
            submission_id,
            status="exported",
            error_code=None,
            error_message=None,
        )

    def get_artifact_path(self, submission_id: int, artifact: str) -> Path:
        return artifact_path(submission_id, artifact)

    def get_bundle_zip_stream(self, submission_id: int) -> tuple[io.BytesIO, str]:
        bundle_dir = artifact_path(submission_id, "bundle")
        if not bundle_dir.exists() or not bundle_dir.is_dir():
            raise ProviderError("bundle_not_found")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for path in bundle_dir.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(bundle_dir.parent)
                zf.write(path, rel.as_posix())
        buf.seek(0)
        return buf, f"submission_{submission_id}_bundle.zip"
