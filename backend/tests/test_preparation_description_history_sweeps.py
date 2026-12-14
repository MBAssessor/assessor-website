"""Grouped retained-history reads preserve per-receipt output and detect drift."""

import hashlib
import json
import os
from pathlib import Path
import tarfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_history as history
from app.domain.preparation import description_review_bundle as bundles
from app.domain.preparation import mass_freshness
import test_preparation_description_review_bundle as fixtures


_OLD_HISTORY_SHA256 = 'abbec8579bf42cf2cfd1878078ce124aeab5028bb801438c95012bf9aedf91e6'


def _old_single_inspector():
    supplied = os.environ.get('DESCRIPTION_HISTORY_BASELINE_TAR')
    if not supplied:
        return None
    archive_path = Path(supplied).resolve()
    if (not Path(supplied).is_absolute() or archive_path.parent.name != '.local'
            or archive_path.name != 'description-review-sweeps-r3-20261020.tar'):
        raise AssertionError('unexpected history baseline archive path')
    member_name = 'backend/app/domain/preparation/description_history.py'
    with tarfile.open(archive_path, 'r:') as archive:
        member = archive.getmember(member_name)
        if not member.isfile() or member.size > 100_000:
            raise AssertionError('unexpected history baseline member')
        reader = archive.extractfile(member)
        if reader is None:
            raise AssertionError('history baseline unreadable')
        source = reader.read()
    if hashlib.sha256(source).hexdigest() != _OLD_HISTORY_SHA256:
        raise AssertionError('history baseline digest changed')
    module = ModuleType('app.domain.preparation._pinned_old_description_history')
    module.__package__ = 'app.domain.preparation'
    module.__file__ = str(archive_path) + ':' + member_name
    exec(compile(source, module.__file__, 'exec'), module.__dict__)
    return module.inspect_dataset_history_in_session


class HistorySweepStaticTests(unittest.TestCase):
    def test_loader_rechecks_materialized_bounds_and_exact_raw_history(self):
        report = {'dataset_id': 2, 'fingerprint': 'a' * 64}
        current_row = {'id': 2, 'version_no': 2}
        rows = {version: ({'id': version, 'version_no': version,
                           'dataset_json': '{}', 'dataset_sha256': 'b' * 64},
                          {'metadata': {'declaration_template': {}}})
                for version in (1, 2)}
        db = SimpleNamespace(execute=lambda *_args, **_kwargs: SimpleNamespace(
            mappings=lambda: SimpleNamespace(one=lambda: current_row)))
        with patch.object(history.links, '_context', return_value=(report, [])), patch.object(
                mass_freshness, '_history', return_value=rows) as loaded:
            first, digest = history._load_retained_history_in_session(db, 1, 1, 7, report)
            self.assertEqual(loaded.call_count, 1)
            self.assertEqual(list(first), [1, 2])
            self.assertEqual(len(digest), 64)
            rows[1][0]['dataset_json'] = '{} '
            second, changed_digest = history._load_retained_history_in_session(db, 1, 1, 7, report)
            self.assertNotEqual(digest, changed_digest)
            self.assertEqual(first[1][1], second[1][1])
            rows[1][1]['metadata']['synthetic_parsed_change'] = True
            self.assertNotIn('synthetic_parsed_change', first[1][1]['metadata'])
            _, parsed_digest = history._load_retained_history_in_session(db, 1, 1, 7, report)
            self.assertNotEqual(changed_digest, parsed_digest)
            with patch.object(mass_freshness, 'MAX_HISTORY_CHARS', 1), self.assertRaises(
                    packages.DeclarationAttachmentConflictError):
                history._load_retained_history_in_session(db, 1, 1, 7, report)
            with patch.object(mass_freshness, '_history', return_value={1: rows[1]}), self.assertRaises(
                    packages.DeclarationAttachmentConflictError):
                history._load_retained_history_in_session(db, 1, 1, 7, report)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class HistorySweepPgTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ReviewBundlePgTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_rehashed_old_row_drift_within_and_between_sweeps_rolls_back(self):
        first, second = self.fixture.reviews_for_one_target()
        payload = self.fixture.payload_for([first, second])
        old_inspector = _old_single_inspector()
        with self.fixture.sessions() as db:
            stable = self.fixture.observe(db, payload)
            for entry, observation in zip(stable['selected_entries'], stable['observations']):
                projected = history.inspect_dataset_history_in_session(
                    db, 1, 1, bundles._history_entry(entry))
                self.assertEqual(observation['dataset_history'], projected)
                if old_inspector is not None:
                    self.assertEqual(projected, old_inspector(
                        db, 1, 1, bundles._history_entry(entry)))
            original = db.execute(text(
                'SELECT dataset_json,dataset_sha256 FROM record_datasets '
                'WHERE record_id=:rid AND version_no=1'),
                {'rid': self.fixture.helper.record_id}).mappings().one()
            raw, original_sha = original['dataset_json'], original['dataset_sha256']
            self.assertIsInstance(raw, str)
            changed_data = json.loads(raw)
            changed_data['metadata']['history_sweep_probe_v1'] = 'unrelated synthetic metadata'
            changed_raw = json.dumps(changed_data, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False)
            changed_sha = hashlib.sha256(changed_raw.encode('utf-8')).hexdigest()
            self.assertNotEqual(changed_sha, original_sha)
            report, _ = bundles.links._context(db, 1, 1, self.fixture.helper.record_id)
            before_history = history.inspect_dataset_history_in_session(
                db, 1, 1, bundles._history_entry(stable['selected_entries'][0]))
            for after_load, expected_calls in ((1, 2), (2, 4)):
                with self.subTest(after_load=after_load):
                    real_loader = bundles._load_retained_history_in_session
                    calls = 0
                    def mutate_after_load(*args, **kwargs):
                        nonlocal calls
                        loaded = real_loader(*args, **kwargs)
                        calls += 1
                        if calls == after_load:
                            db.execute(text(
                                'UPDATE record_datasets SET dataset_json=:raw,dataset_sha256=:sha '
                                'WHERE record_id=:rid AND version_no=1'),
                                {'raw': changed_raw, 'sha': changed_sha,
                                 'rid': self.fixture.helper.record_id})
                            current_report, _ = bundles.links._context(
                                db, 1, 1, self.fixture.helper.record_id)
                            self.assertEqual(current_report, report)
                            self.assertEqual(history.inspect_dataset_history_in_session(
                                db, 1, 1,
                                bundles._history_entry(stable['selected_entries'][0])),
                                before_history)
                            _, observed_changed_digest = history._load_retained_history_in_session(
                                db, 1, 1, self.fixture.helper.record_id, report)
                            self.assertNotEqual(observed_changed_digest, loaded[1])
                        return loaded
                    with patch.object(bundles, '_load_retained_history_in_session',
                                      side_effect=mutate_after_load):
                        with self.assertRaises(packages.DeclarationAttachmentConflictError):
                            self.fixture.observe(db, payload)
                    self.assertEqual(calls, expected_calls)
                    restored = db.execute(text(
                        'SELECT dataset_json,dataset_sha256 FROM record_datasets '
                        'WHERE record_id=:rid AND version_no=1'),
                        {'rid': self.fixture.helper.record_id}).mappings().one()
                    self.assertEqual((restored['dataset_json'], restored['dataset_sha256']),
                                     (raw, original_sha))
                    self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
            self.assertEqual(self.fixture.observe(db, payload), stable)


if __name__ == '__main__':
    unittest.main()
