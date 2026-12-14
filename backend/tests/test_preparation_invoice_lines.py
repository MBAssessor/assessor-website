"""Synthetic review-only Office goods-row candidates."""
from copy import deepcopy
import unittest
from sqlalchemy import select
from app.models import DraftDocument,OrderDraft
from app.models.document_ingest import DocumentIngest
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.invoice_lines import inspect_invoice_lines,row_observations
import test_preparation_source_choices as fixtures


def row(number,values,*,sheet="Invoice",kinds=None,uncertain=False):
    return {"source":{"kind":"xlsx","sheet":sheet,"row":number},"cells":[
        {"column":i+1,"coordinate":f"{chr(65+i)}{number}","text":value,"kind":(kinds or {}).get(i,"literal")} for i,value in enumerate(values)],"structure_uncertain":uncertain}


def rows():
    return [row(1,["Description","Quantity","Unit","Unit price","Amount"]),
            row(2,["Synthetic goods A","1,25","kg","2.00","2.50"]),
            row(3,["Synthetic goods B","2","pcs","3.00","6.00"])]


class InvoiceLineTests(unittest.TestCase):
    def test_new_office_proposals_ignore_price_and_require_amount(self):
        source=rows();source[1]['cells'][3]['text']='UNREADABLE'
        answer,_=row_observations(source)
        self.assertEqual(len(answer),2)
        self.assertTrue(all(cell['field']!='unit_price' for line in answer for cell in line['observations']))
        source[0]['cells']=[cell for cell in source[0]['cells'] if cell['text']!='Amount']
        self.assertEqual(row_observations(source)[0],[])

    def test_real_xlsx_child_sidecar_survives_synthetic_temp_scan_clean_pipeline(self):
        import io
        import openpyxl
        from app.services import document_pipeline as pipeline
        from app.services.document_scanner import ScanVerdict
        book=openpyxl.Workbook();sheet=book.active;sheet.title="Synthetic invoice"
        sheet.append(["Invoice No","SYN-E2E"])
        sheet.append(["Description","Quantity","Unit","Unit price","Amount"])
        sheet.append(["Synthetic pipeline goods",2,"pcs","3.00","=B3*D3"])
        output=io.BytesIO();book.save(output)
        temp_path=self.fixture.add_document(2,output.getvalue(),"synthetic-e2e-invoice.xlsx",scan="TEMP")
        with self.fixture.sessions() as db:
            db.get(DraftDocument,1).doc_code="PACKING"
            job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==2));job.work_status="QUEUED"
            db.get(DraftDocument,2).status="pending";db.commit()
        scanner=type("SyntheticCleanScanner",(),{"scan":lambda self,data:ScanVerdict("CLEAN","synthetic-test",None)})()
        with self.fixture.sessions() as db:
            self.assertTrue(pipeline.run_one(db,scanner))
        result=inspect_invoice_lines(1,1)
        self.assertEqual(len(result["candidates"]),1,result)
        self.assertEqual(result["candidates"][0]["document_id"],2)
        self.assertIn("formula_value_unresolved",result["candidates"][0]["issues"])
        self.assertEqual(temp_path.read_bytes(),output.getvalue())
        with self.fixture.sessions() as db:
            job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==2))
            self.assertEqual((job.scan_status,job.work_status),("CLEAN","COMPLETE"))
            self.assertEqual(len(job.extraction["structured_rows"]),3)

    def setUp(self):
        self.helper=fixtures.SourceChoiceTests();self.helper.setUp();self.addCleanup(self.helper.doCleanups)
        self.fixture=self.helper.fixture
        with self.fixture.sessions() as db:
            doc=db.get(DraftDocument,1);doc.filename="synthetic-invoice.xlsx";doc.doc_code="INV"
            job=db.scalar(select(DocumentIngest));job.extraction={"method":"xlsx_cells","text":"Synthetic unchanged text","structured_rows":rows(),"structured_rows_limited":False}
            db.commit()

    def mutate_artifact(self,operation):
        with self.fixture.sessions() as db:
            job=db.scalar(select(DocumentIngest));value=deepcopy(job.extraction);operation(value);job.extraction=value;db.commit()

    def test_rows_preserve_raw_decimal_text_locations_and_never_map_or_sum(self):
        result=inspect_invoice_lines(1,1)
        self.assertEqual(len(result["candidates"]),2)
        candidate=result["candidates"][0]
        quantity=next(x for x in candidate["observations"] if x["field"]=="quantity")
        self.assertEqual(quantity["value"],"1,25")
        self.assertEqual(quantity["coordinate"],"B2")
        self.assertTrue(candidate["requires_review"])
        self.assertFalse(candidate["eligible_for_mapping"] or result["changed"] or result["complete"] or result["ready_for_submission"])
        self.assertNotIn("total",result)

    def test_artifact_only_change_changes_line_fingerprint_not_scalar_context(self):
        first=inspect_invoice_lines(1,1)
        self.mutate_artifact(lambda a:a["structured_rows"][1]["cells"][0].update(text="Changed synthetic goods"))
        second=inspect_invoice_lines(1,1)
        self.assertEqual(first["evidence_fingerprint"],second["evidence_fingerprint"])
        self.assertNotEqual(first["line_evidence_fingerprint"],second["line_evidence_fingerprint"])
        self.assertNotEqual(first["candidates"][0]["candidate_id"],second["candidates"][0]["candidate_id"])

    def test_formula_value_is_unresolved_and_legacy_values_remain_marked(self):
        source=rows();source[1]["cells"][4].update(text="",kind="formula_unresolved")
        observations,_=row_observations(source)
        amount=next(c for c in observations[0]["observations"] if c["field"]=="line_amount")
        self.assertIsNone(amount["value"])
        self.assertIn("formula_value_unresolved",observations[0]["issues"])
        source=rows()
        for r in source:
            r["source"]["kind"]="xls"
            for c in r["cells"]:
                c["kind"]="cached_or_literal";c.pop("coordinate",None)
        observations,_=row_observations(source)
        self.assertIn("legacy_cached_value",observations[0]["issues"])

    def test_gaps_sheet_changes_subtotals_and_uncertain_tables_do_not_inherit_headers(self):
        source=rows()[:2]+[row(4,["Gap goods","1","kg","2.00","2.00"]),row(5,["Other sheet goods","1","kg","2.00","2.00"],sheet="Other")]
        self.assertEqual(len(row_observations(source)[0]),1)
        source=rows()[:2]+[row(3,["Total","","","","2.50"]),row(4,["Footer","1","kg","1.00","1.00"])]
        self.assertEqual(len(row_observations(source)[0]),1)
        source=rows();source[0]["structure_uncertain"]=True
        self.assertEqual(row_observations(source)[0],[])

    def test_footer_without_quantity_is_not_treated_as_goods(self):
        source=rows()[:2]+[row(3,["Shipping","","","","20.00"])]
        observations,issues=row_observations(source)
        self.assertEqual(len(observations),1)
        self.assertIn("line_quantity_unavailable",issues)

    def test_duplicate_header_columns_are_ambiguous(self):
        source=[row(1,["Description","Quantity","Quantity","Amount"]),row(2,["Goods","1","2","2.00"])]
        lines,issues=row_observations(source)
        self.assertEqual(lines,[]);self.assertIn("table_headers_ambiguous",issues)

    def test_explicit_mass_headers_preserve_units_without_assuming_kilograms(self):
        source=[row(1,["Description","Quantity","Amount","Net weight","Gross mass","Mass unit"]),
                row(2,["Synthetic goods","2","4.00","1,25","1.50","lb"])]
        lines,issues=row_observations(source)
        self.assertEqual(issues,[])
        cells={cell["field"]:cell for cell in lines[0]["observations"]}
        self.assertEqual(cells["net_weight"]["value"],"1,25")
        self.assertEqual(cells["gross_weight"]["coordinate"],"E2")
        self.assertEqual(cells["mass_unit"]["value"],"lb")
        self.assertFalse(lines[0]["eligible_for_mapping"])
        ambiguous=[row(1,["Description","Quantity","Amount","Net mass","Net weight"]),
                   row(2,["Synthetic goods","2","4.00","1","2"])]
        self.assertEqual(row_observations(ambiguous),([], ["table_headers_ambiguous"]))

    def test_limited_or_malformed_sidecar_never_produces_partial_candidates(self):
        self.mutate_artifact(lambda a:a.update(structured_rows_limited=True))
        self.assertEqual(inspect_invoice_lines(1,1)["candidates"],[])
        self.mutate_artifact(lambda a:a.update(structured_rows_limited="false"))
        result=inspect_invoice_lines(1,1)
        self.assertEqual(result["candidates"],[]);self.assertIn("structured_rows_invalid",result["issues"])

    def test_changed_bytes_and_foreign_receipt_are_unavailable(self):
        with self.fixture.sessions() as db:
            job=db.scalar(select(DocumentIngest));job.client_id=2;db.commit()
        self.assertEqual(inspect_invoice_lines(1,1)["candidates"],[])
        with self.fixture.sessions() as db:
            job=db.scalar(select(DocumentIngest));job.client_id=1;db.commit()
            path=packages.get_imap_storage_dir()/db.get(DraftDocument,1).storage_key
        path.write_bytes(b"Changed synthetic bytes")
        self.assertEqual(inspect_invoice_lines(1,1)["candidates"],[])

    def test_read_only_idempotent_and_tenant_scoped(self):
        with self.fixture.sessions() as db:before=deepcopy(db.get(OrderDraft,1).extracted_data)
        self.assertEqual(inspect_invoice_lines(1,1),inspect_invoice_lines(1,1))
        with self.fixture.sessions() as db:self.assertEqual(before,db.get(OrderDraft,1).extracted_data)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):inspect_invoice_lines(1,2)

    def test_value_proposals_are_bound_to_current_source_and_keep_writes_disabled(self):
        first=inspect_invoice_lines(1,1)
        proposal=first["candidates"][0]["value_proposals"]
        self.assertTrue(proposal["requires_review"])
        self.assertFalse(proposal["eligible_for_mapping"] or proposal["ready_for_submission"])
        before=deepcopy(first)
        self.assertEqual(first,inspect_invoice_lines(1,1))
        self.assertEqual(first,before)
        self.mutate_artifact(lambda a:a["structured_rows"][1]["cells"][1].update(text="1,50"))
        latest=inspect_invoice_lines(1,1)
        self.assertNotEqual(first["line_evidence_fingerprint"],latest["line_evidence_fingerprint"])
        self.assertNotEqual(first["candidates"][0]["candidate_id"],latest["candidates"][0]["candidate_id"])
        self.assertNotEqual(proposal,latest["candidates"][0]["value_proposals"])


if __name__=="__main__":unittest.main()
