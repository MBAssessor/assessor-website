"""Synthetic, explicitly reviewed refresh of a prior goods projection."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.goods_projection import refresh_goods_projection
import test_preparation_goods_projection as initial_tests


class PreparationGoodsProjectionRefreshTests(unittest.TestCase):
    def setUp(self):
        self.initial = initial_tests.PreparationGoodsProjectionTests()
        self.initial.setUp()
        self.addCleanup(self.initial.doCleanups)
        self.fixture = self.initial.fixture
        self.record_id = self.initial.record_id

    def prepare(self, identities=False, two_goods=False):
        if identities or two_goods:
            def change(data):
                shipment = next(c for c in data["metadata"]["declaration_template"]["children"]
                                if c["tag"] == "GoodsShipment")
                goods = next(c for c in shipment["children"] if c["tag"] == "GoodsItem")
                if two_goods:
                    second = deepcopy(goods)
                    next(c for c in second["children"] if c["tag"] == "goodsItemNumber")["text"] = "2"
                    next(c for c in second["children"] if c["tag"] == "descriptionOfGoods")["text"] = "Gadget"
                    shipment["children"].append(second)
                if identities:
                    data["metadata"]["goods_identity_v1"] = [
                        {"goods_id": f"00000000-0000-4000-8000-{i:012d}",
                         "path": f"Declaration/GoodsShipment[1]/GoodsItem[{i}]"}
                        for i in range(1, 3 if two_goods else 2)]
            self.initial.new_version(change)
        return self.initial.write()

    def edit_canonical(self, change=None):
        def apply(data):
            if change:
                change(data)
            else:
                item = self.initial.goods_node(data)
                next(c for c in item["children"] if c["tag"] == "descriptionOfGoods")["text"] = "Revised widget"
        self.initial.new_version(apply)
        return self.initial.preflight()

    def refresh(self, report=None, **overrides):
        report = report or self.initial.preflight()
        payload = {"expected_dataset_id": report["dataset_id"],
                   "expected_dataset_sha256": report["dataset_sha256"],
                   "expected_preflight_fingerprint": report["fingerprint"],
                   "reviewed_projection": True, "reviewed_correspondence": True,
                   "reason": "Reviewed matching goods rows"}
        payload.update(overrides)
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            return refresh_goods_projection(1, 1, self.record_id, **payload)

    def test_refresh_creates_one_version_preserving_old_goods_and_origin(self):
        self.prepare()
        report = self.edit_canonical()
        self.assertEqual(report["projection_state"], "stale")
        self.assertTrue(report["can_refresh_goods"])
        self.assertEqual(report["projection_refresh_changes"], [
            {"line_no": 1,
             "before": {"description": "Widget", "commodity_code": "12345678"},
             "after": {"description": "Revised widget", "commodity_code": "12345678"}}])
        old, old_data = self.initial.latest()
        result = self.refresh(report)
        current, data = self.initial.latest()
        self.assertEqual((result["dataset_id"], result["version_no"]),
                         (current["id"], old["version_no"] + 1))
        self.assertEqual(data["goods_items"], report["projected_goods"])
        self.assertEqual(data["metadata"]["declaration_template"], old_data["metadata"]["declaration_template"])
        self.assertEqual(data["metadata"]["preparation_source_v1"], old_data["metadata"]["preparation_source_v1"])
        marker = data["metadata"]["preparation_goods_projection_v1"]
        self.assertEqual((marker["kind"], marker["action"], marker["source_dataset_id"]),
                         ("initial_goods_projection", "refresh", old["id"]))
        self.assertIs(marker["reviewed_correspondence"], True)
        self.assertTrue(data["metadata"]["template_review_required"])
        self.assertFalse(result["ready_for_submission"] or result["handoff_available"])
        with self.fixture.sessions() as db:
            retained = db.execute(text("SELECT dataset_json FROM record_datasets WHERE id=:id"),
                                  {"id": old["id"]}).scalar_one()
            self.assertEqual(json.loads(retained), old_data)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(), 1)
        self.assertEqual(self.initial.preflight()["projection_state"], "current")

    def test_unrelated_tree_change_still_shows_all_rows_and_requires_review(self):
        self.prepare()
        def change(data):
            next(c for c in data["metadata"]["declaration_template"]["children"]
                 if c["tag"] == "invoiceCurrency")["text"] = "USD"
        report = self.edit_canonical(change)
        self.assertTrue(report["can_refresh_goods"])
        self.assertEqual(len(report["projection_refresh_changes"]), 1)
        self.assertEqual(report["projection_refresh_changes"][0]["before"],
                         report["projection_refresh_changes"][0]["after"])
        with self.assertRaises(ValidationError):
            self.refresh(report, reviewed_correspondence=False)

    def test_second_explicit_refresh_uses_prior_refresh_as_history(self):
        self.prepare()
        self.refresh(self.edit_canonical())
        def change(data):
            next(c for c in self.initial.goods_node(data)["children"]
                 if c["tag"] == "descriptionOfGoods")["text"] = "Third description"
        report = self.edit_canonical(change)
        self.assertTrue(report["can_refresh_goods"])
        result = self.refresh(report)
        self.assertEqual(result["version_no"], 7)
        self.assertEqual(self.initial.preflight()["projection_state"], "current")

    def test_manual_goods_and_broken_history_block_refresh(self):
        for mutation in ("extra", "replace", "source_sha", "result_marker",
                         "result_other", "result_malformed_meta"):
            with self.subTest(mutation=mutation):
                self.initial = initial_tests.PreparationGoodsProjectionTests()
                self.initial.setUp()
                self.addCleanup(self.initial.doCleanups)
                self.fixture = self.initial.fixture
                self.record_id = self.initial.record_id
                self.prepare()
                report = self.edit_canonical(lambda data: (
                    next(c for c in self.initial.goods_node(data)["children"]
                         if c["tag"] == "descriptionOfGoods").update(text="Revised widget"),
                    data["goods_items"][0].update(gross_mass="999") if mutation == "extra" else None,
                    data["goods_items"][0].update(description="Manual") if mutation == "replace" else None))
                if mutation in {"source_sha", "result_marker", "result_other",
                                "result_malformed_meta"}:
                    with self.fixture.sessions() as db:
                        target_version = 2 if mutation == "source_sha" else 3
                        if mutation == "source_sha":
                            db.execute(text("UPDATE record_datasets SET dataset_sha256=:sha WHERE "
                                            "record_id=:rid AND version_no=:ver"),
                                       {"sha": "0" * 64, "rid": self.record_id, "ver": target_version})
                        else:
                            row = db.execute(text("SELECT dataset_json FROM record_datasets WHERE "
                                                  "record_id=:rid AND version_no=:ver"),
                                             {"rid": self.record_id, "ver": target_version}).scalar_one()
                            data = json.loads(row)
                            if mutation == "result_marker":
                                data["metadata"]["preparation_goods_projection_v1"]["reason"] = "tampered"
                            elif mutation == "result_other":
                                data["metadata"]["source_name"] = "changed historical result"
                            else:
                                data["metadata"] = []
                            encoded = json.dumps(data, ensure_ascii=False, sort_keys=True)
                            db.execute(text("UPDATE record_datasets SET dataset_json=:data,dataset_sha256=:sha "
                                            "WHERE record_id=:rid AND version_no=:ver"),
                                       {"data": encoded, "sha": hashlib.sha256(encoded.encode()).hexdigest(),
                                        "rid": self.record_id, "ver": target_version})
                        db.commit()
                    report = self.initial.preflight()
                self.assertFalse(report["can_refresh_goods"])
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    self.refresh(report)

    def test_order_change_blocks_refresh(self):
        self.prepare(two_goods=True)
        def change(data):
            shipment = next(c for c in data["metadata"]["declaration_template"]["children"]
                            if c["tag"] == "GoodsShipment")
            goods = [c for c in shipment["children"] if c["tag"] == "GoodsItem"]
            shipment["children"] = [c for c in shipment["children"] if c["tag"] != "GoodsItem"] + list(reversed(goods))
        report = self.edit_canonical(change)
        self.assertFalse(report["can_refresh_goods"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.refresh(report)

    def test_cardinality_change_blocks_refresh(self):
        self.prepare(two_goods=True)
        def add(data):
            shipment = next(c for c in data["metadata"]["declaration_template"]["children"]
                            if c["tag"] == "GoodsShipment")
            item = deepcopy(next(c for c in shipment["children"] if c["tag"] == "GoodsItem"))
            next(c for c in item["children"] if c["tag"] == "goodsItemNumber")["text"] = "3"
            shipment["children"].append(item)
        report = self.edit_canonical(add)
        self.assertFalse(report["can_refresh_goods"])

    def test_uuid_to_path_change_blocks_even_if_numbers_reused(self):
        self.prepare(identities=True, two_goods=True)
        def swap(data):
            rows = data["metadata"]["goods_identity_v1"]
            rows[0]["path"], rows[1]["path"] = rows[1]["path"], rows[0]["path"]
        report = self.edit_canonical(swap)
        self.assertFalse(report["can_refresh_goods"])

    def test_unbounded_marker_version_fails_closed(self):
        self.prepare()
        def change(data):
            next(c for c in self.initial.goods_node(data)["children"]
                 if c["tag"] == "descriptionOfGoods")["text"] = "Revised widget"
            data["metadata"]["preparation_goods_projection_v1"]["source_version_no"] = 2**100
        report = self.edit_canonical(change)
        self.assertFalse(report["can_refresh_goods"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.refresh(report)

    def test_stale_request_retry_and_current_projection_rejected(self):
        self.prepare()
        current = self.initial.preflight()
        self.assertFalse(current["can_refresh_goods"])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.refresh(current)
        report = self.edit_canonical()
        for override in ({"expected_dataset_id": report["dataset_id"] + 1},
                         {"expected_dataset_sha256": "0" * 64},
                         {"expected_preflight_fingerprint": "0" * 64}):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.refresh(report, **override)
        self.refresh(report)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.refresh(report)

    def test_refreshed_version_persists_XML_outcome(self):
        self.prepare();report=self.edit_canonical();saved=self.refresh(report)
        with self.fixture.sessions() as db:
            artifact=db.execute(text('SELECT dataset_id,record_id,dataset_version,status FROM record_dataset_xml_artifacts WHERE dataset_id=:id'),{'id':saved['dataset_id']}).mappings().one()
        self.assertEqual((artifact['record_id'],artifact['dataset_version']),(self.record_id,saved['version_no']))
        self.assertEqual(saved['xml_artifact']['status'],artifact['status'])
        self.assertFalse(saved['ready_for_submission'])

    def test_unexpected_XML_store_failure_preserves_previous_refresh_version(self):
        self.prepare();report=self.edit_canonical();before=self.initial.latest()
        with patch('app.domain.preparation.goods_projection.persist_for_save',side_effect=RuntimeError('synthetic XML persistence failure')):
            with self.assertRaises(RuntimeError):self.refresh(report)
        self.assertEqual(self.initial.latest(),before)

    def test_audit_failure_rolls_back_refresh(self):
        self.prepare()
        report = self.edit_canonical()
        with self.fixture.sessions() as db:
            before_count = db.execute(text("SELECT COUNT(*) FROM record_datasets WHERE record_id=:rid"),
                                      {"rid": self.record_id}).scalar_one()
            before_updated = db.execute(text("SELECT updated_at FROM records WHERE id=:rid"),
                                        {"rid": self.record_id}).scalar_one()
        with patch.object(packages, "log_event_system", side_effect=RuntimeError("synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.refresh(report)
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_datasets WHERE record_id=:rid"),
                                        {"rid": self.record_id}).scalar_one(), before_count)
            self.assertEqual(db.execute(text("SELECT updated_at FROM records WHERE id=:rid"),
                                        {"rid": self.record_id}).scalar_one(), before_updated)


if __name__ == "__main__":
    unittest.main()
