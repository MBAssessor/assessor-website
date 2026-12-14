"""Read-only source-choice freshness, synthetic original and metadata drift."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import test_preparation_source_choices as fixtures
from app.domain.preparation.source_choices import apply_source_choices, inspect_source_choices
from app.domain.preparation.evidence import inspect_sources
from app.domain.preparation.service import inspect_preparation
from app.domain.preparation import clarifications
from app.domain.declarations import attachment_packager as packages
from app.models import DraftDocument, OrderDraft, InboundMessage


class ChoiceStatusTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.SourceChoiceTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.enterContext(patch.object(clarifications, "get_imap_storage_dir", lambda: self.fixture.root))

    def choose_currency(self):
        evidence = inspect_sources(1, 1)
        apply_source_choices(1, 1, self.helper.choices(evidence, {"currency"}),
                             evidence["evidence_fingerprint"], "Synthetic source reviewed")

    def currency(self):
        return next(item for item in inspect_source_choices(1, 1)["fields"] if item["field"] == "currency")

    def test_manual_summary_is_unreviewed_and_read_does_not_change_values(self):
        with self.fixture.sessions() as db:
            before = deepcopy(db.get(OrderDraft, 1).extracted_data)
        result = inspect_source_choices(1, 1)
        self.assertEqual(result["unreviewed_count"], 1)
        self.assertEqual(result["stale_count"], 0)
        self.assertFalse(result["changed"])
        with self.fixture.sessions() as db:
            self.assertEqual(before, db.get(OrderDraft, 1).extracted_data)

    def test_context_drift_reports_stale_but_retains_old_summary_and_can_reapply(self):
        self.choose_currency()
        self.assertEqual(self.currency()["state"], "current")
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.filename = "changed-synthetic-source.pdf"
            db.commit()
        current = self.currency()
        self.assertEqual(current["state"], "stale")
        self.assertIn("source_context_changed", current["issues"])
        self.assertEqual(current["value"], "EUR")
        self.assertIn("source_choices_require_review", inspect_preparation(1, 1)["blockers"])
        self.choose_currency()
        self.assertEqual(self.currency()["state"], "current")

    def test_manual_overwrite_and_lost_original_are_visible(self):
        self.choose_currency()
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data["summary"]["invoice"]["currency"] = "USD"
            draft.extracted_data = data
            db.commit()
            path = packages.get_imap_storage_dir() / db.get(DraftDocument, 1).storage_key
        self.assertIn("summary_value_changed", self.currency()["issues"])
        path.write_bytes(b"different synthetic bytes")
        self.assertIn("source_candidate_unavailable", self.currency()["issues"])

    def test_cross_client_read_is_denied(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            inspect_source_choices(1, 2)

    def test_missing_linked_message_is_visible_as_blocker_instead_of_failing_status(self):
        original = self.fixture.root / "original.eml"
        original.write_bytes(b"Content-Type: text/plain\n\nTemperature: +4 C\n")
        with self.fixture.sessions() as db:
            db.add(InboundMessage(id=21, provider="test", provider_message_id="status-original-21",
                from_email="synthetic@example.invalid", client_id=1, raw_storage_path=str(original), status="new"))
            db.get(OrderDraft, 1).inbound_message_id = 21
            db.commit()
        self.choose_currency()
        with self.fixture.sessions() as db:
            db.get(InboundMessage, 21).raw_storage_path = str(self.fixture.root / "missing.eml")
            db.commit()
        status = inspect_preparation(1, 1)
        self.assertIn("preparation_source_context_unavailable", status["blockers"])
        self.assertIn("source_choices_require_review", status["blockers"])
        self.assertEqual(status["source_choices"]["stale_count"], 1)
        self.assertTrue(original.exists())

    def test_invalid_old_journal_is_not_shown_as_current(self):
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data["summary"]["_source_choices"] = "invalid old metadata"
            draft.extracted_data = data
            db.commit()
        state = inspect_source_choices(1, 1)
        self.assertTrue(state["requires_review"])
        self.assertEqual(state["current_count"], 0)
        self.assertIn("source_choice_journal_invalid", state["issues"])

    def test_status_api_is_same_client_and_read_only(self):
        from test_preparation_api import client_for
        client, actor = client_for(self.fixture)
        with client:
            path = "/api/admin/order_drafts/1/preparation/source_choices"
            response = client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertFalse(response.json()["changed"])
            actor.id = 2
            self.assertEqual(client.get(path).status_code, 403)


if __name__ == "__main__":
    unittest.main()
