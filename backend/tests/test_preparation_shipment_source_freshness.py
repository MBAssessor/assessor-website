"""Initial shipment provenance: immutable origin and live scoped evidence, private PG only."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import shipment
from app.domain.preparation.source_freshness import (
    inspect_initial_source_freshness_in_session, _shipment_groups_match)
from app.models import OrderDraft
import test_document_shipment_save as fixtures


class ShipmentSourceFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.ShipmentSaveTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fx = self.helper.fx
        with self.fx.sessions() as db:
            self.record_id = self.helper.save(db)["id"]
            raw = db.execute(text("SELECT dataset_json FROM record_datasets WHERE version_no=1")).scalar_one()
            self.origin = json.loads(raw) if isinstance(raw, str) else raw

    def inspect(self, origin=None, latest=None):
        origin = deepcopy(self.origin) if origin is None else origin
        with self.fx.sessions() as db:
            return inspect_initial_source_freshness_in_session(
                db, db.get(OrderDraft, 1), 1, self.record_id,
                origin, deepcopy(origin) if latest is None else latest)

    def counts(self):
        with self.fx.sessions() as db:
            return [db.execute(text("SELECT COUNT(*) FROM " + table)).scalar_one()
                    for table in ("records", "record_datasets", "audit_log")]

    def test_current_history_integrity_lineage_and_scope_without_writes(self):
        before = self.counts()
        state = self.inspect()
        self.assertEqual(state["state"], "current", state)
        self.assertTrue(state["historical_binding_verified"])
        self.assertEqual((state["scalar_matches"], state["goods_matches"]), (True, True))
        self.assertTrue(state["goods_grouping_matches"])
        self.assertEqual(state["scope"], "initial_save_sources_only")
        self.assertIn("submission_readiness", state["unresolved_scopes"])
        latest = deepcopy(self.origin)
        latest["metadata"]["declaration_template"]["text"] = "later operator edit"
        self.assertEqual(self.inspect(latest=latest)["state"], "current")
        latest["metadata"]["preparation_source_v1"]["proposal_fingerprint"] = "0" * 64
        self.assertEqual(self.inspect(latest=latest)["state"], "invalid")
        for edit in (
                lambda s: s.update(client_id=2),
                lambda s: s.update(draft_id=True),
                lambda s: s.update(scope_reviewed_by=False),
                lambda s: s["applied_fields"][0].update(saved_value="forged"),
                lambda s: s["document_register_shipment"]["binding"].update(shipment_revision=9),
                lambda s: s["document_register_shipment"]["register_goods"][0].update(saved_fields=[])):
            origin = deepcopy(self.origin)
            edit(origin["metadata"]["preparation_source_v1"])
            with self.subTest(edit=edit):
                self.assertEqual(self.inspect(origin=origin)["state"], "invalid")
        self.assertEqual(before, self.counts())

    def test_valid_historical_receipt_survives_new_revision_but_changed_facts_are_stale(self):
        # Same selected sources may acquire a new receipt without rewriting
        # the initial attribution or creating a new declaration version.
        body = self.helper.base.payload(expected_revision=1)
        shipment.apply_shipment(1, 1, body)
        before = self.counts()
        state = self.inspect()
        self.assertEqual(state["state"], "current", state)
        self.assertEqual((state["historical_shipment_revision"], state["current_shipment_revision"]), (1, 2))
        with patch.object(shipment, "_current", return_value=False):
            state = self.inspect()
        self.assertEqual(state["state"], "stale")
        self.assertTrue(state["historical_binding_verified"])
        with patch.object(shipment, "_states", side_effect=packages.DeclarationAttachmentConflictError("unavailable")):
            state = self.inspect()
        self.assertEqual(state["state"], "unavailable")
        with patch.object(shipment, "_ledger", side_effect=packages.DeclarationAttachmentConflictError("corrupt")):
            state = self.inspect()
        self.assertNotEqual(state["state"], "current")
        self.assertEqual(before, self.counts())


class ShipmentGroupingScopeTests(unittest.TestCase):
    def test_changed_grouping_cannot_be_current_with_identical_source_lines(self):
        # Validation of this ledger belongs to goods._ledger. This narrow
        # comparison must detect grouping changes even when source rows match.
        group = {'group_id': 'synthetic-group', 'line_ids': ['source-1'],
                 'reviewed_conditions': True, 'reason': 'Synthetic grouping decision'}
        ledger = {'entries': [{'request': {'groups': []}}, {'request': {'groups': []}}]}
        self.assertTrue(_shipment_groups_match(ledger, 1, {'source-1'}))
        ledger['entries'][-1]['request']['groups'] = [deepcopy(group)]
        self.assertFalse(_shipment_groups_match(ledger, 1, {'source-1'}))
        self.assertTrue(_shipment_groups_match(ledger, 1, {'other-source'}))
        ledger['entries'][0]['request']['groups'] = [deepcopy(group)]
        self.assertTrue(_shipment_groups_match(ledger, 1, {'source-1'}))
        ledger['entries'][-1]['request']['groups'][0]['line_ids'] = ['source-1', 'source-2']
        self.assertFalse(_shipment_groups_match(ledger, 1, {'source-1'}))


if __name__ == "__main__":
    unittest.main()
