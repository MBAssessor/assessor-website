"""Actual saved-item/source linkage previews; no write or semantic approval."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from sqlalchemy import select, event
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_links as links, description_sources as sources
from app.models.document_ingest import DocumentIngest
from app.models import DraftDocument
import test_preparation_form_preflight as fixtures


class DescriptionLinkTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormPreflightTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.record_id = self.helper.record_id
        def number(data):
            ship = next(n for n in data['metadata']['declaration_template']['children'] if n['tag'] == 'GoodsShipment')
            item = next(n for n in ship['children'] if n['tag'] == 'GoodsItem')
            next(n for n in item['children'] if n['tag'] == 'goodsItemNumber')['text'] = '1'
        self.helper.modify_latest(number, version=2)
        artifact = {'method': 'pdf_text', 'text': 'Model A123 material steel', 'warnings': []}
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.extraction = artifact
            self.source = {'document_id': 1, 'expected_original_sha256': job.sha256,
                'expected_extraction_sha256': sources.artifact_digest(artifact),
                'start': 0, 'end': 25, 'quote': artifact['text'], 'literal': 'steel'}
            db.commit()
        with self.fixture.sessions() as db:
            proof = sources.verify_text_evidence_in_session(db, draft_id=1, actor_user_id=1, payload=self.source)
        target = self.targets()
        self.payload = {'expected_dataset_id': target['dataset_id'], 'expected_dataset_sha256': target['dataset_sha256'],
            'expected_preflight_fingerprint': target['preflight_fingerprint'], 'target_goods_item_number': 1,
            'expected_target_sha256': target['targets'][0]['target_sha256'],
            'expected_content_receipt_sha256': proof['receipt_sha256'], 'property': 'material',
            'claimed_source_kind': 'manufacturer_spec', 'evidence': {'kind': 'text', 'request': self.source}}

    def targets(self):
        return links.inspect_description_targets(1, 1, self.record_id)

    def preview(self, payload=None, actor=1, record_id=None):
        return links.preview_description_link(1, actor, record_id or self.record_id,
                                              self.payload if payload is None else payload)

    def test_actual_item_and_content_are_bound_read_only_without_semantic_approval(self):
        writes = []
        def capture(_c, _cur, sql, _p, _ctx, _many):
            if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'REPLACE')):
                writes.append(sql)
        event.listen(self.fixture.engine, 'before_cursor_execute', capture)
        try:
            report = self.preview()
            self.assertEqual(report, self.preview())
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', capture)
        self.assertEqual(writes, [])
        self.assertEqual(report['target']['goods_item_number'], 1)
        self.assertEqual(report['target']['path'], '/Declaration/GoodsShipment[1]/GoodsItem[1]')
        self.assertEqual(report['content']['literal'], 'steel')
        self.assertTrue(report['content']['content_verified'])
        for flag in ('same_item_verified', 'source_role_verified', 'semantic_fact_verified', 'source_evidence_verified',
                     'approved', 'changed', 'eligible_for_mapping', 'business_rules_checked', 'ready_for_submission', 'handoff_available'):
            self.assertIs(report[flag], False)

    def test_tenant_and_unlinked_record_checked_before_source_read(self):
        with patch.object(sources, 'verify_text_evidence_in_session') as read:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.preview(actor=2)
            with self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.preview(record_id=999)
            read.assert_not_called()

    def test_each_optimistic_binding_rejects_stale_value(self):
        for key, value in [('expected_dataset_id', 999), ('expected_dataset_sha256', 'a' * 64),
                           ('expected_preflight_fingerprint', 'a' * 64), ('target_goods_item_number', 2),
                           ('expected_target_sha256', 'a' * 64), ('expected_content_receipt_sha256', 'a' * 64)]:
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview(dict(self.payload, **{key: value}))

    def test_new_dataset_version_requires_new_link_preview(self):
        self.helper.modify_latest(lambda data: data['metadata'].update(source_name='new'), version=3)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.preview()

    def test_duplicate_item_number_cannot_select_arbitrary_item(self):
        def duplicate(data):
            ship = next(n for n in data['metadata']['declaration_template']['children'] if n['tag'] == 'GoodsShipment')
            ship['children'].append(deepcopy(next(n for n in ship['children'] if n['tag'] == 'GoodsItem')))
        self.helper.modify_latest(duplicate, version=3)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.targets()

    def test_source_drift_between_preparation_and_link_is_rejected(self):
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.extraction = dict(job.extraction, text=job.extraction['text'] + ' changed')
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.preview()

    def test_changes_during_preview_are_rechecked(self):
        real = sources.verify_text_evidence_in_session
        calls = []
        def verify(*args, **kwargs):
            proof = real(*args, **kwargs)
            calls.append(True)
            if len(calls) == 2:
                proof['receipt_sha256'] = 'b' * 64
            return proof
        with patch.object(sources, 'verify_text_evidence_in_session', side_effect=verify):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview()
        self.assertEqual(len(calls), 2)

    def test_new_dataset_during_final_content_verification_is_rejected(self):
        real = sources.verify_text_evidence_in_session
        calls = []
        def verify(*args, **kwargs):
            proof = real(*args, **kwargs)
            calls.append(True)
            if len(calls) == 2:
                self.helper.modify_latest(lambda data: data['metadata'].update(source_name='raced'), version=3)
            return proof
        with patch.object(sources, 'verify_text_evidence_in_session', side_effect=verify):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview()
        self.assertEqual(len(calls), 2)

    def test_property_specific_slot_fingerprints_and_no_source_role_inference(self):
        one = self.preview()
        two = self.preview(dict(self.payload, property='specification', attribute='material-grade'))
        three = self.preview(dict(self.payload, claimed_source_kind='invoice'))
        self.assertNotEqual(one['fingerprint'], two['fingerprint'])
        self.assertNotEqual(one['fingerprint'], three['fingerprint'])
        self.assertEqual(three['state'], 'awaiting_correspondence_and_source_role_review')

    def test_strict_nested_input_cannot_inject_approval_or_model_identity(self):
        for changes in ({'approved': True}, {'target_goods_item_number': True}, {'model': 'A123'},
                        {'attribute': 'other'}, {'property': 'specification'}):
            with self.assertRaises(ValidationError):
                self.preview(dict(self.payload, **changes))
        dto = links.DescriptionLinkIn.model_validate(self.payload)
        dto.evidence.request.literal = 'plastic'
        with self.assertRaises(ValidationError):
            self.preview(dto)

    def test_exact_cell_selection_reaches_same_saved_item_without_approval(self):
        from test_preparation_invoice_lines import row
        artifact = {'method': 'xlsx_cells', 'text': 'other text', 'warnings': [],
                    'structured_rows': [row(2, ['A123', 'steel'])], 'structured_rows_limited': False}
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).filename = 'synthetic.xlsx'
            db.scalar(select(DocumentIngest)).extraction = artifact
            db.commit()
        request = {'document_id': 1, 'expected_original_sha256': self.source['expected_original_sha256'],
                   'expected_extraction_sha256': sources.artifact_digest(artifact),
                   'source': {'kind': 'xlsx', 'sheet': 'Invoice', 'row': 2}, 'column': 2,
                   'quote': 'steel', 'literal': 'steel'}
        with self.fixture.sessions() as db:
            content = sources.verify_cell_evidence_in_session(db, draft_id=1, actor_user_id=1, payload=request)
        target = self.targets()
        payload = dict(self.payload, expected_dataset_id=target['dataset_id'],
                       expected_dataset_sha256=target['dataset_sha256'],
                       expected_preflight_fingerprint=target['preflight_fingerprint'],
                       expected_target_sha256=target['targets'][0]['target_sha256'],
                       expected_content_receipt_sha256=content['receipt_sha256'],
                       evidence={'kind': 'cell', 'request': request})
        result = self.preview(payload)
        self.assertEqual(result['content']['location']['coordinate'], 'B2')
        self.assertEqual(result['target']['goods_item_number'], 1)
        self.assertFalse(result['approved'])
