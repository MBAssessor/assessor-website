"""The private source split retains the exact public v1 receipt and read boundary."""
import hashlib
import os
from pathlib import Path
import tarfile
import types
import unittest
from unittest.mock import patch

from sqlalchemy import select

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_sources as sources
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest
import test_preparation_description_sources as text_fixtures
import test_preparation_description_cells as cell_fixtures


_PINNED_SOURCE_SHA256 = 'e2517488b5aa1c07729ae7a541afe29a06d2192cbbaa3b760bf58ccbaf469ba2'
_BASELINE_NAME = 'description-history-sweeps-r1-20261020.tar'
_SOURCE_MEMBER = 'backend/app/domain/preparation/description_sources.py'


def _pinned_baseline():
    value = os.environ.get('DESCRIPTION_SOURCE_BASELINE_TAR')
    if not value:
        return None
    archive_path = Path(value)
    if (not archive_path.is_absolute() or archive_path.name != _BASELINE_NAME
            or archive_path.parent.name != '.local' or not archive_path.is_file()):
        raise AssertionError('invalid pinned source baseline path')
    with tarfile.open(archive_path, 'r') as archive:
        member = archive.getmember(_SOURCE_MEMBER)
        if not member.isfile() or member.size > 100_000:
            raise AssertionError('invalid pinned source baseline member')
        source = archive.extractfile(member).read()
    if hashlib.sha256(source).hexdigest() != _PINNED_SOURCE_SHA256:
        raise AssertionError('pinned source baseline changed')
    module = types.ModuleType('app.domain.preparation._pinned_description_sources')
    module.__package__ = 'app.domain.preparation'
    exec(compile(source, _SOURCE_MEMBER, 'exec'), module.__dict__)
    return module


