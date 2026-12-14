"""Regression for real saved draft snapshots read through record detail."""
import json
import unittest
from pydantic import ValidationError
from sqlalchemy import text
from test_records_api import TestRecordsApi, _User, _Role, _request
from app.api.v1.endpoints.records import create_record, get_record_detail
from app.schemas.record import RecordCreateIn


class TestRecordSnapshotDetail(TestRecordsApi):
    def test_saved_snapshots_round_trip_without_changing_stored_json(self):
        fields = ('declarant_snapshot_json', 'consignor_snapshot_json',
                  'consignee_snapshot_json', 'carrier_snapshot_json')
        values = {field: {'name': f'Synthetic {i} – ąžuolas',
                          'nested': {'lexical': '001.000', 'text': ' & < > '}}
                  for i, field in enumerate(fields)}
        user = _User(id=1, client_id=1, role=_Role('admin'))
        with self.SessionLocal() as db:
            created = create_record(RecordCreateIn(record_type='EX', **values), _request(), db, user)
            before = dict(db.execute(text('SELECT * FROM records WHERE id=:id'),
                                     {'id': created.id}).mappings().one())
            detail = get_record_detail(created.id, db, user)
            for field in fields:
                self.assertEqual(getattr(detail, field), values[field])
                self.assertEqual(json.loads(before[field]), values[field])
            after = dict(db.execute(text('SELECT * FROM records WHERE id=:id'),
                                    {'id': created.id}).mappings().one())
            self.assertEqual(before, after)

    def test_bad_snapshot_is_not_silently_replaced_with_null(self):
        user = _User(id=1, client_id=1, role=_Role('admin'))
        with self.SessionLocal() as db:
            created = create_record(RecordCreateIn(record_type='EX'), _request(), db, user)
            for bad_value in ('not-json', '["unexpected-array"]'):
                db.execute(text('UPDATE records SET declarant_snapshot_json=:bad WHERE id=:id'),
                           {'bad': bad_value, 'id': created.id})
                with self.assertRaises(ValidationError):
                    get_record_detail(created.id, db, user)
                self.assertEqual(db.execute(text('SELECT declarant_snapshot_json FROM records WHERE id=:id'),
                                             {'id': created.id}).scalar_one(), bad_value)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(TestRecordSnapshotDetail(name)
                             for name in TestRecordSnapshotDetail.__dict__ if name.startswith('test_'))
