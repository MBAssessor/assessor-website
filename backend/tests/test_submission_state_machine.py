from __future__ import annotations

import unittest

from app.domain.submissions.state_machine import (
    SubmissionStateMachineError,
    can_transition,
    compute_backoff_seconds,
    next_status_for_attempt,
    validate_transition,
)


class TestSubmissionStateMachine(unittest.TestCase):
    def test_queued_to_sending_to_submitted_success(self) -> None:
        self.assertTrue(can_transition("queued", "sending"))
        validate_transition("queued", "sending")
        to_status, retry_after = next_status_for_attempt(
            current_status="sending",
            provider_ok=True,
            retry_count=0,
            max_retries=5,
        )
        self.assertEqual(to_status, "submitted")
        self.assertIsNone(retry_after)

    def test_failed_attempt_goes_back_to_queued_with_backoff(self) -> None:
        to_status, retry_after = next_status_for_attempt(
            current_status="sending",
            provider_ok=False,
            retry_count=1,
            max_retries=5,
        )
        self.assertEqual(to_status, "queued")
        self.assertEqual(retry_after, compute_backoff_seconds(retry_count=1))

    def test_retry_exhausted_goes_failed(self) -> None:
        to_status, retry_after = next_status_for_attempt(
            current_status="sending",
            provider_ok=False,
            retry_count=5,
            max_retries=5,
        )
        self.assertEqual(to_status, "failed")
        self.assertIsNone(retry_after)

    def test_invalid_transition_raises(self) -> None:
        with self.assertRaises(SubmissionStateMachineError) as ctx:
            validate_transition("accepted", "sending")
        self.assertEqual(ctx.exception.code, "invalid_transition")

    def test_attempt_requires_sending_status(self) -> None:
        with self.assertRaises(SubmissionStateMachineError) as ctx:
            next_status_for_attempt(
                current_status="queued",
                provider_ok=True,
                retry_count=0,
                max_retries=5,
            )
        self.assertEqual(ctx.exception.code, "attempt_requires_sending")


if __name__ == "__main__":
    unittest.main()

