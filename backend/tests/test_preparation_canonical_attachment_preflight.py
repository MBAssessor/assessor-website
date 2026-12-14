"""Canonical recipe adapter: real private DB ownership, mocked bounded file I/O."""
from copy import deepcopy
from hashlib import sha256
import json
from types import SimpleNamespace
from uuid import uuid4
import unittest
from unittest.mock import patch

from sqlalchemy import text
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import attachment_bundle as bundle
from app.domain.preparation import attachment_preflight as preflight
from app.services import exporter_archive, record_xml_artifacts
from app.models import OrderDraft
import test_preparation_attachment_preflight as legacy


class CanonicalAttachmentPreflightTests(unittest.TestCase):
    def setUp(self):
        self.helper = legacy.PreparationAttachmentPreflightTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.helper.set_canonical_references()
        with patch.object(packages, 'SessionLocal', self.fixture.sessions):
            packages.save_attachment_plan(1, 1, self.helper.selection())
        with self.fixture.sessions() as db:
            self.record = dict(db.execute(text('SELECT * FROM records WHERE id=:id'),
                                {'id': self.helper.record_id}).mappings().one())
            row = db.execute(text('SELECT * FROM record_datasets WHERE record_id=:id '
                                  'ORDER BY version_no DESC LIMIT 1'),
                             {'id': self.helper.record_id}).mappings().one()
            self.tree = json.loads(row['dataset_json'])['metadata']['declaration_template']
            draft = db.get(OrderDraft, 1)
            self.stored, self.plan = packages._plan(draft, list(db.query(preflight.DraftDocument).all()))
            self.observed = {'record': {'record_id': self.record['id'], 'latest_dataset_id': row['id'],
                'dataset_sha256': row['dataset_sha256'], 'latest_version_no': row['version_no'],
                'lrn': self.record['lrn'], 'mrn': None, 'archived': False, 'status': 'draft'},
                'source_current': True, 'source_fingerprint': 'a'*64, 'registry_revision': 4,
                'registry_sha256': 'b'*64, 'policy': {'current': True, 'plan_fingerprint': self.stored['fingerprint']},
                'xml': {'metadata_current': True, 'xsd_valid': True, 'xml_sha256': sha256(b'base').hexdigest()}}
            self.fp = packages._digest({'contract_version': 1, 'draft_id': 1, 'client_id': 1,
                                       'observed': self.observed})
            self.job = str(uuid4()); self.output = b'%PDF-synthetic'; self.full = b'full-package-synthetic'
            self.entries = [{'job_id': self.job, 'part_number': 1, 'part_count': 1,
                'document_id': 1, 'pages': [1], 'size': len(self.output), 'sha256': sha256(self.output).hexdigest(),
                'source_sha256': 'c'*64, 'reference_indices': [1], 'name': 'attachment-01-part-1.pdf'}]
            manifest = {'scope': bundle.SCOPE, 'policy': bundle.POLICY, 'state': 'prepared_review',
                'draft_id': 1, 'client_id': 1, 'record_id': self.record['id'], 'dataset_id': row['id'],
                'dataset_sha256': row['dataset_sha256'], 'version_no': row['version_no'],
                'lrn': self.record['lrn'], 'approved': False, 'can_send': False, 'created_by': 999,
                'binding_fingerprint': self.fp, 'source_fingerprint': 'a'*64,
                'registry_revision': 4, 'registry_sha256': 'b'*64, 'plan_fingerprint': self.stored['fingerprint'],
                'base_XML_sha256': sha256(b'base').hexdigest(), 'attachment_mime': bundle.PDF_MIME_TYPE,
                'mime_codelist': bundle.MIME_CODELIST, 'numbering_policy': packages.attachment_numbering.POLICY,
                'numbering': packages.attachment_numbering.numbering_map(self.plan),
                'parts': self.entries, 'part_count': 1, 'XML_size': len(self.full),
                'XML_sha256': sha256(self.full).hexdigest(), 'schema_sha256': {'test': 'd'*64}, 'XSD_valid': True}
            item = {'request_id': str(uuid4()), 'intent_sha256': 'e'*64,
                    'binding_fingerprint': self.fp, 'manifest': manifest}
            item['receipt_sha256'] = packages._digest(item)
            draft.extracted_data = {**draft.extracted_data, bundle.KEY: {'version': 1, 'items': [item]}}
            db.commit()
        self.observe = self.enterContext(patch.object(bundle.binding, '_observe', return_value=self.observed))
        self.enterContext(patch.object(bundle, '_parts', return_value=self.entries))
        self.jobs = {'jobs': [{'job_id': self.job, 'client_id': 1, 'draft_id': 1}]}
        self.event = {'state': 'needs_review', 'details': {'parts': [{'scan': {
            'status': 'CLEAN', 'output_sha256': self.entries[0]['sha256']}, 'manifest': {
            'output_sha256': self.entries[0]['sha256'], 'output_size': len(self.output)}}]}}
        self.enterContext(patch.object(bundle.jobs, '_load', return_value=self.jobs))
        self.enterContext(patch.object(bundle.jobs, '_latest', return_value=self.event))
        self.read = self.enterContext(patch.object(bundle.jobs, '_read_output', return_value=self.output))
        self.enterContext(patch.object(record_xml_artifacts, 'load_bytes', return_value=(b'base', {}, {})))
        self.assemble = self.enterContext(patch.object(bundle, '_assemble', side_effect=self.assembly))
        self.legacy = self.enterContext(patch.object(packages, '_verified_package', side_effect=AssertionError('legacy fallback')))

    def assembly(self, xml, plan, entries, read):
        self.assertEqual(read(entries[0]), self.output)
        return self.full, {'valid': True, 'schema_sha256': {'test': 'd'*64}}

    def inspect(self, actor=1, tree=None):
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            return preflight.inspect_attachment_preflight_in_session(db, draft, 1,
                self.record, self.tree if tree is None else tree, actor_user_id=actor)

    def test_current_recipe_is_prepared_only_and_read_only(self):
        with self.fixture.sessions() as db:
            before = (db.get(OrderDraft, 1).extracted_data,
                      db.execute(text('SELECT count(*) FROM audit_log')).scalar_one())
        result = self.inspect()
        self.assertEqual(result['state'], 'matched')
        self.assertEqual(result['package']['state'], 'prepared')
        self.assertTrue(result['package']['bytes_reverified_now'])
        self.assertFalse(result['package']['approved'] or result['ready_for_submission']
                         or result['package']['fresh_AV_scan'] or result['changed'])
        self.assertEqual(self.observe.call_args.args[4], 1)  # current actor, not created_by=999
        with self.fixture.sessions() as db:
            after = (db.get(OrderDraft, 1).extracted_data,
                     db.execute(text('SELECT count(*) FROM audit_log')).scalar_one())
        self.assertEqual(before, after)

    def test_missing_current_actor_never_uses_recipe_author(self):
        result = self.inspect(actor=None)
        self.assertEqual(result['state'], 'unavailable')
        self.assertIn('attachment_package_unavailable', result['issues'])
        self.observe.assert_not_called(); self.read.assert_not_called()

    def test_foreign_actor_is_rejected_before_file_reads(self):
        result = self.inspect(actor=2)
        self.assertEqual(result['state'], 'unavailable')
        self.read.assert_not_called()

    def test_stale_context_keeps_recipe_visible_but_never_approved_or_legacy_fallback(self):
        self.observed['registry_revision'] = 5
        result = self.inspect()
        self.assertEqual(result['state'], 'mismatch')
        self.assertEqual(result['package']['state'], 'stale')
        self.assertIn('attachment_bundle_stale', result['issues'])
        self.read.assert_not_called(); self.legacy.assert_not_called()

    def test_changed_tree_and_wrong_scan_fail_closed(self):
        changed = deepcopy(self.tree); changed['text'] = 'changed'
        self.assertEqual(self.inspect(tree=changed)['state'], 'unavailable')
        self.read.assert_not_called()
        self.event['details']['parts'][0]['scan']['status'] = 'INFECTED'
        self.assertEqual(self.inspect()['state'], 'unavailable')
        self.read.assert_not_called()

    def test_changed_bytes_or_XSD_output_never_match(self):
        with patch.object(bundle, '_assemble', return_value=(b'changed', {'valid': True, 'schema_sha256': {}})):
            result = self.inspect()
        self.assertEqual(result['state'], 'unavailable')

    def test_archive_contract_requires_authoritative_ready_binding(self):
        refs = [{'kind': 'supporting', 'code': '9L32', 'number': 'MT', 'path': '/Declaration/GoodsShipment[1]/SupportingDocument[1]'}]
        with patch.object(exporter_archive, 'check', return_value={'ready': False, 'binding': None}):
            self.assertEqual(preflight._archive_references(None, 1, self.tree, refs), ([], None))
        with patch.object(exporter_archive, 'check', return_value={'ready': True, 'binding': {'contract_sha256': 'a'*64}}):
            allowed, proof = preflight._archive_references(None, 1, self.tree, refs)
        self.assertEqual(allowed, refs); self.assertEqual(proof['contract_sha256'], 'a'*64)

    def test_new_dataset_stales_recipe_but_preserves_source_guard(self):
        from app.domain.preparation.reference_apply import _unchanged_source_context
        def context(result):
            return {'initial_source_freshness': {'state': 'current'},
                    'form_inspection': {'classifier_checks': {'on': '2026-11-02'}},
                    'attachment_preflight': result}
        first = self.inspect()
        self.assertEqual(first['state'], 'matched')
        with self.fixture.sessions() as db:
            row = db.execute(text('SELECT * FROM record_datasets WHERE record_id=:rid '
                                  'ORDER BY version_no DESC LIMIT 1'),
                             {'rid': self.record['id']}).mappings().one()
            new_id = db.execute(text('INSERT INTO record_datasets(record_id,version_no,dataset_json,'
                                    "dataset_sha256,status) VALUES(:rid,:ver,:data,:sha,'draft') RETURNING id"),
                               {'rid': self.record['id'], 'ver': row['version_no']+1,
                                'data': row['dataset_json'], 'sha': row['dataset_sha256']}).scalar_one()
            db.commit()
        self.observed['record'].update(latest_dataset_id=new_id, latest_version_no=row['version_no']+1)
        # New output version is not granted a package or approval by the guard.
        after = self.inspect()
        self.assertEqual(after['state'], 'mismatch')
        self.assertEqual(after['package']['state'], 'stale')
        self.assertFalse(after['ready_for_submission'] or after['package']['approved'])
        self.assertEqual(_unchanged_source_context(context(first)), _unchanged_source_context(context(after)))
        self.observed['policy']['plan_fingerprint'] = '9'*64
        changed = self.inspect()
        self.assertNotEqual(_unchanged_source_context(context(first)), _unchanged_source_context(context(changed)))


