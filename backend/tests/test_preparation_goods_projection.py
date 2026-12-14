"""Synthetic initial goods projection into a linked EX Records draft."""
import hashlib
import json
import os
import threading
import unittest
from copy import deepcopy
from unittest.mock import patch

from sqlalchemy import text
from fastapi import HTTPException

from app.api.v1.endpoints import record_templates as forms
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.form_preflight import inspect_saved_form_preflight
from app.domain.preparation.goods_projection import synchronize_initial_goods
from app.models import User
import test_preparation_form_save as fixtures


class PreparationGoodsProjectionTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormSaveTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        with self.fixture.sessions() as db:
            self.record_id = self.helper.save(db)["id"]
        self.make_canonical()

    def latest(self):
        with self.fixture.sessions() as db:
            row = db.execute(text("SELECT id,version_no,dataset_json,dataset_sha256 FROM record_datasets "
                                  "WHERE record_id=:rid ORDER BY version_no DESC LIMIT 1"),
                             {"rid": self.record_id}).mappings().one()
            return dict(row), json.loads(row["dataset_json"])

    def new_version(self, change, base=None):
        row, latest_data = self.latest()
        data = deepcopy(base) if base is not None else latest_data
        change(data)
        encoded = json.dumps(data, ensure_ascii=False, sort_keys=True)
        with self.fixture.sessions() as db:
            db.execute(text("INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,"
                            "status) VALUES(:rid,:version,:data,:sha,'draft')"),
                       {"rid": self.record_id, "version": row["version_no"] + 1,
                        "data": encoded, "sha": hashlib.sha256(encoded.encode()).hexdigest()})
            db.commit()

    @staticmethod
    def goods_node(data):
        shipment = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
        return next(c for c in shipment["children"] if c["tag"] == "GoodsItem")

    def make_canonical(self):
        def change(data):
            item = self.goods_node(data)
            for tag, value in (("goodsItemNumber", "1"), ("descriptionOfGoods", "Widget")):
                next(c for c in item["children"] if c["tag"] == tag)["text"] = value
            code = next(c for c in item["children"] if c["tag"] == "CommodityCode")
            next(c for c in code["children"] if c["tag"] == "harmonisedSystemSubheadingCode")["text"] = "123456"
            next(c for c in code["children"] if c["tag"] == "combinedNomenclatureCode")["text"] = "78"
        self.new_version(change)

    def preflight(self):
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            return inspect_saved_form_preflight(1, 1, self.record_id)

    def write(self, report=None, **overrides):
        report = report or self.preflight()
        payload = {"expected_dataset_id": report["dataset_id"],
                   "expected_dataset_sha256": report["dataset_sha256"],
                   "expected_preflight_fingerprint": report["fingerprint"],
                   "reviewed_projection": True, "reason": "Verified exact goods fields"}
        payload.update(overrides)
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            return synchronize_initial_goods(1, 1, self.record_id, **payload)

    def test_new_projection_persists_XML_outcome_for_exact_dataset(self):
        saved=self.write()
        with self.fixture.sessions() as db:
            artifact=db.execute(text('SELECT dataset_id,record_id,dataset_version,status FROM record_dataset_xml_artifacts WHERE dataset_id=:id'),{'id':saved['dataset_id']}).mappings().one()
        self.assertEqual((artifact['record_id'],artifact['dataset_version']),(self.record_id,saved['version_no']))
        self.assertEqual(saved['xml_artifact']['status'],artifact['status'])
        self.assertFalse(saved['ready_for_submission'])

    def test_unexpected_XML_store_failure_rolls_back_new_projection(self):
        before=self.latest()
        with patch('app.domain.preparation.goods_projection.persist_for_save',side_effect=RuntimeError('synthetic XML persistence failure')):
            with self.assertRaises(RuntimeError):self.write()
        self.assertEqual(self.latest(),before)

    def test_creates_exact_new_version_and_preserves_origin_and_other_fields(self):
        before, source = self.latest()
        with self.fixture.sessions() as db:
            origin = db.execute(text("SELECT dataset_json FROM record_datasets WHERE record_id=:rid "
                                     "AND version_no=1"), {"rid": self.record_id}).scalar_one()
            lrn = db.execute(text("SELECT lrn FROM records WHERE id=:rid"), {"rid": self.record_id}).scalar_one()
        report = self.preflight()
        self.assertEqual((report["projection_state"], report["can_synchronize_goods"]), ("missing", True))
        result = self.write(report)
        after, data = self.latest()
        self.assertEqual((result["dataset_id"], result["version_no"]), (after["id"], 3))
        self.assertEqual(data["goods_items"], [{"line_no": 1, "commodity_code": "12345678",
                                                  "description": "Widget"}])
        self.assertEqual(source["metadata"]["declaration_template"], data["metadata"]["declaration_template"])
        self.assertEqual(source["metadata"]["preparation_source_v1"], data["metadata"]["preparation_source_v1"])
        self.assertTrue(data["metadata"]["template_review_required"])
        self.assertEqual(data["metadata"]["preparation_goods_projection_v1"]["source_dataset_id"], before["id"])
        self.assertFalse(result["ready_for_submission"] or result["handoff_available"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT dataset_json FROM record_datasets WHERE record_id=:rid "
                                             "AND version_no=1"), {"rid": self.record_id}).scalar_one(), origin)
            self.assertEqual(db.execute(text("SELECT lrn FROM records WHERE id=:rid"),
                                        {"rid": self.record_id}).scalar_one(), lrn)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(), 1)
        self.assertEqual(self.preflight()["projection_state"], "current")

    def test_rejects_incomplete_duplicate_and_existing_goods(self):
        _, baseline = self.latest()
        cases = [
            lambda data: next(c for c in self.goods_node(data)["children"] if c["tag"] == "descriptionOfGoods").update(text=" "),
            lambda data: next(c for c in next(c for c in self.goods_node(data)["children"] if c["tag"] == "CommodityCode")["children"] if c["tag"] == "combinedNomenclatureCode").update(text=""),
            lambda data: next(c for c in self.goods_node(data)["children"] if c["tag"] == "goodsItemNumber").update(text="100000"),
            lambda data: next(c for c in data["metadata"]["declaration_template"]["children"] if c["tag"] == "GoodsShipment")["children"].append(deepcopy(self.goods_node(data))),
            lambda data: next(c for c in data["metadata"]["declaration_template"]["children"] if c["tag"] == "GoodsShipment").update(children=[]),
            lambda data: data["goods_items"].append({"line_no": 9, "commodity_code": "00000000", "description": "manual"}),
        ]
        for index, change in enumerate(cases):
            with self.subTest(change=index):
                self.new_version(change, baseline)
                report = self.preflight()
                self.assertFalse(report["can_synchronize_goods"])
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    self.write(report)

    def test_stale_id_sha_fingerprint_and_retry_do_not_create_versions(self):
        report = self.preflight()
        for payload in ({"expected_dataset_id": report["dataset_id"] + 1},
                        {"expected_dataset_sha256": "0" * 64},
                        {"expected_preflight_fingerprint": "0" * 64}):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.write(report, **payload)
        self.write(report)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.write(report)
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_datasets "
                                             "WHERE record_id=:rid"), {"rid": self.record_id}).scalar_one(), 3)

    def test_mrn_archive_frozen_and_client_guards(self):
        for field, value in (("mrn", "TEST-MRN"), ("is_archived", True), ("status", "frozen")):
            with self.subTest(field=field):
                with self.fixture.sessions() as db:
                    db.execute(text(f"UPDATE records SET {field}=:value WHERE id=:rid"),
                               {"value": value, "rid": self.record_id})
                    db.commit()
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    self.write()
                with self.fixture.sessions() as db:
                    db.execute(text(f"UPDATE records SET {field}=:value WHERE id=:rid"),
                               {"value": False if field == "is_archived" else None if field == "mrn" else "draft",
                                "rid": self.record_id})
                    db.commit()
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE record_datasets SET status='frozen' WHERE record_id=:rid "
                            "AND version_no=2"), {"rid": self.record_id})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.write()
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE record_datasets SET status='draft' WHERE record_id=:rid "
                            "AND version_no=2"), {"rid": self.record_id})
            db.commit()
        report = self.preflight()
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                synchronize_initial_goods(1, 2, self.record_id, expected_dataset_id=report["dataset_id"],
                    expected_dataset_sha256=report["dataset_sha256"],
                    expected_preflight_fingerprint=report["fingerprint"],
                    reviewed_projection=True, reason="Verified exact goods fields")

    def test_audit_failure_rolls_back_dataset_and_timestamp(self):
        with self.fixture.sessions() as db:
            old = db.execute(text("SELECT updated_at FROM records WHERE id=:rid"),
                             {"rid": self.record_id}).scalar_one()
        with patch.object(packages, "log_event_system", side_effect=RuntimeError("synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.write()
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_datasets WHERE record_id=:rid"),
                                        {"rid": self.record_id}).scalar_one(), 2)
            self.assertEqual(db.execute(text("SELECT updated_at FROM records WHERE id=:rid"),
                                        {"rid": self.record_id}).scalar_one(), old)

    def test_marker_stale_after_unrelated_tree_change(self):
        self.write()
        def change(data):
            leaf = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "invoiceCurrency")
            leaf["text"] = "USD"
        self.new_version(change)
        report = self.preflight()
        self.assertTrue(report["goods_comparison"]["matches"])
        self.assertEqual(report["projection_state"], "stale")
        self.assertIn("goods_projection_source_changed", report["blockers"])
        self.assertFalse(report["can_synchronize_goods"])

    def test_marker_stale_when_goods_gain_manual_field(self):
        self.write()
        self.new_version(lambda data: data["goods_items"][0].update(gross_mass="999"))
        report = self.preflight()
        self.assertTrue(report["goods_comparison"]["matches"])
        self.assertEqual(report["projection_state"], "stale")

    def test_marker_stale_when_catalog_changes(self):
        self.write()
        with patch("app.domain.preparation.form_preflight.profile", return_value={"changed": True}):
            report = self.preflight()
        self.assertEqual(report["projection_state"], "stale")

    @unittest.skipUnless(os.environ.get("DOCUMENT_PIPELINE_TEST_PG_DSN"),
                         "private PostgreSQL contention test")
    def test_postgresql_existing_form_edit_waits_and_rejects_old_base(self):
        report = self.preflight()
        _, current = self.latest()
        tree = deepcopy(current["metadata"]["declaration_template"])
        next(c for c in tree["children"] if c["tag"] == "totalAmountInvoiced")["text"] = "125.00"
        payload = forms.CustomsFormEdit(base_dataset_id=report["dataset_id"],
                                        declaration=tree, reason="Concurrent synthetic edit")
        inserted = threading.Event()
        writing = threading.Event()
        release = threading.Event()
        editor_done = threading.Event()
        failures = []
        original_audit = packages.log_event_system

        def paused_audit(*args, **kwargs):
            inserted.set()
            if not release.wait(10):
                raise AssertionError("projection lock release timed out")
            return original_audit(*args, **kwargs)

        def project():
            try:
                self.write(report)
            except BaseException as exc:
                failures.append(exc)
                inserted.set()

        def edit():
            try:
                if not inserted.wait(10):
                    raise AssertionError("projection did not reach audit")
                with self.fixture.sessions() as db:
                    writing.set()
                    try:
                        forms.edit_customs_form(self.record_id, payload, fixtures.request(), db,
                                                db.get(User, 1))
                    except HTTPException as exc:
                        if exc.status_code != 409:
                            raise
                    else:
                        raise AssertionError("existing form edit accepted stale dataset")
            except BaseException as exc:
                failures.append(exc)
            finally:
                editor_done.set()

        with patch.object(packages, "log_event_system", side_effect=paused_audit):
            threads = [threading.Thread(target=project), threading.Thread(target=edit)]
            for thread in threads:
                thread.start()
            try:
                self.assertTrue(inserted.wait(10))
                self.assertTrue(writing.wait(10))
                self.assertFalse(editor_done.wait(.15), "form edit bypassed Records row lock")
            finally:
                release.set()
                for thread in threads:
                    thread.join(12)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        if failures:
            raise failures[0]
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_datasets WHERE record_id=:rid"),
                                        {"rid": self.record_id}).scalar_one(), 3)


if __name__ == "__main__":
    unittest.main()
