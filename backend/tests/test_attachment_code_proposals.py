import unittest
from app.domain.document_register.attachment_code_proposals import propose_code
from app.domain.document_register.attachment_code_proposals import supporting_document_date_policy

class CodeProposalTests(unittest.TestCase):
    def test_supporting_document_schema_has_no_unconditional_issue_date(self):
        from lxml import etree
        from app.services import ex_xsd_check
        schema=etree.parse(str(ex_xsd_check.BASE/'IE515.xsd'))
        ns={'xs':'http://www.w3.org/2001/XMLSchema'}
        for kind in ['SupportingDocumentCT','SupportingDocumentGSCT']:
            elements=schema.xpath('//xs:complexType[@name=$kind]/xs:sequence/xs:element',kind=kind,namespaces=ns)
            self.assertNotIn('dateOfIssue',[e.get('name') for e in elements])
            self.assertEqual(next(e for e in elements if e.get('name')=='dateOfValidity').get('minOccurs'),'0')
        policy=supporting_document_date_policy()
        self.assertFalse(policy['missing_issue_date_alone_blocks_XML'] or policy['validity_date_is_issue_date'])
        self.assertFalse(policy['specific_measure_checked'])

    def test_known_document_label_is_not_final_selection_or_authority(self):
        for kind,code in [('cmr','N730'),('invoice','N380'),('packing_list','N271'),('quality_certificate','N003')]:
            result=propose_code(kind,current=True,confirmed=True)
            self.assertEqual(result['code'],code)
            self.assertFalse(result['applicability_confirmed'] or result['can_apply'])

    def test_veterinary_and_origin_never_invent_final_code(self):
        vet=propose_code('veterinary_certificate',current=True,confirmed=True)
        self.assertEqual(vet['candidate_code'],'C657');self.assertIsNone(vet['code'])
        self.assertEqual(vet['state'],'TODO')
        self.assertIsNone(propose_code('origin_certificate',current=True,confirmed=True)['code'])

    def test_stale_or_unconfirmed_sources_have_no_code_candidate(self):
        for current,confirmed in [(False,True),(True,False),(1,True)]:
            result=propose_code('invoice',current=current,confirmed=confirmed)
            self.assertIsNone(result['code']);self.assertEqual(result['state'],'TODO')

    def test_reviewed_export_veterinary_label_is_not_filing_approval(self):
        result=propose_code('veterinary_certificate',current=True,confirmed=True,purpose='export')
        self.assertEqual(result['code'],'C657')
        self.assertFalse(result['can_apply'] or result['applicability_confirmed'])
        for purpose in [None,'unknown','transit','import']:
            self.assertIsNone(propose_code('veterinary_certificate',current=True,confirmed=True,purpose=purpose)['code'])
        for current,confirmed in [(False,True),(True,False)]:
            self.assertIsNone(propose_code('veterinary_certificate',current=current,confirmed=confirmed,purpose='export')['code'])