class CanonicalSourceGuardTests(unittest.TestCase):
    def test_source_and_archive_changes_are_never_hidden_as_output_currentness(self):
        from app.domain.preparation.reference_apply import _unchanged_source_context
        report = {'initial_source_freshness': {'state': 'current'},
            'form_inspection': {'classifier_checks': {'on': '2026-11-02'}},
            'attachment_preflight': {'plan': {'fingerprint': 'p'}, 'plan_references': [], 'identity': {},
                'exporter_archive_binding': {'contract_sha256': 'confirmed'},
                'package': {'kind': bundle.SCOPE, 'state': 'prepared', 'receipt_sha256': 'receipt',
                    'manifest_sha256': 'manifest', 'dataset_id': 1, 'dataset_sha256': 'saved',
                    'binding_fingerprint': 'binding', 'source_context_sha256': 'source'}}}
        before = _unchanged_source_context(report)
        for key in ('source_context_sha256', 'receipt_sha256', 'manifest_sha256'):
            changed = deepcopy(report); changed['attachment_preflight']['package'][key] = 'changed'
            self.assertNotEqual(before, _unchanged_source_context(changed))
        changed = deepcopy(report); changed['attachment_preflight']['exporter_archive_binding']['contract_sha256'] = 'changed'
        self.assertNotEqual(before, _unchanged_source_context(changed))

    def test_expected_output_invalidation_never_grants_current_package(self):
        from app.domain.preparation.reference_apply import _unchanged_source_context
        report = {'initial_source_freshness': {}, 'form_inspection': {'classifier_checks': {}},
                  'attachment_preflight': {'plan': None, 'plan_references': [], 'identity': {},
                    'package': {'kind': bundle.SCOPE, 'state': 'prepared', 'source_context_sha256': 'same'}}}
        changed = deepcopy(report)
        changed['attachment_preflight']['package'].update(state='stale', bytes_reverified_now=False,
            current_binding_fingerprint='new_output', approved=False, ready_for_submission=False)
        self.assertEqual(_unchanged_source_context(report), _unchanged_source_context(changed))
        self.assertEqual(changed['attachment_preflight']['package']['state'], 'stale')


if __name__ == '__main__':
    unittest.main()