class DescriptionSourceObservationTests(unittest.TestCase):
    def _fixture(self, module, name):
        fixture = getattr(module, name)()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture

    def test_text_exact_baseline_multiple_selectors_and_original_read_count(self):
        fixture = self._fixture(text_fixtures, 'DescriptionSourceTests')
        baseline = _pinned_baseline()
        second = dict(fixture.request, start=12, end=16, quote='A123', literal='A123')
        for request in (fixture.request, second):
            with fixture.fixture.sessions() as db:
                with patch.object(sources, 'verified_bytes', wraps=sources.verified_bytes) as read:
                    actual = sources.verify_text_evidence_in_session(
                        db, draft_id=1, actor_user_id=1, payload=request)
                    self.assertEqual(read.call_count, 1)
                if baseline:
                    expected = baseline.verify_text_evidence_in_session(
                        db, draft_id=1, actor_user_id=1, payload=request)
                    self.assertEqual(actual, expected)
                self.assertEqual(actual['receipt_sha256'], sources.artifact_digest(
                    {key: value for key, value in actual.items() if key != 'receipt_sha256'}))
        with fixture.fixture.sessions() as db:
            draft, docs, client_id = packages._context(db, 1, 1)
            doc = docs[0]
            job = db.scalar(select(DocumentIngest))
            observation = sources._observe_verified_document(
                draft=draft, doc=doc, client_id=client_id, job=job)
            request = sources.TextEvidenceIn.model_validate(fixture.request)
            second_request = sources.TextEvidenceIn.model_validate(second)
            job.extraction['text'] = 'changed in the ORM object'
            doc.filename = 'changed.pdf'
            with patch.object(sources, 'verified_bytes') as read:
                first = sources._select_verified_evidence(
                    observation, request, sources._text_location)
                second_selected = sources._select_verified_evidence(
                    observation, second_request, sources._text_location)
                read.assert_not_called()
            self.assertEqual(first, ({'kind': 'extraction_text', 'start': 7, 'end': 16}, False))
            self.assertEqual(second_selected, (
                {'kind': 'extraction_text', 'start': 12, 'end': 16}, False))
            first_receipt = sources._evidence_receipt(observation, request, *first, '0' * 64)
            second_receipt = sources._evidence_receipt(
                observation, second_request, *second_selected, '0' * 64)
            self.assertEqual((first_receipt['quote'], second_receipt['quote']),
                             ('Pump A123', 'A123'))
            self.assertNotEqual(first_receipt['receipt_sha256'], second_receipt['receipt_sha256'])
            self.assertEqual(observation.artifact['text'], fixture.artifact['text'])
            self.assertEqual(observation.filename, 'bundle.pdf')
            with self.assertRaises(ValueError):
                sources._select_verified_evidence(
                    observation,
                    sources.TextEvidenceIn.model_validate(dict(fixture.request, document_id=2)),
                    sources._text_location)
            for changed in ({'expected_original_sha256': 'f' * 64},
                            {'expected_extraction_sha256': 'e' * 64}):
                with self.assertRaises(ValueError):
                    sources._select_verified_evidence(
                        observation,
                        sources.TextEvidenceIn.model_validate(dict(fixture.request, **changed)),
                        sources._text_location)
            with self.assertRaises(ValueError):
                sources._select_verified_evidence(
                    observation,
                    sources.TextEvidenceIn.model_validate(dict(fixture.request, start=0, end=9)),
                    sources._text_location)

    def test_xlsx_and_docx_exact_baseline(self):
        fixture = self._fixture(cell_fixtures, 'DescriptionCellTests')
        baseline = _pinned_baseline()
        def compare():
            with fixture.fixture.sessions() as db:
                with patch.object(sources, 'verified_bytes', wraps=sources.verified_bytes) as read:
                    actual = sources.verify_cell_evidence_in_session(
                        db, draft_id=1, actor_user_id=1, payload=fixture.payload)
                    self.assertEqual(read.call_count, 1)
                if baseline:
                    self.assertEqual(actual, baseline.verify_cell_evidence_in_session(
                        db, draft_id=1, actor_user_id=1, payload=fixture.payload))
                return actual
        self.assertEqual(compare()['location']['coordinate'], 'B2')
        word_source = {'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 2}
        artifact = dict(fixture.artifact, method='docx_xml',
                        structured_rows_field_detection_version=2,
                        structured_rows=[{'source': word_source, 'structure_uncertain': False,
                                          'cells': [{'column': 1, 'text': 'steel', 'kind': 'literal'}]}])
        fixture.install(artifact, 'synthetic.docx')
        fixture.payload.update(source=word_source, column=1)
        self.assertEqual(compare()['location'], {'kind': 'cell', 'source': word_source, 'column': 1})

    def test_context_digest_stays_after_location_and_warnings(self):
        fixture = self._fixture(text_fixtures, 'DescriptionSourceTests')
        with fixture.fixture.sessions() as db:
            old_locate = sources._text_location
            def change_context(request, artifact, doc):
                location = old_locate(request, artifact, doc)
                db.get(DraftDocument, 1).filename = 'renamed-after-selector.pdf'
                return location
            actual = sources._verify_evidence(
                db, draft_id=1, actor_user_id=1, payload=fixture.request,
                model=sources.TextEvidenceIn, locate=change_context)
            # The receipt must match the state at the location boundary, not
            # a snapshot taken before the selector.
            self.assertEqual(actual['document_context_sha256'], sources.artifact_digest(
                packages._snapshot(db.get(OrderDraft, 1), [db.get(DraftDocument, 1)])))

    def test_bounds_precede_detaching_artifact(self):
        fixture = self._fixture(text_fixtures, 'DescriptionSourceTests')
        with fixture.fixture.sessions() as db:
            draft, docs, client_id = packages._context(db, 1, 1)
            job = db.scalar(select(DocumentIngest))
            job.extraction = dict(fixture.artifact, oversized='x' * 2_000_001)
            with patch.object(sources, 'deepcopy') as copy:
                with self.assertRaises(ValueError):
                    sources._observe_verified_document(
                        draft=draft, doc=docs[0], client_id=client_id, job=job)
                copy.assert_not_called()


if __name__ == '__main__':
    unittest.main()
