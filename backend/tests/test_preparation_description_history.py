"""Retained dataset versions, including change/restore, never full source history."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from sqlalchemy import text, event
from app.domain.preparation import description_reviews as reviews, mass_freshness
import test_preparation_description_reviews as fixtures


class DescriptionHistoryTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DescriptionReviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.forms = self.helper.helper.helper
        self.record_id = self.helper.record_id
        self.receipt = self.helper.save()['entries'][0]['receipt_sha256']
        with self.fixture.sessions() as db:
            self.original = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE record_id=:id AND version_no=2'),
                                                 {'id': self.record_id}).scalar_one())

    def inspect(self):
        return reviews.inspect_description_review_freshness(1, 1, self.receipt)

    def item(self, data):
        ship = next(n for n in data['metadata']['declaration_template']['children'] if n['tag'] == 'GoodsShipment')
        return next(n for n in ship['children'] if n['tag'] == 'GoodsItem')

    def restore(self):
        def replace(data):
            data.clear()
            data.update(deepcopy(self.original))
        self.forms.modify_latest(replace, version=4)

    def test_initial_history_verified_without_claiming_source_history_or_approval(self):
        result = self.inspect()
        self.assertEqual(result['dataset_history']['state'], 'unchanged_in_retained_versions')
        self.assertTrue(result['dataset_history']['dataset_history_verified'])
        self.assertEqual(result['dataset_history']['versions_checked'], 1)
        self.assertFalse(result['source_change_history_verified'])
        self.assertFalse(result['approved'])

    def test_changed_and_restored_description_keeps_review_stale(self):
        def change(data):
            next(n for n in self.item(data)['children'] if n['tag'] == 'descriptionOfGoods')['text'] = 'Changed item'
        self.forms.modify_latest(change, version=3)
        self.restore()
        result = self.inspect()
        self.assertEqual(result['state'], 'stale_dataset_history')
        self.assertEqual(result['dataset_history']['changed_versions'], [3])
        self.assertEqual(result['dataset_history']['versions_checked'], 3)
        self.assertFalse(result['eligible_for_mapping'])

    def test_removed_and_restored_item_is_seen_in_history(self):
        def change(data):
            next(n for n in self.item(data)['children'] if n['tag'] == 'goodsItemNumber')['text'] = '2'
        self.forms.modify_latest(change, version=3)
        self.restore()
        self.assertEqual(self.inspect()['dataset_history']['changed_versions'], [3])

    def test_identity_metadata_change_restore_is_not_hidden_by_equal_item_text(self):
        self.forms.modify_latest(lambda data: data['metadata'].update(goods_identity_v1=[]), version=3)
        self.restore()
        self.assertEqual(self.inspect()['state'], 'stale_dataset_history')

    def test_absent_identity_metadata_is_distinct_from_explicit_null(self):
        self.forms.modify_latest(lambda data: data['metadata'].update(goods_identity_v1=None), version=3)
        self.restore()
        self.assertEqual(self.inspect()['dataset_history']['changed_versions'], [3])

    def test_malformed_intermediate_tree_is_unavailable_even_after_restore(self):
        def malformed(data):
            self.item(data)['unexpected_field'] = 'not part of canonical tree'
        self.forms.modify_latest(malformed, version=3)
        self.restore()
        self.assertEqual(self.inspect()['state'], 'history_unavailable')

    def test_unrelated_header_version_does_not_claim_item_change_or_reapprove(self):
        self.forms.modify_latest(lambda data: data['metadata'].update(source_name='header edit'), version=3)
        result = self.inspect()
        self.assertEqual(result['dataset_history']['state'], 'unchanged_in_retained_versions')
        self.assertEqual(result['dataset_history']['changed_versions'], [])
        self.assertEqual(result['state'], 'stale_or_unavailable')  # exact link remains version-bound
        self.assertFalse(result['approved'])

    def test_gap_or_invalid_historical_sha_is_unavailable(self):
        self.forms.modify_latest(lambda data: data['metadata'].update(source_name='gap'), version=4)
        self.assertEqual(self.inspect()['state'], 'history_unavailable')
        self.forms.modify_latest(lambda data: None, version=3)
        with self.fixture.sessions() as db:
            db.execute(text('UPDATE record_datasets SET dataset_sha256=:sha WHERE record_id=:rid AND version_no=3'),
                       {'sha': 'a' * 64, 'rid': self.record_id})
            db.commit()
        self.assertEqual(self.inspect()['state'], 'history_unavailable')

    def test_history_limits_fail_closed_and_inspection_never_writes(self):
        for name in ('MAX_VERSIONS', 'MAX_HISTORY_CHARS'):
            with patch.object(mass_freshness, name, 1):
                self.assertEqual(self.inspect()['state'], 'history_unavailable')
        writes = []
        def capture(_c, _cur, sql, _p, _ctx, _many):
            if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'REPLACE')):
                writes.append(sql)
        event.listen(self.fixture.engine, 'before_cursor_execute', capture)
        try:
            self.inspect()
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', capture)
        self.assertEqual(writes, [])
