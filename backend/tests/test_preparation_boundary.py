"""Preparation boundary tests reuse synthetic fixtures, never delivery adapters."""
import ast
from pathlib import Path
import unittest

import test_attachment_packages as fixtures
from app.domain.preparation.service import inspect_preparation
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft


class PreparationBoundaryTests(unittest.TestCase):
    def setUp(self):
        # Reuse setup only; do not inherit/rerun all attachment test methods.
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_initial_state_has_no_submission_authority_and_does_not_write(self):
        with self.fixture.sessions() as db:
            before = db.get(OrderDraft, 1).extracted_data.copy()
        result = inspect_preparation(1, 1)
        self.assertEqual(result["state"], "review_required")
        self.assertFalse(result["ready_for_submission"])
        self.assertFalse(result["handoff"]["available"])
        self.assertFalse(result["permissions"]["submit"])
        with self.fixture.sessions() as db:
            self.assertEqual(before, db.get(OrderDraft, 1).extracted_data)

    def test_approved_attachments_do_not_claim_complete_declaration(self):
        state, _, _ = self.fixture.prepare()
        packages.approve_attachment_package(1, 1, state["fingerprint"])
        result = inspect_preparation(1, 1)
        self.assertEqual(result["attachments"]["state"], "approved")
        self.assertEqual(result["state"], "declaration_review_required")
        self.assertEqual(result["blockers"], ["declaration_review_artifact_required"])
        self.assertFalse(result["ready_for_submission"])

    def test_changed_inputs_revoke_readiness_without_deleting_approved_package(self):
        state, _, path = self.fixture.prepare()
        packages.approve_attachment_package(1, 1, state["fingerprint"])
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = dict(draft.extracted_data, summary={"changed": True})
            db.commit()
        result = inspect_preparation(1, 1)
        self.assertEqual(result["attachments"]["state"], "stale")
        self.assertIn("attachment_plan_stale", result["blockers"])
        self.assertTrue(path.exists())

    def test_cross_client_status_is_denied(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            inspect_preparation(1, 2)

    def test_boundary_has_no_delivery_imports(self):
        folder = Path(__file__).parents[1] / "app/domain/preparation"
        for file in folder.glob("*.py"):
            tree = ast.parse(file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [n.name for n in node.names]
                    self.assertFalse(any(any(part in m.lower() for part in ("submission", "transport", "bap", "signing")) for m in modules))


if __name__ == "__main__":
    unittest.main()
