"""Synthetic strict request and source-bound human decision contracts."""
from copy import deepcopy
import unittest

from pydantic import ValidationError

from app.domain.document_register.contracts import ApplyIn, ReviewedDocument, SaveReviewIn, validate_review_documents


UUID1 = '7bb0983f-4d5e-4337-a675-0d9c909b4d01'
UUID2 = '7bb0983f-4d5e-4337-a675-0d9c909b4d02'


def row(**changes):
    value = dict(logical_id=UUID1, document_id=1, page_start=1, page_end=1,
                 document_kind='invoice', purpose='unknown', confirmed=False,
                 document_number=None, issue_date=None, issuer=None,
                 field_provenance={})
    value.update(changes)
    return value


def source(*bodies):
    pages, offset = [], 0
    for number, body in enumerate(bodies, 1):
        pages.append(dict(page=number, start=offset, end=offset + len(body),
                          method='tesseract_local', uncertain=True, text_available=bool(body.strip())))
        offset += len(body) + 1
    return {1: dict(sha256='a' * 64, review=dict(text='\n'.join(bodies), pages=pages))}


def request(**changes):
    value = dict(request_id=UUID2, expected_revision=0, expected_source_fingerprint='b' * 64,
                 reviewed=True, reason='Human review', documents=[row()])
    value.update(changes)
    return value


def evidence(raw, start=0, page=1):
    return dict(page=page, start=start, end=start + len(raw), raw_value=raw)


