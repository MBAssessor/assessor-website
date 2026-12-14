"""Two full source/history sweeps per read-only review entry point."""

from concurrent.futures import ThreadPoolExecutor
import os
import hashlib
from pathlib import Path
import tarfile
from threading import Event
from time import monotonic, sleep
from types import ModuleType
from types import SimpleNamespace
from dataclasses import FrozenInstanceError, replace
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_review_bundle as bundles
from app.domain.preparation import description_review_facts as facts
from app.domain.preparation import description_review_composition as composition
from app.domain.preparation import description_context_links as context_links
from app.domain.preparation import description_sources as sources
import test_preparation_description_review_composition as fixtures
import test_preparation_description_review_facts as pure_fixtures


_BASELINE_SHA256 = {
    'description_review_bundle.py':
        '28fdacfcbb05593c153e6c9817086fa1ab90b2c7e24291601e82e6ec67b34eb6',
    'description_review_facts.py':
        '1722561b527ce025e3544eb10a417cb4f50253a418fbaf16c0c8bda480a495ee',
    'description_review_composition.py':
        '4001662fdd7dbb7772d3cb9e0f324d5a91e44bf00f7f83fe9cab43c35e835077',
}


def _pinned_baseline_modules():
    """Load only three hash-pinned old wrappers for stable-output comparison.

    The old wrappers import current dependencies, so this checks public output
    equality on the same fixture. It is not an old-runtime performance test.
    """
    supplied = os.environ.get('DESCRIPTION_SWEEP_BASELINE_TAR')
    if not supplied:
        return None
    expected = Path(supplied).resolve()
    if (not Path(supplied).is_absolute() or expected.parent.name != '.local'
            or expected.name != 'description-review-composition-r1-20261020.tar'):
        raise AssertionError('unexpected baseline archive path')
    loaded = {}
    with tarfile.open(expected, 'r:') as archive:
        for name, digest in _BASELINE_SHA256.items():
            member_name = 'backend/app/domain/preparation/' + name
            member = archive.getmember(member_name)
            if not member.isfile() or member.size > 100_000:
                raise AssertionError('unexpected baseline member')
            source_file = archive.extractfile(member)
            if source_file is None:
                raise AssertionError('baseline member unreadable')
            source = source_file.read()
            if hashlib.sha256(source).hexdigest() != digest:
                raise AssertionError('baseline source digest changed')
            module = ModuleType('app.domain.preparation._pinned_baseline_' + name[:-3])
            module.__package__ = 'app.domain.preparation'
            module.__file__ = str(expected) + ':' + member_name
            exec(compile(source, module.__file__, 'exec'), module.__dict__)
            loaded[name] = module
    return loaded


