"""Controlled draft Apply tests; PostgreSQL cases use only private synthetic fixtures."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from threading import Event, local
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import os
import unittest

from pydantic import ValidationError
from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_apply as applies
from app.domain.preparation import description_choices as choices
from app.domain.preparation import description_links as links
from app.domain.preparation import description_sources as sources
from app.domain.preparation import form_preflight, mass_proposal
from app.models import OrderDraft
import test_preparation_description_choices as fixture_module


def dto(**changes):
    result = {'contract_version': 1, 'request_id': str(uuid4()),
              'expected_revision': 0, 'expected_choice_receipt_sha256': 'a' * 64,
              'expected_composition_sha256': 'b' * 64, 'expected_dataset_id': 1,
              'expected_dataset_sha256': 'c' * 64,
              'expected_preflight_fingerprint': 'd' * 64,
              'target_goods_item_number': 1, 'expected_target_sha256': 'e' * 64,
              'reviewed_overwrite': True, 'reason': 'Reviewed exact description overwrite'}
    result.update(changes)
    return result


class ApplyStaticTests(unittest.TestCase):
    def test_strict_input_and_mutated_prevalidated_object(self):
        accepted = applies.DescriptionApplyIn.model_validate(dto())
        self.assertEqual(accepted.expected_revision, 0)
        for payload in (dto(contract_version=True), dto(expected_revision=True),
                        dto(expected_revision=21), dto(request_id='not-a-uuid'),
                        dto(expected_dataset_id=True), dto(reviewed_overwrite=False),
                        dto(reviewed_overwrite=1), dto(reason='ab'),
                        dto(reason='unsafe\u202eformat'), dto(reason='x' * 1001),
                        dto(expected_choice_receipt_sha256='A' * 64), dto(text='forbidden')):
            with self.subTest(payload=repr(payload)[:90]), self.assertRaises(ValidationError):
                applies.DescriptionApplyIn.model_validate(payload)
        accepted.expected_choice_receipt_sha256 = 'bad'
        with self.assertRaises(ValidationError):
            applies.DescriptionApplyIn.model_validate(accepted)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ApplyPgTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture_module.ChoicePgTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.sessions = self.fixture.sessions
        self.schema = self.fixture.schema
        self.record_id = self.fixture.record_id
        self.ingest_id = self.fixture.ingest_id
        self.engine = self.fixture.engine
        base = self.fixture.fixture.fixture.fixture.helper.helper.base
        # The inherited read-only fixture deliberately withholds saved-version
        # writes. Grant only the operation's needed rights in this disposable
        # synthetic schema; source/history grants remain unchanged.
        with base.engine.begin() as connection:
            connection.exec_driver_sql(
                f'GRANT INSERT ON "{self.schema}".record_datasets TO "{base.app}"')
            connection.exec_driver_sql(
                f'GRANT USAGE ON SEQUENCE "{self.schema}".record_datasets_id_seq '
                f'TO "{base.app}"')
        self.choice = self.fixture.record()['entries'][0]
        with self.sessions() as db:
            report, targets = links._context(db, 1, 1, self.record_id)
        target = next(item for item in targets
                      if item['goods_item_number'] ==
                      self.choice['observation']['target_goods_item_number'])
        self.payload = dto(expected_choice_receipt_sha256=self.choice['receipt_sha256'],
            expected_composition_sha256=self.choice['observation']['composition_result_sha256'],
            expected_dataset_id=report['dataset_id'],
            expected_dataset_sha256=report['dataset_sha256'],
            expected_preflight_fingerprint=report['fingerprint'],
            target_goods_item_number=target['goods_item_number'],
            expected_target_sha256=target['target_sha256'])

    def apply(self, payload=None, *, actor_id=1, record_id=None):
        with patch.object(packages, 'SessionLocal', self.sessions):
            return applies.apply_description_choice(
                self.schema, 1, actor_id,
                self.record_id if record_id is None else record_id,
                self.payload if payload is None else payload)

    def stored(self):
        with self.sessions() as db:
            draft = deepcopy(db.get(OrderDraft, 1).extracted_data)
            rows = [dict(row) for row in db.execute(text(
                'SELECT id,version_no,dataset_json,dataset_sha256,status '
                'FROM record_datasets WHERE record_id=:id ORDER BY version_no'),
                {'id': self.record_id}).mappings().all()]
            audit = db.execute(text("SELECT count(*) FROM audit_log WHERE "
                "event_type='preparation_description_choice_applied'")).scalar_one()
        return draft, rows, audit

    def test_single_leaf_delta_historical_retry_and_corrupt_receipt(self):
        before_draft, before_rows, before_audit = self.stored()
        result = self.apply()
        self.assertIs(result['changed'], True)
        self.assertIs(result['replayed'], False)
        self.assertIs(result['template_review_required'], True)
        for key in ('approved', 'business_rules_checked', 'ready_for_submission',
                    'handoff_available'):
            self.assertIs(result[key], False)
        self.assertIsNone(result['approved_final_text'])
        after_draft, after_rows, after_audit = self.stored()
        self.assertEqual(len(after_rows), len(before_rows) + 1)
        self.assertEqual(after_rows[:-1], before_rows)
        self.assertEqual(after_audit, before_audit + 1)
        for key, value in before_draft.items():
            self.assertEqual(after_draft[key], value)
        old = form_preflight._dataset(before_rows[-1]['dataset_json'],
                                       before_rows[-1]['dataset_sha256'])
        new = form_preflight._dataset(after_rows[-1]['dataset_json'],
                                       after_rows[-1]['dataset_sha256'])
        self.assertEqual(old['goods_items'], new['goods_items'])
        self.assertIs(new['metadata']['template_review_required'], True)
        proof = new['metadata'][applies.PROOF_KEY]
        self.assertEqual(proof['choice_receipt_sha256'], self.choice['receipt_sha256'])
        old_nodes, _ = mass_proposal._targets(old['metadata']['declaration_template'])
        new_nodes, _ = mass_proposal._targets(new['metadata']['declaration_template'])
        number = self.payload['target_goods_item_number']
        old_text = form_preflight._leaf(old_nodes[number], ('descriptionOfGoods',), 'GoodsItem')
        new_text = form_preflight._leaf(new_nodes[number], ('descriptionOfGoods',), 'GoodsItem')
        self.assertNotEqual(old_text, new_text)
        self.assertEqual(new_text, self.fixture.preview['proposed_wording'])
        expected = deepcopy(old)
        expected_nodes, _ = mass_proposal._targets(expected['metadata']['declaration_template'])
        next(child for child in expected_nodes[number]['children']
             if child['tag'] == 'descriptionOfGoods')['text'] = new_text
        expected['metadata'][applies.PROOF_KEY] = proof
        expected['metadata']['template_review_required'] = True
        self.assertEqual(new, expected)
        with patch.object(sources, 'verified_bytes') as original:
            replay = self.apply()
            original.assert_not_called()
        self.assertIs(replay['replayed'], True)
        self.assertIs(replay['changed'], False)
        self.assertEqual(self.stored()[2], before_audit + 1)
        with self.sessions() as db:
            draft = db.get(OrderDraft, 1)
            baseline = deepcopy(draft.extracted_data)
            reviews = choices.reviews._ledger(draft, self.choice['client_id'], self.schema)
            choice_ledger = choices._ledger(draft, self.choice['client_id'], self.schema, reviews)
            for mutation in ('source_dataset', 'choice_wording', 'bool_version',
                             'bool_review', 'numeric_false'):
                saved = deepcopy(baseline)
                item = saved[applies.KEY]['entries'][0]
                proof = item['proof']
                if mutation == 'source_dataset':
                    proof['source_dataset_id'] = 999
                elif mutation == 'choice_wording':
                    # Rehash the whole stored Apply receipt as if a different
                    # result literal had been inserted for the real choice.
                    proof['wording_sha256'] = '0' * 64
                elif mutation == 'bool_version':
                    proof['contract_version'] = True
                elif mutation == 'bool_review':
                    proof['reviewed_overwrite'] = 1
                elif mutation == 'numeric_false':
                    proof['business_rules_checked'] = 0
                item['receipt_sha256'] = sources.artifact_digest({
                    key: value for key, value in item.items() if key != 'receipt_sha256'})
                fake = SimpleNamespace(id=1, extracted_data=saved)
                with self.subTest(mutation=mutation), self.assertRaises(
                        packages.DeclarationAttachmentConflictError):
                    applies._ledger(fake, self.choice['client_id'], self.schema,
                                    reviews, choice_ledger)
        # An authorized later saved edit does not turn an exact UUID retry into
        # a new Apply or a statement that the historical result is still current.
        later = deepcopy(new)
        later_nodes, _ = mass_proposal._targets(later['metadata']['declaration_template'])
        next(child for child in later_nodes[number]['children']
             if child['tag'] == 'descriptionOfGoods')['text'] = 'Later synthetic saved edit'
        later_raw = json.dumps(later, ensure_ascii=False, sort_keys=True, allow_nan=False)
        later_sha = hashlib.sha256(later_raw.encode('utf-8')).hexdigest()
        with self.engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO record_datasets(record_id,version_no,dataset_json,dataset_sha256,"
                "status,created_at,created_by_user_id) "
                "VALUES(:rid,:v,:data,:sha,'draft',:now,1)"),
                {'rid': self.record_id, 'v': result['version_no'] + 1,
                 'data': later_raw, 'sha': later_sha,
                 'now': datetime.now(timezone.utc)})
        with patch.object(sources, 'verified_bytes') as original:
            historical = self.apply()
            original.assert_not_called()
        self.assertIs(historical['replayed'], True)
        self.assertIs(historical['changed'], False)
        self.assertEqual(historical['dataset_id'], result['dataset_id'])
        self.assertNotEqual(historical['dataset_sha256'], later_sha)
        self.assertEqual(self.stored()[2], before_audit + 1)

    def test_auth_bad_intent_foreign_and_stale_choice(self):
        before_count = len(self.stored()[1])
        with patch.object(sources, 'verified_bytes') as original:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.apply({'invalid': True}, actor_id=2)
            with self.assertRaises((packages.DeclarationAttachmentValidationError,
                                    packages.DeclarationAttachmentConflictError,
                                    packages.DeclarationAttachmentNotFoundError)):
                self.apply({'invalid': True}, record_id=self.record_id + 999)
            original.assert_not_called()
        for changes in ({'expected_revision': 1},
                        {'expected_choice_receipt_sha256': '0' * 64},
                        {'expected_target_sha256': '0' * 64},
                        {'expected_dataset_sha256': '0' * 64}):
            with self.subTest(changes=changes), self.assertRaises(
                    packages.DeclarationAttachmentConflictError):
                self.apply({**self.payload, **changes})
        with self.engine.begin() as conn:
            conn.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                         {'v': 'synthetic-apply-stale', 'id': self.ingest_id})
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.apply()
        with self.engine.begin() as conn:
            conn.execute(text('UPDATE document_ingests SET scanner_version=NULL WHERE id=:id'),
                         {'id': self.ingest_id})
        self.assertEqual(len(self.stored()[1]), before_count)

    def test_post_insert_source_drift_and_audit_insert_failure_roll_back(self):
        before = self.stored()
        original = applies._checked_source_only
        calls = 0
        def change_on_post_insert(db, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                db.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),
                           {'v': 'synthetic-post-insert-drift', 'id': self.ingest_id})
            return original(db, **kwargs)
        with patch.object(applies, '_checked_source_only', side_effect=change_on_post_insert):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.apply()
        self.assertEqual(calls, 2)
        self.assertEqual(self.stored(), before)
        with self.sessions() as db:
            self.assertIsNone(db.execute(text(
                'SELECT scanner_version FROM document_ingests WHERE id=:id'),
                {'id': self.ingest_id}).scalar_one())
        with self.sessions() as db:
            path = Path(db.execute(text(
                'SELECT storage_path FROM document_ingests WHERE id=:id'),
                {'id': self.ingest_id}).scalar_one())
        original_bytes = path.read_bytes()
        calls = 0
        def corrupt_original_after_insert(db, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                path.write_bytes(original_bytes + b'synthetic post-insert tamper')
            return original(db, **kwargs)
        try:
            with patch.object(applies, '_checked_source_only',
                              side_effect=corrupt_original_after_insert):
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    self.apply()
        finally:
            path.write_bytes(original_bytes)
        self.assertEqual(calls, 2)
        self.assertEqual(path.read_bytes(), original_bytes)
        self.assertEqual(self.stored(), before)
        def rehash_older_valid_row(db, record_id):
            old = db.execute(text(
                'SELECT dataset_json FROM record_datasets '
                'WHERE record_id=:rid AND version_no=1'),
                {'rid': record_id}).scalar_one()
            changed = json.loads(old)
            changed['metadata']['synthetic_apply_history_probe'] = 'changed older row'
            raw = json.dumps(changed, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':'), allow_nan=False)
            digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
            db.execute(text('UPDATE record_datasets SET dataset_json=:raw,'
                            'dataset_sha256=:sha WHERE record_id=:rid AND version_no=1'),
                       {'raw': raw, 'sha': digest, 'rid': record_id})
        real_history = applies._history_manifest
        history_calls = 0
        def change_older_valid_row(db, record_id, current_row, **kwargs):
            nonlocal history_calls
            history_calls += 1
            if history_calls == 2:
                rehash_older_valid_row(db, record_id)
            return real_history(db, record_id, current_row, **kwargs)
        with patch.object(applies, '_history_manifest',
                          side_effect=change_older_valid_row):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.apply()
        self.assertEqual(history_calls, 2)
        self.assertEqual(self.stored(), before)
        real_composition = applies.composition.preview_review_composition_in_session
        composition_calls = 0
        def change_after_second_composition(db, **kwargs):
            nonlocal composition_calls
            result = real_composition(db, **kwargs)
            composition_calls += 1
            if composition_calls == 2:
                rehash_older_valid_row(db, self.record_id)
            return result
        with patch.object(applies.composition, 'preview_review_composition_in_session',
                          side_effect=change_after_second_composition):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.apply()
        self.assertEqual(composition_calls, 2)
        self.assertEqual(self.stored(), before)
        statements = []
        real_audit = packages.log_event_system
        def flushed_audit(db, *args, **kwargs):
            db.flush()
            return real_audit(db, *args, **kwargs)
        def fail_insert(_conn, _cur, statement, _params, _ctx, _many):
            upper = statement.lstrip().upper()
            if upper.startswith('UPDATE ORDER_DRAFTS'):
                statements.append('apply_ledger_update')
            if upper.startswith('INSERT INTO AUDIT_LOG'):
                statements.append('audit_insert')
                raise SQLAlchemyError('synthetic audit failure')
        event.listen(self.engine, 'before_cursor_execute', fail_insert)
        try:
            with patch.object(packages, 'log_event_system', side_effect=flushed_audit):
                with self.assertRaises(SQLAlchemyError):
                    self.apply()
        finally:
            event.remove(self.engine, 'before_cursor_execute', fail_insert)
        self.assertIn('apply_ledger_update', statements)
        self.assertIn('audit_insert', statements)
        self.assertEqual(self.stored(), before)

    def test_concurrent_same_uuid_one_version_and_audit(self):
        before_count = len(self.stored()[1])
        roles = local()
        first_locked, second_started, release_first = Event(), Event(), Event()
        pids = {}
        real_context = links._context
        def held_context(db, *args, **kwargs):
            role = roles.name
            pid = db.execute(text('SELECT pg_backend_pid()')).scalar_one()
            if role == 'B':
                db.execute(text("SET LOCAL lock_timeout = '180000ms'"))
                db.execute(text("SET LOCAL statement_timeout = '240000ms'"))
                pids['B'] = pid
                second_started.set()
            result = real_context(db, *args, **kwargs)
            if role == 'A' and 'A' not in pids:
                pids['A'] = pid
                first_locked.set()
                if not release_first.wait(30):
                    raise AssertionError('first Apply writer was not released')
            return result
        def writer(role):
            roles.name = role
            return applies.apply_description_choice(
                self.schema, 1, 1, self.record_id, self.payload)
        with patch.object(packages, 'SessionLocal', self.sessions), patch.object(
                links, '_context', side_effect=held_context):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(writer, 'A')
                try:
                    self.assertTrue(first_locked.wait(30))
                    second = pool.submit(writer, 'B')
                    self.assertTrue(second_started.wait(30))
                    deadline = monotonic() + 10
                    blockers = []
                    with self.engine.connect() as observer:
                        while monotonic() < deadline:
                            blockers = observer.execute(text('SELECT pg_blocking_pids(:pid)'),
                                {'pid': pids['B']}).scalar_one()
                            if pids['A'] in blockers or second.done():
                                break
                            sleep(0.05)
                    self.assertIn(pids['A'], blockers)
                    self.assertFalse(second.done())
                finally:
                    release_first.set()
                results = [first.result(timeout=600), second.result(timeout=600)]
        self.assertEqual(sum(item['changed'] for item in results), 1)
        self.assertEqual(sum(item['replayed'] for item in results), 1)
        self.assertEqual(len(self.stored()[1]), before_count + 1)
        self.assertEqual(self.stored()[2], 1)


if __name__ == '__main__':
    unittest.main()
