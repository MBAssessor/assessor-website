import base64,unittest
from unittest.mock import patch
from lxml import etree
from app.services.ie515_attachment_package_check import check_attachment_package
from app.services.ie515_export import check_ie515_document
from test_ie515_export import build


def xml(data=b'%PDF-synthetic',count=1):
    tree=etree.fromstring(build()['xml_text'].encode())
    for index in range(1,count+1):
        node=etree.SubElement(tree,'Attachment')
        for key,value in [('sequenceNumber',str(index)),('content',base64.b64encode(data).decode()),('mimeType','APPLICATION/PDF'),('name',f'part-{index}.pdf')]:
            etree.SubElement(node,key).text=value
    return etree.tostring(tree)


class AttachmentPackageCheckTests(unittest.TestCase):
    def test_89LT_canonical_required_but_explicit_history_diagnostic_is_available(self):
        current=check_attachment_package(xml())
        self.assertTrue(current['valid']);self.assertEqual(current['mime_codelist'],'89LT_v1')
        tree=etree.fromstring(xml());tree.find('Attachment/mimeType').text='application/pdf';legacy=etree.tostring(tree)
        self.assertIn('part_MIME_not_canonical_89LT',check_attachment_package(legacy)['issues'])
        historical=check_attachment_package(legacy,require_canonical_mime=False)
        self.assertTrue(historical['valid']);self.assertFalse(historical['can_send'] or historical['canonical_mime_required'])
    def test_package_above_4mb_gets_full_xsd_without_expanding_ordinary_checker(self):
        raw=xml(b'%PDF-'+b'x'*1_600_000,2)
        self.assertGreater(len(raw),4_000_000)
        self.assertFalse(check_ie515_document(raw.decode())['checked'])
        result=check_attachment_package(raw)
        self.assertTrue(result['checked'] and result['xsd_valid'] and result['attachment_checks_pass'],result)
        self.assertFalse(result['can_send'] or result['business_rules_checked'] or result['AV_checked'])

    def test_limits_dtd_and_count_fail_closed(self):
        self.assertFalse(check_attachment_package(b'<!DOCTYPE x><x/>')['checked'])
        self.assertFalse(check_attachment_package(xml(count=10))['valid'])
        self.assertFalse(check_attachment_package(xml(b'%PDF-'+b'x'*2_500_000))['valid'])
        with patch('app.services.ie515_attachment_package_check.MAX_XML_BYTES',10):
            self.assertFalse(check_attachment_package(xml())['checked'])

    def test_schema_mime_sequence_and_payload_tampering_rejected(self):
        for change in [lambda r:r.find('Attachment/mimeType').__setattr__('text','image/png'),
            lambda r:r.find('Attachment/sequenceNumber').__setattr__('text','2'),
            lambda r:r.find('Attachment/content').__setattr__('text','%%%%')]:
            tree=etree.fromstring(xml());change(tree)
            self.assertFalse(check_attachment_package(etree.tostring(tree))['valid'])


if __name__=='__main__':unittest.main()
