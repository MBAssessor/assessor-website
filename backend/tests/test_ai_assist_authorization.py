"""AI orchestration boundaries with synthetic providers and isolated DBs only.

Checked-source content validation has its own tests. Here the fake checked builder
retains the real actor/tenant/draft gate and binds synthetic mutable inputs.
"""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import event, select

import test_attachment_packages as fixtures
from app.domain.ai_assist import service
from app.domain.ai_assist.schemas import AiAssistContext, SuggestionResult
from app.domain.declarations import attachment_packager as packages
from app.models import DraftDocument, OrderDraft, Role, User
from app.models.audit_log import AuditLog
from app.api.v1.endpoints import ai_assist as api
from app.core.deps import get_current_user, get_db


class AiAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.enterContext(patch.object(service, "SessionLocal", self.fixture.sessions))
        self.enterContext(patch.object(service.settings, "AI_ASSIST_ENABLED", True))
        self.enterContext(patch.object(service.settings, "OPENAI_API_KEY", "synthetic-test-key"))
        from app.domain.ai_assist import checked_sources
        self.real_checked = checked_sources.build_checked_context_in_session
        self.enterContext(patch.object(checked_sources, "build_checked_context_in_session", self.checked))
        self.provider = self.enterContext(patch.object(service, "generate_suggestions_with_openai",
                                                       side_effect=self.suggestion))
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = {**draft.extracted_data,
                "summary": {"invoice": {"invoice_number": "KEEP", "total_amount": "1.00"},
                            "_warnings": ["keep_warning"], "_source_choices": {"currency": {"proof": "keep"}}},
                "_preparation_clarifications": {"revision": 1, "items": [
                    {"id": "synthetic-open-question", "status": "question_open",
                     "question": "Synthetic missing value?", "fields": ["currency"],
                     "source_fingerprint": "a" * 64}]},
                "_preparation_review_artifact": {"pointer": "keep"}}
            db.commit()

    @staticmethod
    def checked(db, *, draft_id, actor_user_id):
        draft, docs, client_id = packages._context(db, draft_id, actor_user_id)
        snapshot = {"data": draft.extracted_data, "client_id": client_id,
                    "docs": [{"id": d.id, "fields": d.extracted_fields, "status": d.status} for d in docs]}
        fp = packages._digest(snapshot)
        return AiAssistContext(draft_id, deepcopy(draft.extracted_data.get("summary", {})), [], [],
                               {"checked_sources_v1": {"context_fingerprint": fp}})

    @staticmethod
    def suggestion(context):
        return SuggestionResult(context.draft_id, {"invoice": {"total_amount": "2.00"}}, [], "Synthetic", [])

    def fingerprint(self):
        return service.build_ai_context(1, actor_user_id=1).meta["checked_sources_v1"]["context_fingerprint"]

    def state(self):
        with self.fixture.sessions() as db:
            return deepcopy(db.get(OrderDraft, 1).extracted_data), len(list(db.scalars(select(AuditLog))))

    def apply(self, **overrides):
        args = dict(actor_user_id=1, summary_patch={"invoice": {"total_amount": "2.00"}},
                    expected_context_fingerprint=self.fingerprint(), reviewed=True)
        args.update(overrides)
        return service.apply_ai_summary_patch(1, **args)

    def test_cross_tenant_read_and_apply_denied_before_provider_or_write(self):
        before = self.state()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            service.generate_checked_suggestions(1, actor_user_id=2)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.apply(actor_user_id=2)
        self.provider.assert_not_called()
        self.assertEqual(before, self.state())

    def test_inactive_wrong_role_and_non_draft_denied(self):
        with self.fixture.sessions() as db:
            db.get(User, 1).is_active = False
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            service.generate_checked_suggestions(1, actor_user_id=1)
        with self.fixture.sessions() as db:
            db.get(User, 1).is_active = True
            db.add(Role(id=3, name="client"))
            db.get(User, 1).role_id = 3
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            service.generate_checked_suggestions(1, actor_user_id=1)
        with self.fixture.sessions() as db:
            db.get(User, 1).role_id = 1
            db.get(OrderDraft, 1).status = "confirmed"
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            service.generate_checked_suggestions(1, actor_user_id=1)
        self.provider.assert_not_called()

    def test_disabled_and_no_key_never_reach_provider(self):
        before = self.state()
        with patch.object(service.settings, "AI_ASSIST_ENABLED", False):
            with self.assertRaisesRegex(service.AiAssistError, "ai_assist_not_enabled"):
                service.generate_checked_suggestions(1, actor_user_id=1)
            with self.assertRaisesRegex(service.AiAssistError, "ai_assist_not_enabled"):
                self.apply()
        with patch.object(service.settings, "OPENAI_API_KEY", ""):
            result = service.generate_checked_suggestions(1, actor_user_id=1)
        self.assertEqual(result["notes"], "ai_not_configured")
        self.assertEqual(result["suggested_summary_patch"], {})
        self.provider.assert_not_called()
        self.assertEqual(before, self.state())

    def test_real_checked_builder_and_orchestration_seam(self):
        from app.domain.ai_assist import checked_sources
        before = self.state()
        with patch.object(checked_sources, "build_checked_context_in_session", self.real_checked):
            result = service.generate_checked_suggestions(1, actor_user_id=1)
            context = self.provider.call_args.args[0]
            self.assertEqual(context.checked_sources_v1["context_fingerprint"],
                             result["context_fingerprint"])
            self.assertFalse(context.checked_sources_v1["ready_for_submission"])
            self.assertTrue(context.checked_sources_v1["requires_review"])
            self.assertTrue(self.apply(expected_context_fingerprint=result["context_fingerprint"])["changed"])
        self.assertEqual(self.state()[1], before[1] + 1)

    def test_generation_is_read_only_requires_review_and_rejects_source_drift(self):
        before = self.state()
        result = service.generate_checked_suggestions(1, actor_user_id=1)
        self.assertTrue(result["requires_review"])
        self.assertFalse(result["ready_for_submission"] or result["handoff_available"])
        self.assertEqual(result["context_fingerprint"], self.fingerprint())
        self.assertEqual(before, self.state())
        def changed(context):
            with self.fixture.sessions() as db:
                db.get(DraftDocument, 1).extracted_fields = {"changed_source": "synthetic"}
                db.commit()
            return self.suggestion(context)
        self.provider.side_effect = changed
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, "ai_context_stale"):
            service.generate_checked_suggestions(1, actor_user_id=1)
        self.assertEqual(self.state(), before)  # Source change is outside draft/audit.

    def test_generation_summary_drift_and_provider_identity_or_patch_rejected(self):
        def changed(context):
            with self.fixture.sessions() as db:
                draft = db.get(OrderDraft, 1)
                draft.extracted_data = {**draft.extracted_data, "summary": {"invoice": {"total_amount": "3.00"}}}
                db.commit()
            return self.suggestion(context)
        self.provider.side_effect = changed
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, "ai_context_stale"):
            service.generate_checked_suggestions(1, actor_user_id=1)
        before = self.state()
        for result in (SuggestionResult(2, {}, [], "", []),
                       SuggestionResult(1, {"invoice": {"currency": {"bad": "nested"}}}, [], "", []),
                       SuggestionResult(1, {}, [{"doc_code": "INVENTED"}], "", [])):
            self.provider.side_effect = None
            self.provider.return_value = result
            with self.assertRaises(service.AiAssistError):
                service.generate_checked_suggestions(1, actor_user_id=1)
        self.assertEqual(before, self.state())

    def test_apply_stale_summary_and_source_are_rejected_without_writes(self):
        old = self.fingerprint()
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = {**draft.extracted_data, "summary": {"invoice": {"total_amount": "4.00"}}}
            db.commit()
        before = self.state()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, "ai_context_stale"):
            self.apply(expected_context_fingerprint=old)
        self.assertEqual(before, self.state())
        old = self.fingerprint()
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).extracted_fields = {"synthetic_revision": 2}
            db.commit()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, "ai_context_stale"):
            self.apply(expected_context_fingerprint=old)
        self.assertEqual(before, self.state())

    def test_apply_merges_selected_scalars_preserves_proof_and_questions(self):
        before, audits = self.state()
        old = self.fingerprint()
        result = self.apply(expected_context_fingerprint=old)
        self.assertTrue(result["changed"] and result["requires_review"])
        self.assertFalse(result["ready_for_submission"] or result["handoff_available"])
        after, count = self.state()
        expected = deepcopy(before)
        expected["summary"]["invoice"]["total_amount"] = "2.00"
        self.assertEqual(after, expected)
        self.assertEqual(count, audits + 1)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.apply(expected_context_fingerprint=old)
        self.assertEqual(self.state(), (after, count))
        self.assertFalse(self.apply()["changed"])  # Current explicit identical patch is a no-op.
        self.assertEqual(self.state(), (after, count))

    def test_null_means_no_suggestion_never_clear(self):
        before = self.state()
        self.assertFalse(self.apply(summary_patch={"invoice": {"invoice_number": None}})["changed"])
        self.assertEqual(before, self.state())

    def test_malformed_values_and_non_explicit_review_never_write(self):
        before = self.state()
        for value in [False, 1, 1.0, "true", None]:
            with self.assertRaises(service.AiAssistError):
                self.apply(reviewed=value)
        for patch_value in ({"invoice": {"total_amount": True}}, {"invoice": {"total_amount": 3}},
                            {"invoice": {"total_amount": "NaN"}}, {"invoice": {"total_amount": "1e2"}},
                            {"invoice": {"total_amount": "-1"}}, {"invoice": {"total_amount": "1.001"}},
                            {"invoice": {"currency": "eur"}}, {"invoice": {"invoice_date": "2026-02-30"}},
                            {"packing": {"package_count": "1.5"}}, {"invoice": {"invoice_number": "x" * 301}},
                            {"invoice": {"invoice_number": "a\nvalue"}}, {"invoice": {"invoice_number": {"x": 1}}},
                            {"_warnings": []}, {"invoice": {"_source_choices": {}}}, {"ready_for_submission": True}):
            with self.subTest(patch=patch_value):
                with self.assertRaises(service.AiAssistError):
                    self.apply(summary_patch=patch_value)
        self.assertEqual(before, self.state())

    def test_real_audit_insert_failure_rolls_back_business_and_retry_is_safe(self):
        before = self.state()
        fingerprint = self.fingerprint()
        def fail_audit(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("INSERT INTO AUDIT_LOG"):
                raise RuntimeError("synthetic audit insertion failure")
        event.listen(self.fixture.engine, "before_cursor_execute", fail_audit)
        try:
            with self.assertRaisesRegex(RuntimeError, "synthetic audit"):
                self.apply(expected_context_fingerprint=fingerprint)
        finally:
            event.remove(self.fixture.engine, "before_cursor_execute", fail_audit)
        self.assertEqual(before, self.state())
        self.assertEqual(self.fingerprint(), fingerprint)
        self.assertTrue(self.apply(expected_context_fingerprint=fingerprint)["changed"])
        self.assertEqual(self.state()[1], before[1] + 1)

    def test_dto_requires_current_fingerprint_and_strict_review(self):
        value = {"apply": {"summary_patch": {}}, "expected_context_fingerprint": "a" * 64, "reviewed": True}
        self.assertTrue(api.ApplyAiSuggestionsIn.model_validate(value).reviewed)
        for reviewed in [False, 1, 1.0, "true", None]:
            with self.assertRaises(ValidationError):
                api.ApplyAiSuggestionsIn.model_validate({**value, "reviewed": reviewed})
        for missing in ["reviewed", "expected_context_fingerprint"]:
            with self.assertRaises(ValidationError):
                api.ApplyAiSuggestionsIn.model_validate({k: v for k, v in value.items() if k != missing})

    @unittest.skipIf(os.name == "nt", "HTTP TestClient runs in isolated WSL")
    def test_http_actor_tenant_scope_disabled_and_explicit_apply(self):
        app = FastAPI()
        app.include_router(api.router)
        actor = [2]
        def user():
            with self.fixture.sessions() as db:
                row = db.get(User, actor[0])
                _ = row.role
                db.expunge(row)
                return row
        def database():
            with self.fixture.sessions() as db:
                yield db
        app.dependency_overrides[get_current_user] = user
        app.dependency_overrides[get_db] = database
        before = self.state()
        with TestClient(app) as client:
            endpoint = "/admin/order_drafts/1"
            self.assertEqual(client.post(endpoint + "/ai_suggestions", json={}).status_code, 404)
            self.provider.assert_not_called()
            actor[0] = 1
            with patch.object(service.settings, "AI_ASSIST_ENABLED", False):
                self.assertEqual(client.post(endpoint + "/ai_suggestions", json={}).status_code, 404)
            response = client.post(endpoint + "/ai_suggestions", json={})
            self.assertEqual(response.status_code, 200, response.text)
            fp = response.json()["context_fingerprint"]
            value = {"apply": {"summary_patch": {"invoice": {"total_amount": "2.00"}}},
                     "expected_context_fingerprint": fp, "reviewed": True}
            actor[0] = 2
            self.assertEqual(client.post(endpoint + "/apply_ai_suggestions", json=value).status_code, 404)
            actor[0] = 1
            self.assertEqual(client.post(endpoint + "/apply_ai_suggestions", json={**value, "reviewed": 1}).status_code, 422)
            applied = client.post(endpoint + "/apply_ai_suggestions", json=value)
            self.assertEqual(applied.status_code, 200, applied.text)
            self.assertFalse(applied.json()["ready_for_submission"])
            self.assertEqual(client.post(endpoint + "/apply_ai_suggestions", json=value).status_code, 409)
        self.assertEqual(self.state()[1], before[1] + 2)  # Request audit and atomic Apply audit.


if __name__ == "__main__":
    unittest.main()
