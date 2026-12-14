"""Exact Office sidecar locations; no semantic item/source-role approval."""
from copy import deepcopy
import io
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import select, event
from app.domain.preparation import description_sources as sources
from app.domain.declarations import attachment_packager as packages
from app.domain.drafts.text_extract import extract_clean_document
from app.models import DraftDocument
from app.models.document_ingest import DocumentIngest
import test_attachment_packages as fixtures
from test_preparation_invoice_lines import row


class DescriptionCellTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.artifact = {'method': 'xlsx_cells', 'text': 'Flattened text is not the selected cell',
            'warnings': [], 'structured_rows_limited': False,
            'structured_rows': [row(2, ['Pump A123', 'steel'])]}
        self.payload = {'document_id': 1, 'expected_original_sha256': 'a' * 64,
            'expected_extraction_sha256': sources.artifact_digest(self.artifact),
            'source': {'kind': 'xlsx', 'sheet': 'Invoice', 'row': 2}, 'column': 2,
            'quote': 'steel', 'literal': 'steel'}
        self.install(self.artifact)

    def install(self, artifact, filename='synthetic.xlsx'):
        self.artifact = deepcopy(artifact)
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.filename = filename
            job = db.scalar(select(DocumentIngest))
            job.extraction = deepcopy(artifact)
            self.payload['expected_original_sha256'] = doc.sha256
            self.payload['expected_extraction_sha256'] = sources.artifact_digest(artifact)
            db.commit()

    def verify(self, payload=None, actor=1):
        with self.fixture.sessions() as db:
            return sources.verify_cell_evidence_in_session(db, draft_id=1, actor_user_id=actor,
                                                           payload=self.payload if payload is None else payload)

    def blocked(self, payload=None):
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.verify(payload)

    def test_exact_sheet_row_column_is_read_only_and_deterministic(self):
        writes = []
        def capture(_c, _cur, sql, _p, _ctx, _many):
            if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'REPLACE')):
                writes.append(sql)
        event.listen(self.fixture.engine, 'before_cursor_execute', capture)
        try:
            report = self.verify()
            self.assertEqual(report, self.verify())
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', capture)
        self.assertEqual(writes, [])
        self.assertEqual(report['location'], {'kind': 'cell', 'source': self.payload['source'],
                                             'column': 2, 'coordinate': 'B2'})
        self.assertTrue(report['content_verified'])
        for flag in ('same_item_verified', 'source_role_verified', 'semantic_fact_verified',
                     'source_evidence_verified', 'approved', 'eligible_for_mapping',
                     'business_rules_checked', 'ready_for_submission', 'handoff_available'):
            self.assertIs(report[flag], False)

    def test_word_exact_part_table_row_column(self):
        word = {'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 2}
        artifact = dict(self.artifact, method='docx_xml', structured_rows_field_detection_version=2, structured_rows=[{'source': word,
            'structure_uncertain': False, 'cells': [{'column': 1, 'text': 'steel', 'kind': 'literal'}]}])
        self.install(artifact, 'synthetic.docx')
        self.payload.update(source=word, column=1)
        self.assertEqual(self.verify()['location'], {'kind': 'cell', 'source': word, 'column': 1})
        for key, value in [('part', 'word/header1.xml'), ('table', 2), ('row', 3)]:
            wrong = dict(word, **{key: value})
            self.blocked(dict(self.payload, source=wrong))
        artifact['structured_rows'][0]['structure_uncertain'] = True
        self.install(artifact, 'synthetic.docx')
        self.blocked()

    def test_legacy_word_without_field_detection_version_is_not_cell_proof(self):
        word = {'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 1}
        self.payload.update(source=word, column=1)
        for version in (None, True, 0, 1, 3, '2'):
            artifact = dict(self.artifact, method='docx_xml', structured_rows=[{'source': word,
                'structure_uncertain': False, 'cells': [{'column': 1, 'text': 'steel', 'kind': 'literal'}]}])
            if version is not None:
                artifact['structured_rows_field_detection_version'] = version
            self.install(artifact, 'legacy.docx')
            self.blocked()

    def test_word_field_outside_table_invalidates_part_table_proof(self):
        from zipfile import ZipFile
        xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body><w:p><w:r><w:fldChar w:fldCharType="begin"/>'
               '<w:instrText>INCLUDETEXT</w:instrText><w:fldChar w:fldCharType="separate"/></w:r></w:p>'
               '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>steel</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
               '<w:p><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:body></w:document>')
        output = io.BytesIO()
        with ZipFile(output, 'w') as archive:
            archive.writestr('word/document.xml', xml)
        artifact = extract_clean_document(output.getvalue(), 'field.docx', 'application/octet-stream')
        self.assertEqual(artifact['structured_rows_field_detection_version'], 2)
        self.assertTrue(artifact['structured_rows'][0]['structure_uncertain'])
        self.install(artifact, 'field.docx')
        self.payload.update(source={'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 1}, column=1)
        self.blocked()

    def test_wrong_cell_cannot_match_text_elsewhere(self):
        for changes in ({'column': 1}, {'column': 3}, {'source': {'kind': 'xlsx', 'sheet': 'Other', 'row': 2}},
                        {'source': {'kind': 'xlsx', 'sheet': 'Invoice', 'row': 3}}, {'quote': 'Steel', 'literal': 'Steel'}):
            self.blocked(dict(self.payload, **changes))

    def test_duplicate_location_partial_or_mixed_rows_fail_closed(self):
        for change in ('duplicate', 'partial', 'mixed'):
            artifact = deepcopy(self.artifact)
            if change == 'duplicate':
                artifact['structured_rows'].append(deepcopy(artifact['structured_rows'][0]))
            elif change == 'partial':
                artifact['structured_rows_limited'] = True
            else:
                artifact['structured_rows'].append({'source': {'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 1},
                    'cells': [], 'structure_uncertain': False})
            self.install(artifact)
            self.blocked()
            self.artifact = {'method': 'xlsx_cells', 'text': '', 'warnings': [],
                             'structured_rows_limited': False, 'structured_rows': [row(2, ['Pump A123', 'steel'])]}

    def test_formula_and_old_xls_cache_are_never_literal_cell_proof(self):
        artifact = deepcopy(self.artifact)
        artifact['structured_rows'][0]['cells'][1].update(kind='formula_unresolved', text='')
        self.install(artifact)
        self.blocked()
        with self.assertRaises(ValidationError):
            self.verify(dict(self.payload, source={'kind': 'xls', 'sheet': 'Invoice', 'row': 2}))

    def test_malformed_coordinate_or_changed_whole_artifact_rejected(self):
        old = deepcopy(self.payload)
        artifact = deepcopy(self.artifact)
        artifact['structured_rows'][0]['cells'][1]['coordinate'] = 'C2'
        self.install(artifact)
        self.blocked()
        self.blocked(old)
        self.install(dict(self.artifact, structured_rows_limited='false'))
        self.blocked()

    def test_format_mismatch_and_mutated_dto_rejected(self):
        self.install(self.artifact, 'synthetic.pdf')
        self.blocked()
        dto = sources.CellEvidenceIn.model_validate(self.payload)
        dto.source.row = True
        with self.assertRaises(ValidationError):
            self.verify(dto)
        for changes in ({'column': True}, {'page': 1}, {'source_role': 'manufacturer_spec'}, {'literal': 'plastic'}):
            with self.assertRaises(ValidationError):
                self.verify(dict(self.payload, **changes))

    def test_cell_tenant_checked_before_original_read(self):
        with patch.object(sources, 'verified_bytes') as read:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.verify(actor=2)
            read.assert_not_called()

    def test_actual_xlsx_worker_literal_and_formula_sidecar(self):
        import openpyxl
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = 'Specification'
        sheet.append(['Model', 'Material', 'Computed'])
        sheet.append(['A123', 'steel', '=1+1'])
        output = io.BytesIO()
        workbook.save(output)
        original = output.getvalue()
        self.fixture.add_document(2, original, 'specification.xlsx')
        artifact = extract_clean_document(original, 'specification.xlsx', 'application/octet-stream')
        self.assertEqual(artifact['method'], 'xlsx_cells')
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 2)
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == 2))
            job.extraction = artifact
            self.payload.update(document_id=2, expected_original_sha256=doc.sha256,
                expected_extraction_sha256=sources.artifact_digest(artifact),
                source={'kind': 'xlsx', 'sheet': 'Specification', 'row': 2})
            db.commit()
        self.assertEqual(self.verify()['location']['coordinate'], 'B2')
        self.blocked(dict(self.payload, column=3))

    def test_actual_word_worker_table_sidecar(self):
        from zipfile import ZipFile
        xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body><w:tbl><w:tr><w:tc><w:p><w:r><w:t>A123</w:t></w:r></w:p></w:tc>'
               '<w:tc><w:p><w:r><w:t>steel</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
        output = io.BytesIO()
        with ZipFile(output, 'w') as archive:
            archive.writestr('word/document.xml', xml)
            archive.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        original = output.getvalue()
        self.fixture.add_document(2, original, 'synthetic-table.docx')
        artifact = extract_clean_document(original, 'synthetic-table.docx', 'application/octet-stream')
        self.assertEqual(artifact['method'], 'docx_xml')
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 2)
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == 2))
            job.extraction = artifact
            self.payload.update(document_id=2, expected_original_sha256=doc.sha256,
                expected_extraction_sha256=sources.artifact_digest(artifact),
                source={'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 1})
            db.commit()
        self.assertEqual(self.verify()['location']['column'], 2)
        self.blocked(dict(self.payload, column=1))

    def test_word_simple_and_complex_fields_never_literal_proof(self):
        from zipfile import ZipFile
        fields = ['<w:fldSimple w:instr="=SUM(ABOVE)"><w:r><w:t>10</w:t></w:r></w:fldSimple>',
                  '<w:r><w:fldChar w:fldCharType="begin"/><w:t>10</w:t></w:r>',
                  '<w:r><w:instrText>=SUM(ABOVE)</w:instrText><w:t>10</w:t></w:r>']
        for identity, field in enumerate(fields, 2):
            output = io.BytesIO()
            xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   '<w:body><w:tbl><w:tr><w:tc><w:p>' + field +
                   '</w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
            with ZipFile(output, 'w') as archive:
                archive.writestr('word/document.xml', xml)
            original = output.getvalue()
            self.fixture.add_document(identity, original, 'field.docx')
            artifact = extract_clean_document(original, 'field.docx', 'application/octet-stream')
            self.assertEqual(artifact['method'], 'docx_xml')
            self.assertTrue(artifact['structured_rows'][0]['structure_uncertain'])
            with self.fixture.sessions() as db:
                doc = db.get(DraftDocument, identity)
                job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == identity))
                job.extraction = artifact
                self.payload.update(document_id=identity, expected_original_sha256=doc.sha256,
                    expected_extraction_sha256=sources.artifact_digest(artifact), column=1, quote='10', literal='10',
                    source={'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 1})
                db.commit()
            self.blocked()
