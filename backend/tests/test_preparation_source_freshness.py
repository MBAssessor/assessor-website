"""Initial-save source reproducibility, using only synthetic preparation data."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

from sqlalchemy import select, text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.form_preflight import inspect_saved_form_preflight
from app.domain.preparation.form_source import validate_form_source
from app.domain.preparation.source_freshness import inspect_initial_source_freshness_in_session
from app.models import OrderDraft
from app.models.document_ingest import DocumentIngest
import test_preparation_form_save as scalar_fixtures
import test_preparation_goods_proposal as goods_fixtures


class ScalarSourceFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.helper = scalar_fixtures.PreparationFormSaveTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        with self.fixture.sessions() as db:
            self.record_id = self.helper.save(db)["id"]

    def preflight(self, actor=1):
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            return inspect_saved_form_preflight(1, actor, self.record_id)

    def new_version(self, change):
        with self.fixture.sessions() as db:
            row = db.execute(text("SELECT version_no,dataset_json FROM record_datasets WHERE "
                                  "record_id=:rid ORDER BY version_no DESC LIMIT 1"),
                             {"rid": self.record_id}).mappings().one()
            data = json.loads(row["dataset_json"])
            change(data)
            encoded = json.dumps(data, ensure_ascii=False, sort_keys=True)
            db.execute(text("INSERT INTO record_datasets(record_id,version_no,dataset_json,"
                            "dataset_sha256,status) VALUES(:rid,:ver,:data,:sha,'draft')"),
                       {"rid": self.record_id, "ver": row["version_no"] + 1,
                        "data": encoded, "sha": hashlib.sha256(encoded.encode()).hexdigest()})
            db.commit()

    def test_scalar_sources_current_without_writes(self):
        with self.fixture.sessions() as db:
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
        report = self.preflight()
        state = report["initial_source_freshness"]
        self.assertEqual((state["scope"], state["state"], state["scalar_matches"],
                          state["goods_matches"], state["lineage_retained"]),
                         ("initial_save_sources_only", "current", True, None, True))
        self.assertNotIn("initial_sources_require_review", report["blockers"])
        with self.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
        self.assertEqual(before, after)

    def test_source_change_changes_fingerprint_and_marks_stale(self):
        first = self.preflight()
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            changed = deepcopy(draft.extracted_data)
            changed["synthetic_source_context_change"] = "new"
            draft.extracted_data = changed
            db.commit()
        second = self.preflight()
        self.assertEqual(second["initial_source_freshness"]["state"], "stale")
        self.assertFalse(second["initial_source_freshness"]["scalar_matches"])
        self.assertIn("initial_sources_require_review", second["blockers"])
        self.assertNotEqual(first["fingerprint"], second["fingerprint"])

    def test_manual_latest_form_edit_does_not_rewrite_initial_scope(self):
        def change(data):
            next(c for c in data["metadata"]["declaration_template"]["children"]
                 if c["tag"] == "totalAmountInvoiced")["text"] = "999.00"
        self.new_version(change)
        report = self.preflight()
        self.assertEqual(report["version_no"], 2)
        self.assertEqual(report["initial_source_freshness"]["state"], "current")
        self.assertEqual(report["initial_source_freshness"]["scope"], "initial_save_sources_only")

    def test_changed_latest_lineage_is_invalid_not_current(self):
        self.new_version(lambda data: data["metadata"]["preparation_source_v1"].update(
            evidence_fingerprint="0" * 64))
        state = self.preflight()["initial_source_freshness"]
        self.assertEqual((state["state"], state["lineage_retained"]), ("invalid", False))

    def test_foreign_actor_rejected_before_source_report(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.preflight(actor=2)


class GoodsSourceFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.helper = goods_fixtures.GoodsProposalTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        evidence, ids = self.helper.selection()
        proposal = self.helper.build(evidence, ids)
        reference = self.helper.reference(evidence, ids, proposal)
        with self.fixture.sessions() as db:
            source = validate_form_source(db, 1, 1, "ex-ie515-3.10",
                                          proposal["declaration"], reference)
        self.source = {**source, "origin_record_id": 9, "origin_version_no": 1}

    def inspect(self, source=None, latest=None):
        origin = {"metadata": {"preparation_source_v1": source or self.source}}
        current = {"metadata": {"preparation_source_v1": latest or source or self.source}}
        with self.fixture.sessions() as db:
            return inspect_initial_source_freshness_in_session(
                db, db.get(OrderDraft, 1), 1, 9, origin, current)

    def test_goods_sources_current_with_selected_candidate_ids(self):
        state = self.inspect()
        self.assertEqual((state["state"], state["scalar_matches"], state["goods_matches"]),
                         ("current", True, True))
        self.assertEqual(state["current_line_evidence_fingerprint"],
                         self.source["line_evidence_fingerprint"])

    def test_line_artifact_only_change_detected_while_scalar_stays_current(self):
        self.helper.helper.mutate_artifact(lambda artifact:
            artifact["structured_rows"][1]["cells"][0].update(text="Changed synthetic goods"))
        state = self.inspect()
        self.assertEqual((state["state"], state["scalar_matches"], state["goods_matches"]),
                         ("stale", True, False))
        self.assertNotEqual(state["current_line_evidence_fingerprint"],
                            self.source["line_evidence_fingerprint"])

    def test_missing_artifact_unavailable(self):
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.work_status = "FAILED"
            db.commit()
        state = self.inspect()
        self.assertEqual(state["state"], "unavailable")
        self.assertIn("initial_goods_artifact_unavailable", state["reasons"])

    def test_malformed_selected_goods_proof_invalid(self):
        broken = deepcopy(self.source)
        broken["goods_candidate_ids"] = ["0" * 64]
        state = self.inspect(source=broken)
        self.assertEqual(state["state"], "invalid")

    def test_unhashable_field_and_goods_state_fail_closed(self):
        for edit in (lambda source: source["applied_fields"].append({"field": []}),
                     lambda source: source["applied_goods"][0].update(state={})):
            with self.subTest(edit=edit):
                broken = deepcopy(self.source)
                edit(broken)
                self.assertEqual(self.inspect(source=broken)["state"], "invalid")


if __name__ == "__main__":
    unittest.main()