class DocumentRegisterContractTests(unittest.TestCase):
    def test_minimal_incomplete_review_and_json_roundtrip(self):
        parsed = SaveReviewIn.model_validate(request())
        self.assertFalse(parsed.documents[0].confirmed)
        self.assertEqual(parsed, SaveReviewIn.model_validate_json(parsed.model_dump_json()))
        self.assertEqual(validate_review_documents(parsed.documents, source('INVOICE')), [])

    def test_strict_numbers_booleans_and_unknown_actor_fields(self):
        for change in (dict(expected_revision=True), dict(expected_revision='0'), dict(reviewed=1),
                       dict(reviewed=False), dict(actor_user_id=42), dict(expected_revision=101)):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                SaveReviewIn.model_validate(request(**change))
        for change in (dict(document_id=True), dict(page_start='1'), dict(confirmed=1), dict(source_sha256='a' * 64)):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                SaveReviewIn.model_validate(request(documents=[row(**change)]))

    def test_canonical_identifiers_and_fingerprint(self):
        for value in (UUID2.upper(), UUID2.replace('-', ''), '{' + UUID2 + '}', 23):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                SaveReviewIn.model_validate(request(request_id=value))
        for value in ('A' * 64, 'a' * 63, 'a' * 64 + '\n'):
            with self.assertRaises(ValidationError):
                SaveReviewIn.model_validate(request(expected_source_fingerprint=value))

    def test_bounds_unique_ids_and_veterinary_purpose(self):
        for value in ([], [row()] * 61, [row(), row()]):
            with self.assertRaises(ValidationError):
                SaveReviewIn.model_validate(request(documents=value))
        for change in (dict(page_start=2, page_end=1), dict(page_end=21), dict(purpose='transit'),
                       dict(document_kind='eur1'), dict(issuer='x' * 301), dict(document_number='x' * 161)):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                ReviewedDocument.model_validate(row(**change))

    def test_unicode_control_and_blank_rejection(self):
        for char in ('\x00', '\x7f', '\u202e', '\u200b', '\ud800', '\n'):
            with self.assertRaises(ValidationError):
                ReviewedDocument.model_validate(row(issuer='Org' + char))
        for value in ('', '  '):
            with self.assertRaises(ValidationError):
                ReviewedDocument.model_validate(row(document_number=value))
        with self.assertRaises(ValidationError):
            SaveReviewIn.model_validate(request(reason='   '))

    def test_dates_semantic_iso_only(self):
        for value in ('2026-02-30', '25/10/2026', '20261025', '2026-1-01', '２０２６-10-25'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                ReviewedDocument.model_validate(row(issue_date=value))
        self.assertEqual(ReviewedDocument.model_validate(row(issue_date='2024-02-29')).issue_date, '2024-02-29')

    def test_unicode_codepoint_evidence_and_no_source_mutation(self):
        files = source('😀 000-А/01', 'Continued')
        before = deepcopy(files)
        doc = ReviewedDocument.model_validate(row(document_number='000-А/01',
                    field_provenance={'document_number': evidence('000-А/01', start=2)}))
        self.assertEqual(validate_review_documents([doc], files), [{'document_id': 1, 'page': 2}])
        self.assertEqual(files, before)

    def test_citations_fail_closed_even_with_manual_reason(self):
        for citation in (evidence('WRONG'), evidence('INV-1', start=1), evidence('INV-1', page=2)):
            with self.subTest(citation=citation), self.assertRaises(ValueError):
                doc = ReviewedDocument.model_validate(row(document_number='INV-1', manual_reason='Corrected',
                       field_provenance={'document_number': citation}))
                validate_review_documents([doc], source('INV-1', 'INV-1'))

    def test_evidence_cannot_cross_page_or_exceed_text(self):
        from app.domain.document_register.contracts import FieldEvidence
        with self.assertRaises(ValidationError):
            FieldEvidence.model_validate(dict(page=1, start=0, end=3, raw_value='AB'))
        doc = ReviewedDocument.model_validate(row(issuer='A B', page_end=2, manual_reason='Read manually',
                        field_provenance={'issuer': evidence('A\nB')}))
        with self.assertRaisesRegex(ValueError, 'evidence_outside_page'):
            validate_review_documents([doc], source('A', 'B'))

    def test_manual_values_require_reason_but_no_fabricated_citation(self):
        for changes in (dict(document_number='001'), dict(document_number='002',
                         field_provenance={'document_number': evidence('001')})):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'manual_reason_required'):
                validate_review_documents([ReviewedDocument.model_validate(row(**changes))], source('001'))
            doc = ReviewedDocument.model_validate(row(**changes, manual_reason='Read original'))
            self.assertEqual(validate_review_documents([doc], source('001')), [])

    def test_only_unambiguous_date_normalization_without_override(self):
        for raw, normalized in (('2026/10/25', '2026-10-25'), ('25.10.2026', '2026-10-25')):
            doc = ReviewedDocument.model_validate(row(issue_date=normalized,
                            field_provenance={'issue_date': evidence(raw)}))
            self.assertEqual(validate_review_documents([doc], source(raw)), [])
        doc = ReviewedDocument.model_validate(row(issue_date='2026-04-03',
                          field_provenance={'issue_date': evidence('03/04/2026')}))
        with self.assertRaisesRegex(ValueError, 'manual_reason_required'):
            validate_review_documents([doc], source('03/04/2026'))

    def test_document_pages_overlap_source_presence_and_coverage(self):
        docs = [ReviewedDocument.model_validate(row()), ReviewedDocument.model_validate(row(logical_id=UUID2))]
        with self.assertRaisesRegex(ValueError, 'overlapping_document_pages'):
            validate_review_documents(docs, source('A'))
        for change in (dict(document_id=2), dict(page_end=2)):
            with self.assertRaisesRegex(ValueError, 'document_source_or_page_unavailable'):
                validate_review_documents([ReviewedDocument.model_validate(row(**change))], source('A'))
        files = source('A', 'B', 'C')
        docs[1] = ReviewedDocument.model_validate(row(logical_id=UUID2, page_start=3, page_end=3))
        self.assertEqual(validate_review_documents(docs, files), [{'document_id': 1, 'page': 2}])

    def test_source_validation_and_null_field_with_citation(self):
        for files in ({True: source('A')[1]}, {1: dict(sha256='wrong', review=source('A')[1]['review'])}):
            with self.assertRaises(ValueError):
                validate_review_documents([ReviewedDocument.model_validate(row())], files)
        doc = ReviewedDocument.model_validate(row(field_provenance={'issuer': evidence('A')}))
        with self.assertRaisesRegex(ValueError, 'evidence_outside_document'):
            validate_review_documents([doc], source('A'))

    def test_apply_explicit_selection_and_revision(self):
        good = dict(request_id=UUID2, expected_source_fingerprint='a' * 64,
                    reviewed=True, expected_revision=1, logical_ids=[UUID1])
        self.assertEqual(ApplyIn.model_validate(good).logical_ids, [UUID1])
        for change in (dict(expected_revision=0), dict(expected_revision=True), dict(reviewed=False),
                       dict(logical_ids=[]), dict(logical_ids=[UUID1, UUID1]), dict(logical_ids=[UUID1.upper()])):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                ApplyIn.model_validate({**good, **change})


if __name__ == '__main__':
    unittest.main()
