"""Actual full XML witnesses distinguish XSD from attachment context checks."""
import base64
from copy import deepcopy
import unittest
from unittest.mock import patch
from lxml import etree
from app.services.ie515_attachment_exchange import inspect_message_attachments, size_assessment
from app.services.ie515_export import check_ie515_document
from app.domain.preparation.review_artifact import _full_xsd
from app.domain.declarations import attachment_packager as packages
from test_ie515_export import build


def embedded(data=b'%PDF-1.4\nsynthetic', mime='application/pdf'):
    original = build()['xml_text']
    text = base64.b64encode(data).decode('ascii')
    node = (f'<Attachment><sequenceNumber>1</sequenceNumber><content>{text}</content>'
            f'<mimeType>{mime}</mimeType><name>synthetic</name></Attachment>')
    return original.replace('</ie:IE515>', node + '</ie:IE515>')


class AttachmentExchangeTests(unittest.TestCase):
    def test_no_embedded_attachments_is_not_a_local_zip_or_business_pass(self):
        xml = build()['xml_text']; report = _full_xsd(xml)
        check = report['attachment_exchange']
        self.assertEqual(check['state'], 'not_applicable_no_embedded_attachments')
        self.assertEqual(check['items'], [])
        for key in ('local_package_assessed','mime_classifier_checked','business_rules_checked',
                    'ready_for_submission','handoff_available'):
            self.assertIs(check[key], False)

    def test_xsd_accepts_wrong_mime_but_context_fails_and_review_rejects(self):
        xml = embedded(mime='image/png')
        result = check_ie515_document(xml)
        self.assertTrue(result['valid'], result)
        item = result['attachment_exchange']['items'][0]
        self.assertEqual(item['mime_state'], 'failed_signature_conflict')
        self.assertIn('attachment_mime_signature_conflict', item['blockers'])
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            _full_xsd(xml)
        self.assertEqual(caught.exception.errors, ['attachment_exchange_review_required'])

    def test_signature_match_is_never_full_mime_or_classifier_proof(self):
        # Deliberately not a valid PDF. A matching header must not grant PASS.
        result = check_ie515_document(embedded())
        self.assertTrue(result['valid'], result)
        check = result['attachment_exchange']; item = check['items'][0]
        self.assertEqual(item['signature_hint'], 'application/pdf')
        self.assertEqual(item['mime_state'], 'pending')
        self.assertIn('attachment_mime_content_validation_required', check['blockers'])
        self.assertEqual(item['decoded_size_bytes'], len(b'%PDF-1.4\nsynthetic'))
        self.assertEqual(len(item['content_sha256']), 64)
        self.assertFalse(check['mime_classifier_checked'])

    def test_decoded_size_boundaries_keep_ambiguous_mb_unresolved(self):
        for size in (0,1,2_999_999,3_000_000):
            self.assertEqual(size_assessment(size), ('within_both_interpretations',None))
        for size in (3_000_001,3_145_727,3_145_728):
            self.assertEqual(size_assessment(size)[0], 'pending')
        self.assertEqual(size_assessment(3_145_729)[0], 'failed')
        for value in (True,-1,'3000000',3.0):
            with self.assertRaises(ValueError): size_assessment(value)

    def test_xml_whitespace_in_base64_keeps_same_decoded_identity(self):
        xml = embedded(b'\x89PNG\r\n\x1a\nsynthetic','image/png')
        document = etree.fromstring(xml.encode()); before = etree.tostring(document)
        first = inspect_message_attachments(document)
        self.assertEqual(etree.tostring(document), before)
        content = document.find('Attachment/content'); content.text = '\n '.join(content.text)
        self.assertEqual(inspect_message_attachments(document), first)

    def test_unknown_mime_and_empty_content_remain_blocked(self):
        for data,mime in ((b'PK\x03\x04synthetic','application/octet-stream'),(b'','application/pdf')):
            result = check_ie515_document(embedded(data,mime))
            self.assertTrue(result['valid'],result)
            self.assertEqual(result['attachment_exchange']['state'], 'requires_review')
            self.assertIn('attachment_mime_content_validation_required',result['attachment_exchange']['blockers'])
            self.assertFalse(result['business_rules_checked'])

    def test_bad_base64_and_noncanonical_padding_do_not_create_receipt(self):
        for content in ('!!!!','Zh==','YQ==\u00a0'):
            document = etree.fromstring(embedded().encode())
            document.find('Attachment/content').text=content
            result=inspect_message_attachments(document)
            self.assertIn('attachment_content_base64_invalid',result['blockers'])
            self.assertIsNone(result['items'][0]['content_sha256'])

    def test_large_content_is_bounded_and_never_returned(self):
        document=etree.fromstring(embedded().encode())
        document.find('Attachment/content').text='A'*4_000_001
        result=inspect_message_attachments(document)
        self.assertEqual(result['blockers'],['attachment_content_inspection_limit'])
        self.assertLess(len(str(result)),2000)

    def test_shape_and_count_fail_closed_and_invalid_xml_stays_invalid(self):
        document=etree.fromstring(embedded().encode())
        document.find('Attachment').append(deepcopy(document.find('Attachment/content')))
        self.assertIn('attachment_fields_invalid',inspect_message_attachments(document)['blockers'])
        document=etree.fromstring(embedded().encode())
        for _ in range(9):document.append(deepcopy(document.find('Attachment')))
        self.assertEqual(inspect_message_attachments(document)['state'],'unavailable')
        self.assertEqual(inspect_message_attachments(etree.fromstring(b'<wrong/>'))['state'],'unavailable')
        for xml in ('<!DOCTYPE x [<!ENTITY x SYSTEM "file:///synthetic">]>'+embedded(), '<bad>'):
            result=check_ie515_document(xml)
            self.assertFalse(result['valid']); self.assertNotIn('attachment_exchange',result)


class AttachmentPublicationGateTests(unittest.TestCase):
    def test_xsd_valid_embedded_file_cannot_publish_review_pointer_or_audit(self):
        import test_preparation_review_artifact as fixtures
        from app.domain.preparation import review_artifact
        from sqlalchemy import text
        helper=fixtures.PreparationReviewArtifactTests();helper.setUp()
        self.addCleanup(helper.doCleanups)
        with helper.fixture.sessions() as db:
            before=db.execute(text('SELECT count(*) FROM audit_log')).scalar_one()
        original=review_artifact.build_ie515_export
        def add_file(*args,**kwargs):
            result=original(*args,**kwargs)
            node=etree.fromstring(embedded().encode()).find('Attachment')
            result['xml_text']=result['xml_text'].replace('</ie:IE515>',etree.tostring(node).decode()+'</ie:IE515>')
            self.assertTrue(check_ie515_document(result['xml_text'])['valid'])
            return result
        with patch.object(review_artifact,'build_ie515_export',side_effect=add_file):
            with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:helper.build()
        self.assertEqual(caught.exception.errors,['attachment_exchange_review_required'])
        with helper.fixture.sessions() as db:
            self.assertEqual(db.execute(text('SELECT count(*) FROM audit_log')).scalar_one(),before)
            draft=db.get(fixtures.OrderDraft,1)
            self.assertNotIn('_preparation_review_artifact',draft.extracted_data)
        self.assertEqual(list(helper.fixture.root.rglob('declaration-review-*.json')),[])


if __name__=='__main__': unittest.main()
