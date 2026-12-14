"""Synthetic SQLite HTTP projection, real frozen/XSD adapter; auth fixture only."""
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user
from app.domain.preparation import business_review
import test_preparation_business_assessments as fixtures


class ApprovalPrerequisitesApiTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.BusinessAssessmentTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.actor = SimpleNamespace(id=1, role=SimpleNamespace(name='admin'))
        app = FastAPI()
        app.include_router(order_drafts.router)
        app.dependency_overrides[get_current_user] = lambda: self.actor
        self.client = self.enterContext(TestClient(app))
        self.path = '/admin/order_drafts/1/preparation/business_assessments'

    def test_actual_get_post_replay_projection_preserves_blockers_and_reads_do_not_write(self):
        before = self.helper.counts()
        first = self.client.get(self.path)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(self.helper.counts(), before)
        report = business_review.inspect_business_review(1, 1)
        initial = first.json()['approval_prerequisites']
        self.assertEqual(initial['counts']['unassessed'], len(report['gaps']))
        request = self.helper.request()
        written = self.client.post(self.path, json=request)
        self.assertEqual(written.status_code, 200, written.text)
        state = written.json()
        gate = state['approval_prerequisites']
        self.assertEqual(gate['counts']['registered_positive'], 1)
        self.assertEqual(gate['hard_blockers'], report['hard_blockers'])
        self.assertEqual(gate['assessment_ledger_revision'], 1)
        self.assertNotEqual(gate['fingerprint'], initial['fingerprint'])
        self.assertFalse(gate['can_approve'] or gate['ready_for_submission'] or gate['handoff_available'])
        after = self.helper.counts()
        self.assertEqual(after['audit_log'], before['audit_log'] + 1)
        self.assertEqual(after['record_datasets'], before['record_datasets'])
        replay = self.client.post(self.path, json=request)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertTrue(replay.json()['replayed'])
        self.assertEqual(replay.json()['approval_prerequisites'], gate)
        self.assertEqual(self.client.get(self.path).json()['approval_prerequisites'], gate)
        self.assertEqual(self.helper.counts(), after)
        target = os.environ.get('PREPARATION_APPROVAL_FIXTURE_OUTPUT')
        if target:
            Path(target).write_text(json.dumps({'report': report, 'history': state}, ensure_ascii=False, indent=2), encoding='utf-8')

    def test_unauthorized_role_and_foreign_actor_cannot_read_projection(self):
        before = self.helper.counts()
        self.actor.role.name = 'viewer'
        self.assertEqual(self.client.get(self.path).status_code, 403)
        self.actor.role.name = 'admin'
        self.actor.id = 999999
        self.assertEqual(self.client.get(self.path).status_code, 403)
        self.assertEqual(self.helper.counts(), before)


if __name__ == '__main__':
    unittest.main()
