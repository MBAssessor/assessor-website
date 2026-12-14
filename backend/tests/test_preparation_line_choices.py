"""Human notation journal integration over synthetic verified invoice cells."""

from copy import deepcopy
import os
import threading
import unittest
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import DBAPIError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.invoice_lines import inspect_invoice_lines
from app.domain.preparation.line_choices import (
    LEDGER_KEY, LineChoicesIn, inspect_line_choices, record_line_choices,
)
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest
from app.models.audit_log import AuditLog

import test_preparation_invoice_lines as invoice_fixtures


class LineChoiceTests(TestCase):
    def setUp(self):
        helper = invoice_fixtures.fixtures.SourceChoiceTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        self.fixture = helper.fixture
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.filename = "synthetic-invoice.xlsx"
            doc.doc_code = "INV"
            job = db.scalar(select(DocumentIngest))
            job.extraction = {"method": "xlsx_cells", "text": "Synthetic unchanged text",
                              "structured_rows": invoice_fixtures.rows(), "structured_rows_limited": False}
            db.commit()

    def request(self):
        lines = inspect_invoice_lines(1, 1)
        candidate = lines["candidates"][0]
        observation = next(item for item in candidate["value_proposals"]["numeric_observations"]
                           if item["field"] == "quantity")
        return {"request_id": str(uuid4()), "expected_revision": 0,
                "expected_line_evidence_fingerprint": lines["line_evidence_fingerprint"],
                "selections": [{"candidate_id": candidate["candidate_id"],
                                "observation_id": observation["id"],
                                "notation": "decimal_comma", "reason": "Original invoice notation reviewed"}],
                "reviewed_values": True}

    def test_append_replay_exact_source_and_unrelated_data(self):
        request = self.request()
        with self.fixture.sessions() as db:
            original = deepcopy(db.get(OrderDraft, 1).extracted_data)
            audit_before = db.scalar(select(func.count()).select_from(AuditLog))
        first = record_line_choices(1, 1, **request)
        self.assertTrue(first["changed"])
        self.assertEqual(first["revision"], 1)
        choice = first["entries"][0]["receipt"]["choices"][0]
        self.assertEqual((choice["raw_value"], choice["decimal_value"], choice["notation"]),
                         ("1,25", "1.25", "decimal_comma"))
        self.assertEqual(choice["source"]["original_sha256"],
                         inspect_invoice_lines(1, 1)["candidates"][0]["source"]["original_sha256"])
        self.assertEqual(choice["reason"], request["selections"][0]["reason"])
        replay = record_line_choices(1, 1, **request)
        self.assertTrue(replay["idempotent"])
        self.assertFalse(replay["changed"])
        self.assertEqual(replay["revision"], 1)
        with self.fixture.sessions() as db:
            after = deepcopy(db.get(OrderDraft, 1).extracted_data)
            audit_after = db.scalar(select(func.count()).select_from(AuditLog))
        self.assertEqual({k: v for k, v in after.items() if k != LEDGER_KEY}, original)
        self.assertEqual(len(after[LEDGER_KEY]["entries"]), 1)
        self.assertEqual(audit_after, audit_before + 1)
        self.assertFalse(first["ready_for_submission"] or first["handoff_available"])

    def test_append_second_explicit_choice_increments_revision(self):
        first = self.request()
        record_line_choices(1, 1, **first)
        second = self.request()
        second["expected_revision"] = 1
        result = record_line_choices(1, 1, **second)
        self.assertEqual(result["revision"], 2)
        self.assertEqual([entry["state"] for entry in result["entries"]], ["current", "current"])
        self.assertEqual(result["entries"][0]["receipt"]["request_id"], first["request_id"])

    def test_uuid_revision_source_drift_and_corrupt_journal(self):
        request = self.request()
        record_line_choices(1, 1, **request)
        reused = deepcopy(request)
        reused["selections"][0]["reason"] = "Different decision"
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            record_line_choices(1, 1, **reused)
        revised = self.request()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            record_line_choices(1, 1, **revised)
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            artifact = deepcopy(job.extraction)
            artifact["structured_rows"][1]["cells"][0]["text"] = "Changed synthetic goods"
            job.extraction = artifact
            db.commit()
        report = inspect_line_choices(1, 1)
        self.assertEqual(report["entries"][0]["state"], "stale")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            record_line_choices(1, 1, **request)
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data[LEDGER_KEY]["entries"][0]["choices"][0]["decimal_value"] = "wrong"
            draft.extracted_data = data
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            inspect_line_choices(1, 1)

    def test_tenant_and_invalid_option_and_other_source(self):
        request = self.request()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            record_line_choices(1, 2, **request)
        wrong = deepcopy(request)
        wrong["selections"][0]["notation"] = "decimal_dot"
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            record_line_choices(1, 1, **wrong)
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).doc_code = "OTHER"
            db.commit()
        other = self.request()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            record_line_choices(1, 1, **other)

    def test_formula_and_legacy_cache_offer_no_recordable_option(self):
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            artifact = deepcopy(job.extraction)
            artifact["structured_rows"][1]["cells"][1].update(text="", kind="formula_unresolved")
            job.extraction = artifact
            db.commit()
        lines = inspect_invoice_lines(1, 1)
        candidate = lines["candidates"][0]
        observation = next(item for item in candidate["value_proposals"]["numeric_observations"]
                           if item["field"] == "quantity")
        self.assertEqual(observation["options"], [])
        request = {"request_id": str(uuid4()), "expected_revision": 0,
                   "expected_line_evidence_fingerprint": lines["line_evidence_fingerprint"],
                   "selections": [{"candidate_id": candidate["candidate_id"],
                                   "observation_id": observation["id"],
                                   "notation": "integer_exact", "reason": "Reviewed source formula"}],
                   "reviewed_values": True}
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            record_line_choices(1, 1, **request)
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).filename = "synthetic-invoice.xls"
            job = db.scalar(select(DocumentIngest))
            artifact = deepcopy(job.extraction)
            artifact["method"] = "xls_cells"
            artifact["structured_rows"][1]["cells"][1]["text"] = "1,25"
            for row in artifact["structured_rows"]:
                row["source"]["kind"] = "xls"
                for cell in row["cells"]:
                    cell.pop("coordinate")
                    cell["kind"] = "cached_or_literal"
            job.extraction = artifact
            db.commit()
        lines = inspect_invoice_lines(1, 1)
        candidate = lines["candidates"][0]
        observation = next(item for item in candidate["value_proposals"]["numeric_observations"]
                           if item["field"] == "line_amount")
        self.assertEqual(observation["options"], [])
        request["expected_line_evidence_fingerprint"] = lines["line_evidence_fingerprint"]
        request["selections"][0].update(candidate_id=candidate["candidate_id"],
                                        observation_id=observation["id"], notation="decimal_dot")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            record_line_choices(1, 1, **request)

    def test_strict_payload(self):
        request = self.request()
        for key, value in (("expected_revision", True), ("reviewed_values", 1),
                           ("reviewed_values", False), ("selections", (request["selections"][0],))):
            with self.subTest(key=key, value=value):
                invalid = deepcopy(request)
                invalid[key] = value
                with self.assertRaises(ValidationError):
                    LineChoicesIn.model_validate(invalid)
        for reason in ("x", "bad\nline", "bad\ud800text"):
            invalid = deepcopy(request)
            invalid["selections"][0]["reason"] = reason
            with self.assertRaises(ValidationError):
                LineChoicesIn.model_validate(invalid)
        invalid = deepcopy(request)
        invalid["surprise"] = 1
        with self.assertRaises(ValidationError):
            LineChoicesIn.model_validate(invalid)

    def test_real_sql_failure_rolls_back_then_retry(self):
        request = self.request()
        def failed_audit(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("INSERT INTO AUDIT_LOG"):
                raise RuntimeError("synthetic audit insertion failure")
        event.listen(self.fixture.engine, "before_cursor_execute", failed_audit)
        try:
            with self.assertRaisesRegex(RuntimeError, "synthetic audit insertion"):
                record_line_choices(1, 1, **request)
        finally:
            event.remove(self.fixture.engine, "before_cursor_execute", failed_audit)
        self.assertEqual(inspect_line_choices(1, 1)["revision"], 0)
        result = record_line_choices(1, 1, **request)
        self.assertEqual(result["revision"], 1)
        self.assertFalse(result["idempotent"])

    def test_final_inspection_refreshes_cached_document_fields_and_new_documents(self):
        from app.domain.preparation import line_choices
        for mutation in ("rename", "addition"):
            with self.subTest(mutation=mutation):
                request = self.request()
                real = line_choices.invoice_lines.inspect_invoice_lines_in_session
                called = [False]
                def drift(db, draft, docs, client_id):
                    result = real(db, draft, docs, client_id)
                    if not called[0]:
                        called[0] = True
                        if mutation == "rename":
                            with self.fixture.sessions() as other:
                                other.get(DraftDocument, 1).filename = "changed-source-name.xlsx"
                                other.commit()
                        else:
                            # A separate PG connection cannot add a child while
                            # this transaction holds its parent's FOR UPDATE.
                            # Add in this transaction to test refreshing the
                            # retained doc list without defeating that FK lock.
                            original = docs[0]
                            db.add(DraftDocument(id=2, draft_id=1, doc_code="OTHER",
                                filename="new.pdf", mime_type=original.mime_type,
                                size_bytes=original.size_bytes, sha256=original.sha256,
                                storage_key=original.storage_key, status="needs_review",
                                extracted_fields={}))
                            db.flush()
                    return result
                with patch.object(line_choices.invoice_lines, "inspect_invoice_lines_in_session", side_effect=drift):
                    with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, "line_choices_evidence_stale"):
                        record_line_choices(1, 1, **request)
                self.assertEqual(inspect_line_choices(1, 1)["revision"], 0)

    def test_replay_rechecks_document_context_before_returning(self):
        from app.domain.preparation import line_choices
        request = self.request(); record_line_choices(1, 1, **request)
        real = line_choices.invoice_lines.inspect_invoice_lines_in_session
        calls = [0]
        def drift(db, draft, docs, client_id):
            result = real(db, draft, docs, client_id); calls[0] += 1
            if calls[0] == 1:
                with self.fixture.sessions() as other:
                    other.get(DraftDocument, 1).filename = "changed-on-replay.xlsx"; other.commit()
            return result
        with patch.object(line_choices.invoice_lines, "inspect_invoice_lines_in_session", side_effect=drift):
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, "line_choices_evidence_stale"):
                record_line_choices(1, 1, **request)
        self.assertEqual(inspect_line_choices(1, 1)["revision"], 1)

    @unittest.skipUnless(os.environ.get("DOCUMENT_PIPELINE_TEST_PG_DSN"), "private PostgreSQL row-lock test")
    def test_two_concurrent_choices_cannot_overwrite_the_same_revision(self):
        request = self.request()
        second_request = {**request, "request_id": str(uuid4())}
        barrier = threading.Barrier(2)
        results, conflicts, errors = [], [], []
        def run(payload):
            try:
                barrier.wait(timeout=5)
                results.append(record_line_choices(1, 1, **payload))
            except packages.DeclarationAttachmentConflictError as exc:
                conflicts.append(str(exc))
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=run, args=(payload,)) for payload in (request, second_request)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(20)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        if errors: raise errors[0]
        self.assertEqual(len(results), 1)
        self.assertEqual(conflicts, ["line_choices_revision_changed"])
        report = inspect_line_choices(1, 1)
        self.assertEqual(report["revision"], 1)
        self.assertEqual(len(report["entries"]), 1)
