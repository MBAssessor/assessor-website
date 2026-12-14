from __future__ import annotations

from datetime import datetime, timezone
import unittest
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.submission_attempts import (
    apply_remote_poll_result,
    attach_lrn,
    attach_mrn,
    create_avilda_attempt,
    ensure_lrn,
    generate_auto_lrn,
    list_attempts,
)


class TestSubmissionAttempts(unittest.TestCase):
    def test_list_attempts_empty_returns_list(self) -> None:
        data = {}
        self.assertEqual(list_attempts(data), [])

    def test_attach_lrn_updates_state(self) -> None:
        data = {"meta": {}}
        created = create_avilda_attempt(data, sha256="abc123")
        updated = attach_lrn(
            data,
            attempt_id=created["attempt_id"],
            lrn="26L3033176425109849",
            date_hint="2026-02-18",
        )
        self.assertEqual(updated["status"], "lrn_attached")
        self.assertEqual(updated["lrn"], "26L3033176425109849")
        self.assertEqual(updated["date_hint"], "2026-02-18")

    def test_poll_remote_by_lrn_derives_mrn(self) -> None:
        data = {"meta": {}}
        created = create_avilda_attempt(data, sha256="abc123")
        attach_lrn(data, attempt_id=created["attempt_id"], lrn="26L3033176425109849")
        attach_mrn(data, attempt_id=created["attempt_id"], mrn="26LTVA1000046631B0")
        updated = apply_remote_poll_result(
            data,
            attempt_id=created["attempt_id"],
            validation_found=True,
            validation_ok=True,
            errors_count=0,
            tradlog2_found=True,
        )
        self.assertEqual(updated["status"], "validated_remote_ok")
        self.assertEqual(updated["mrn"], "26LTVA1000046631B0")

    def test_poll_remote_requires_lrn_or_mrn(self) -> None:
        data = {"meta": {}}
        created = create_avilda_attempt(data, sha256="abc123")
        updated = apply_remote_poll_result(
            data,
            attempt_id=created["attempt_id"],
            validation_found=False,
            validation_ok=None,
            errors_count=0,
            tradlog2_found=False,
        )
        # Without identifiers and without validation result we keep initial compatibility state.
        self.assertEqual(updated["status"], "submitted_pending_mrn")

    def test_attach_mrn_updates_attempt_state(self) -> None:
        data = {"meta": {}}
        created = create_avilda_attempt(data, sha256="abc123")
        updated = attach_mrn(
            data,
            attempt_id=created["attempt_id"],
            mrn="26LTVA1000046631B0",
            date_hint="2026-02-18",
        )
        self.assertEqual(updated["status"], "mrn_attached")
        self.assertEqual(updated["mrn"], "26LTVA1000046631B0")
        self.assertEqual(updated["date_hint"], "2026-02-18")

    def test_poll_result_sets_validated_ok(self) -> None:
        data = {"meta": {}}
        created = create_avilda_attempt(data, sha256="abc123")
        attach_mrn(data, attempt_id=created["attempt_id"], mrn="26LTVA1000046631B0")
        updated = apply_remote_poll_result(
            data,
            attempt_id=created["attempt_id"],
            validation_found=True,
            validation_ok=True,
            errors_count=0,
            tradlog2_found=True,
        )
        self.assertEqual(updated["status"], "validated_remote_ok")
        self.assertIsNotNone(updated["last_poll_at"])
        self.assertEqual(updated["last_poll_result"]["validation_found"], True)

    def test_attach_mrn_empty_raises(self) -> None:
        data = {"meta": {}}
        created = create_avilda_attempt(data, sha256="abc123")
        with self.assertRaises(ValueError):
            attach_mrn(data, attempt_id=created["attempt_id"], mrn="  ")

    def test_attach_lrn_empty_raises(self) -> None:
        data = {"meta": {}}
        created = create_avilda_attempt(data, sha256="abc123")
        with self.assertRaises(ValueError):
            attach_lrn(data, attempt_id=created["attempt_id"], lrn="  ")

    def test_generate_auto_lrn_increments_sequence(self) -> None:
        data = {"meta": {}}
        first = generate_auto_lrn(
            data,
            now=datetime(2026, 2, 18, tzinfo=timezone.utc),
            existing_lrns=set(),
        )
        second = generate_auto_lrn(
            data,
            now=datetime(2026, 2, 18, tzinfo=timezone.utc),
            existing_lrns=set(),
        )
        self.assertNotEqual(first["lrn"], second["lrn"])
        self.assertEqual(first["seq"], 1)
        self.assertEqual(second["seq"], 2)
        self.assertEqual(data["meta"]["lrn_next_seq"]["next"], 3)

    def test_generate_auto_lrn_resets_on_new_year(self) -> None:
        data = {"meta": {}}
        first = generate_auto_lrn(
            data,
            now=datetime(2026, 12, 31, tzinfo=timezone.utc),
            existing_lrns=set(),
        )
        second = generate_auto_lrn(
            data,
            now=datetime(2027, 1, 1, tzinfo=timezone.utc),
            existing_lrns=set(),
        )
        self.assertEqual(first["yy"], "26")
        self.assertEqual(second["yy"], "27")
        self.assertEqual(second["seq"], 1)

    def test_ensure_lrn_keeps_existing_value(self) -> None:
        data = {"meta": {}}
        kept = ensure_lrn(
            data,
            current_lrn="26L3033176429000123",
            now=datetime(2026, 2, 18, tzinfo=timezone.utc),
        )
        self.assertEqual(kept["lrn"], "26L3033176429000123")
        self.assertEqual(kept["generated"], False)
        self.assertNotIn("lrn_next_seq", data.get("meta", {}))


if __name__ == "__main__":
    unittest.main()
