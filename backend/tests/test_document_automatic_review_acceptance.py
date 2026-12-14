"""Current server normalization witnesses; isolated fixture writes only."""
from copy import deepcopy
import hashlib
import unittest
from uuid import uuid4
from sqlalchemy import select
from pydantic import ValidationError
import test_document_register_preview as fixtures
import test_document_register_candidates as candidate_fixtures
from test_document_layout_tables import context
from test_document_issuer_candidates import line
from app.domain.document_register import preview,reviews
from app.domain.document_register.contracts import ReviewedDocument,SaveReviewIn,validate_review_documents
from app.models import DraftDocument,OrderDraft
from app.models.document_ingest import DocumentIngest
from app.models.audit_log import AuditLog


def geometric_review(groups):
    review,_,layout=context([[w for group in groups for w in group]],width=1000,height=800)
    review['text']='\n'.join(' '.join(w[0] for w in group) for group in groups)
    layout['text_sha256']=hashlib.sha256(review['text'].encode()).hexdigest()
    return review,layout


class AutomaticReviewAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.DocumentRegisterPreviewTests();self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture=self.helper.fixture
        self.fixture.add_document(2,fixtures.fixtures.pdf_bytes())
        self.fixture.add_document(3,fixtures.fixtures.pdf_bytes())
        cmr=candidate_fixtures.CmrExecutionLayoutTests().source(execution='2026 10 29')
        packing=geometric_review([line('AB EXAMPLE, LT-12345 City',20,20),line('PACKING LIST No.2741',20,100)])
        vet=geometric_review([line('Veterinary certificate',500,5),
            line('1.7. Organisation issuing this certificate /',500,30),
            line('Учреждение, выдавшее сертификат: Regional Veterinary',500,50),
            line('QC8747/PN292',20,60),line('Services Department / Перевод',500,70)])
        for identity,(review,layout) in enumerate((cmr,packing,vet),1):
            with self.fixture.sessions() as db:
                doc=db.get(DraftDocument,identity)
                job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==identity))
                review.update(version=1,source_sha256=doc.sha256,complete=True,requires_review=True)
                for page in review['pages']:page.update(mean_confidence=95,minimum_confidence=95)
                layout['source_sha256']=doc.sha256
                job.extraction={'text':'','review':deepcopy(review),'method':'tesseract_local','layout_v1':layout}
                doc.extracted_fields={'_source':{'ingest_id':job.id,'sha256':doc.sha256,'review':deepcopy(review)}}
                db.commit()

    def payload_and_source(self):
        source=preview.inspect_register(1,1);rows=[]
        for file in source['files']:
            for candidate in file['analysis']['documents']:
                values={name:None for name in ('document_number','issue_date','issuer')};evidence={}
                for field in candidate['field_candidates']:
                    name=field['field_name']
                    if name in values and values[name] is None and field['normalized_value'] is not None:
                        values[name]=field['normalized_value']
                        evidence[name]={k:field[k] for k in ('page','start','end','raw_value')}
                rows.append(dict(logical_id=str(uuid4()),document_id=file['document_id'],
                    page_start=candidate['page_start'],page_end=candidate['page_end'],
                    document_kind=candidate['document_kind'],purpose=candidate['purpose'],
                    confirmed=True,field_provenance=evidence,manual_reason=None,**values))
        return {'request_id':str(uuid4()),'expected_revision':0,
            'expected_source_fingerprint':source['source_fingerprint'],'documents':rows,
            'reason':'Explicit synthetic operator review','reviewed':True},source

    def sources(self):
        with self.fixture.sessions() as db:
            return {d.id:{'sha256':d.sha256,'review':deepcopy(d.extracted_fields['_source']['review'])}
                    for d in db.scalars(select(DraftDocument))}

    def test_init_and_save_all_three_normalizations_without_fake_manual_reason(self):
        payload,source=self.payload_and_source()
        rows={r['document_kind']:r for r in payload['documents']}
        self.assertEqual(rows['cmr']['issue_date'],'2026-10-29')
        self.assertEqual(rows['cmr']['field_provenance']['issue_date']['raw_value'],'2026 10 29')
        self.assertEqual(rows['packing_list']['issuer'],'AB EXAMPLE')
        self.assertEqual(rows['packing_list']['field_provenance']['issuer']['raw_value'],'AB EXAMPLE,')
        self.assertEqual(rows['veterinary_certificate']['issuer'],'Regional Veterinary Services Department')
        self.assertIn('QC8747/PN292',rows['veterinary_certificate']['field_provenance']['issuer']['raw_value'])
        before=self.helper.snapshot();saved=reviews.record_review(1,1,payload)
        self.assertEqual(saved['revision'],1)
        self.assertEqual(before[1:3],self.helper.snapshot()[1:3])
        self.assertEqual(saved['source_fingerprint'],source['source_fingerprint'])
        self.assertFalse(saved.get('ready_for_submission',False))
        with self.fixture.sessions() as db:
            self.assertEqual(len(list(db.scalars(select(AuditLog)))),before[3]+1)
            self.assertNotIn('document_register',db.get(OrderDraft,1).extracted_data['summary'])

    def test_default_without_fresh_server_witness_retains_manual_gate(self):
        payload,_=self.payload_and_source()
        with self.assertRaisesRegex(ValueError,'manual_reason_required'):
            validate_review_documents([ReviewedDocument.model_validate(r) for r in payload['documents']],self.sources())

    def test_modified_value_evidence_kind_purpose_boundaries_are_not_auto_attestations(self):
        payload,source=self.payload_and_source();base=next(r for r in payload['documents'] if r['document_kind']=='packing_list')
        changes=[{'issuer':'OTHER COMPANY'},{'document_kind':'quality_certificate'},
                 {'purpose':'export'},{'page_end':2}]
        for change in changes:
            with self.subTest(change=change):
                row={**deepcopy(base),**change}
                with self.assertRaises(ValueError):validate_review_documents([ReviewedDocument.model_validate(row)],self.sources(),automatic_candidates=source['files'])
        row=deepcopy(base);row['field_provenance']['issuer']['raw_value']='AB EXAMPLE!'
        with self.assertRaisesRegex(ValueError,'evidence_text_mismatch'):
            validate_review_documents([ReviewedDocument.model_validate(row)],self.sources(),automatic_candidates=source['files'])

    def test_wrong_server_source_sha_field_identity_and_candidate_bounds_fail_closed(self):
        payload,source=self.payload_and_source();row=next(r for r in payload['documents'] if r['document_kind']=='packing_list')
        for mutation in ('file_sha','candidate_identity','field_identity','bounds','raw'):
            files=deepcopy(source['files']);file=next(f for f in files if f['document_id']==row['document_id'])
            candidate=file['analysis']['documents'][0]
            if mutation=='file_sha':file['sha256']='f'*64
            elif mutation=='candidate_identity':candidate['source']['document_id']=999
            elif mutation=='field_identity':
                for f in candidate['field_candidates']:f['source']['sha256']='f'*64
            elif mutation=='bounds':candidate['page_end']=2
            elif mutation=='raw':
                for f in candidate['field_candidates']:
                    if f['field_name']=='issuer':f['raw_value']='forged'
            with self.subTest(mutation=mutation),self.assertRaisesRegex(ValueError,'manual_reason_required'):
                validate_review_documents([ReviewedDocument.model_validate(row)],self.sources(),automatic_candidates=files)

    def test_client_cannot_supply_automatic_attestation_and_historical_shape_unchanged(self):
        payload,source=self.payload_and_source()
        dto=SaveReviewIn.model_validate(payload);before=dto.model_dump(mode='json')
        self.assertNotIn('automatic_candidates',before)
        with self.assertRaises(ValidationError):SaveReviewIn.model_validate({**payload,'automatic_candidates':source['files']})
        forged=deepcopy(payload);forged['documents'][0]['automatic_candidates']=source['files']
        with self.assertRaises(ValidationError):SaveReviewIn.model_validate(forged)
        self.assertEqual(dto.model_dump(mode='json'),before)


if __name__=='__main__':unittest.main()