class SweepStaticTests(unittest.TestCase):
    def test_private_witness_is_frozen_and_builder_detaches_input(self):
        witness = bundles._SweepWitness({}, {}, {}, [], 1, {}, '0' * 64,
                                        '0' * 64, '0' * 64)
        with self.assertRaises(FrozenInstanceError):
            witness.client_id = 2

        truthy = replace(witness, initial_context={'value': True},
                         equality_digest=packages._digest({'value': True}))
        numeric = replace(witness, initial_context={'value': 1},
                          equality_digest=packages._digest({'value': 1}))
        self.assertEqual(truthy.initial_context, numeric.initial_context)
        self.assertNotEqual(truthy, numeric)
        source = pure_fixtures.synthetic_bundle([
            pure_fixtures.synthetic_entry(1, 'name', 'Pump')])
        built = facts._build_review_fact_policy_from_bundle(source)
        source['selected_entries'][0]['link_receipt']['content']['literal'] = 'changed'
        self.assertEqual(built['review_bundle']['selected_entries'][0]
                         ['link_receipt']['content']['literal'], 'Pump')
        self.assertEqual(built['result_sha256'], sources.artifact_digest({
            key: value for key, value in built.items() if key != 'result_sha256'}))

    def test_initial_observations_detach_from_mutable_source_objects(self):
        db = SimpleNamespace(new=set(), dirty=set(), deleted=set(),
                             get_bind=lambda: SimpleNamespace(
                                 dialect=SimpleNamespace(name='postgresql')))
        receipt = 'd' * 64
        request = {'expected_ledger_revision': 1, 'expected_dataset_id': 1,
                   'expected_dataset_sha256': 'a' * 64,
                   'expected_preflight_fingerprint': 'b' * 64,
                   'target_goods_item_number': 1, 'expected_target_sha256': 'c' * 64,
                   'receipt_sha256s': [receipt]}
        for changed in ('report', 'targets', 'snapshot', 'ledger'):
            with self.subTest(changed=changed):
                report = {'dataset_id': 1, 'dataset_sha256': 'a' * 64,
                          'fingerprint': 'b' * 64}
                targets = [{'goods_item_number': 1, 'target_sha256': 'c' * 64}]
                snapshot = {'draft': {'marker': True}}
                ledger = {'revision': 1, 'entries': [{
                    'record_id': 1, 'receipt_sha256': receipt,
                    'request': {'link': {'target_goods_item_number': 1}}}]}
                def mutate(*_args, **_kwargs):
                    if changed == 'report':
                        report['dataset_id'] = True
                    elif changed == 'targets':
                        targets[0]['goods_item_number'] = True
                    elif changed == 'snapshot':
                        snapshot['draft']['marker'] = 1
                    else:
                        ledger['revision'] = True
                    return {'current_preview': {}, 'dataset_history': {}}
                with patch.object(bundles.reviews.legacy_reviews, '_ids'), patch.object(
                        bundles.reviews, '_schema'), patch.object(
                        bundles.reviews, '_read_committed'), patch.object(
                        bundles.links, '_context', return_value=(report, targets)), patch.object(
                        bundles.packages, '_context', return_value=(object(), [], 1)), patch.object(
                        bundles.packages, '_snapshot', return_value=snapshot), patch.object(
                        bundles.reviews, '_ledger', return_value=ledger), patch.object(
                        bundles, '_load_retained_history_in_session',
                        return_value=({}, '0' * 64)), patch.object(
                        bundles.document_batch, '_observe_document_batch_in_session',
                        return_value=([{}], object())), patch.object(
                        bundles.document_batch, '_recheck_document_batch_in_session',
                        return_value='0' * 64), patch.object(
                        bundles, '_observe', side_effect=mutate):
                    with self.assertRaises(packages.DeclarationAttachmentConflictError):
                        bundles._observe_description_review_sweep_in_session(
                            db, schema='synthetic', draft_id=1, actor_id=1,
                            record_id=1, payload=request)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class SweepPgTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ReviewCompositionPgTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.sessions = self.fixture.sessions
        self.inner = self.fixture.fixture

    def _counts(self, action, document_count):
        real_preview = context_links.preview_context_description_link_in_session
        real_history = bundles._load_retained_history_in_session
        real_original = sources.verified_bytes
        with patch.object(context_links, 'preview_context_description_link_in_session',
                          wraps=real_preview) as previews, patch.object(
                bundles, '_load_retained_history_in_session',
                wraps=real_history) as histories, patch.object(
                sources, 'verified_bytes', wraps=real_original) as originals:
            result = action()
        self.assertEqual(previews.call_count, 0)
        self.assertEqual(histories.call_count, 4)
        self.assertEqual(originals.call_count, 4 * document_count)
        return result

    def _assert_caller_retains_dataset_lock(self, db, dataset_id):
        """A separate writer waits on the row locked by the caller's Session."""
        engine = self.inner.fixture.helper.helper.base.app_engine
        reader_pid = db.execute(text('SELECT pg_backend_pid()')).scalar_one()
        writer_started = Event()
        writer_info = {}
        def writer():
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL statement_timeout = '15000ms'"))
                writer_info['pid'] = connection.execute(
                    text('SELECT pg_backend_pid()')).scalar_one()
                writer_started.set()
                connection.execute(text(
                    'UPDATE record_datasets SET status=status WHERE id=:id'),
                    {'id': dataset_id})
            return True
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(writer)
            try:
                self.assertTrue(writer_started.wait(10))
                deadline = monotonic() + 5
                blockers = []
                with engine.connect() as observer:
                    while monotonic() < deadline:
                        blockers = observer.execute(
                            text('SELECT pg_blocking_pids(:pid)'),
                            {'pid': writer_info['pid']}).scalar_one()
                        if reader_pid in blockers:
                            break
                        if future.done():
                            break
                        sleep(0.05)
                self.assertIn(reader_pid, blockers)
                self.assertFalse(future.done())
            finally:
                db.rollback()
            self.assertTrue(future.result(timeout=20))

    def test_public_bundle_facts_composition_each_use_two_full_sweeps(self):
        entries = self.inner.four_reviews()
        selected = self.inner.bundle_payload(entries)
        with self.sessions() as db:
            actual_bundle = self._counts(lambda: bundles.observe_description_review_bundle_in_session(
                db, schema=self.inner.schema, draft_id=1, actor_id=1,
                record_id=self.inner.record_id, payload=selected), 1)
            actual_facts = self._counts(lambda: facts.preview_review_fact_policy_in_session(
                db, schema=self.inner.schema, draft_id=1, actor_id=1,
                record_id=self.inner.record_id, payload=selected), 1)
            self.assertEqual(actual_facts['review_bundle'], actual_bundle)
            self.assertEqual(actual_facts['result_sha256'], sources.artifact_digest({
                key: value for key, value in actual_facts.items() if key != 'result_sha256'}))
            request = self.fixture.request_for(db, entries)
            actual_composition = self._counts(lambda: composition.preview_review_composition_in_session(
                db, schema=self.inner.schema, draft_id=1, actor_id=1,
                record_id=self.inner.record_id, payload=request), 1)
            self.assertEqual(actual_composition['review_policy_preview'], actual_facts)
            self.assertEqual(actual_composition['proposed_wording'],
                             'original; Model: original; Material: original')
            self.assertEqual(actual_composition['result_sha256'], sources.artifact_digest({
                key: value for key, value in actual_composition.items() if key != 'result_sha256'}))
            baseline = _pinned_baseline_modules()
            if baseline is not None:
                kwargs = {'schema': self.inner.schema, 'draft_id': 1,
                          'actor_id': 1, 'record_id': self.inner.record_id}
                self.assertEqual(
                    baseline['description_review_bundle.py']
                    .observe_description_review_bundle_in_session(
                        db, payload=selected, **kwargs), actual_bundle)
                self.assertEqual(
                    baseline['description_review_facts.py']
                    .preview_review_fact_policy_in_session(
                        db, payload=selected, **kwargs), actual_facts)
                self.assertEqual(
                    baseline['description_review_composition.py']
                    .preview_review_composition_in_session(
                        db, payload=request, **kwargs), actual_composition)
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
        # The prior Session (including old baseline wrappers) is closed. This
        # fresh caller gets locks from the optimized entry point alone.
        with self.sessions() as lock_db:
            locked_preview = composition.preview_review_composition_in_session(
                lock_db, schema=self.inner.schema, draft_id=1, actor_id=1,
                record_id=self.inner.record_id, payload=request)
            self.assertEqual(locked_preview, actual_composition)
            self._assert_caller_retains_dataset_lock(lock_db, actual_bundle['dataset_id'])

    def test_missing_or_unreadable_original_is_controlled_for_all_public_entries(self):
        entries = self.inner.four_reviews()
        selected = self.inner.bundle_payload(entries)
        with self.sessions() as db:
            request = self.fixture.request_for(db, entries)
            kwargs = {'schema': self.inner.schema, 'draft_id': 1,
                      'actor_id': 1, 'record_id': self.inner.record_id}
            actions = (
                lambda: bundles.observe_description_review_bundle_in_session(
                    db, payload=selected, **kwargs),
                lambda: facts.preview_review_fact_policy_in_session(
                    db, payload=selected, **kwargs),
                lambda: composition.preview_review_composition_in_session(
                    db, payload=request, **kwargs),
            )
            for error_type in (FileNotFoundError, PermissionError):
                for action in actions:
                    with self.subTest(error=error_type.__name__, action=action):
                        with patch.object(sources, 'verified_bytes',
                                          side_effect=error_type('synthetic original unavailable')) as read:
                            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                                action()
                            self.assertGreaterEqual(read.call_count, 1)
                        self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_private_context_witness_drift_blocks_even_when_public_bundle_matches(self):
        entries = self.inner.four_reviews()
        with self.sessions() as db:
            request = self.fixture.request_for(db, entries)
            real_sweep = bundles._observe_description_review_sweep_in_session
            count = 0
            public_first = None
            def altered_second(*args, **kwargs):
                nonlocal count, public_first
                count += 1
                witnessed = real_sweep(*args, **kwargs)
                if count == 1:
                    public_first = witnessed.public_bundle
                if count == 2:
                    self.assertEqual(public_first, witnessed.public_bundle)
                    return replace(witnessed, initial_context={
                        **witnessed.initial_context, '_synthetic_context_drift': True})
                return witnessed
            with patch.object(bundles, '_observe_description_review_sweep_in_session',
                              side_effect=altered_second):
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    composition.preview_review_composition_in_session(
                        db, schema=self.inner.schema, draft_id=1, actor_id=1,
                        record_id=self.inner.record_id, payload=request)
            self.assertEqual(count, 2)
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
            self.assertEqual(self.fixture.preview(db, request)['state'],
                             'editorial_candidate_requires_review')


if __name__ == '__main__':
    unittest.main()
