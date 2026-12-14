from copy import deepcopy
from uuid import uuid4
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import event, select, text
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import mass_proposal, line_choices, invoice_lines
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest
import test_preparation_form_preflight as fixtures
import test_preparation_invoice_lines as rows_fixture


class MassProposalTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormPreflightTests()
        self.helper.setUp(); self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture; self.record_id = self.helper.record_id
        self.enterContext(patch.object(packages, "SessionLocal", self.fixture.sessions))
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.filename = "synthetic-masses.xlsx"; doc.doc_code = "INV"
            self.job_id = db.scalar(select(DocumentIngest.id).where(DocumentIngest.draft_document_id == 1))
            job = db.get(DocumentIngest, self.job_id)
            job.extraction = {"method": "xlsx_cells", "text": "Synthetic unchanged text",
                "structured_rows": [rows_fixture.row(1,["Description","Quantity","Amount","Net weight","Gross weight","Mass unit"]),
                                    rows_fixture.row(2,["Synthetic item","1","3.00","1,25","2.50","kg"])],
                "structured_rows_limited": False}
            db.commit()
        def number(data):
            ship = next(n for n in data["metadata"]["declaration_template"]["children"] if n["tag"] == "GoodsShipment")
            item = next(n for n in ship["children"] if n["tag"] == "GoodsItem")
            next(n for n in item["children"] if n["tag"] == "goodsItemNumber")["text"] = "1"
        self.helper.modify_latest(number, version=2)
        lines = invoice_lines.inspect_invoice_lines(1,1)
        candidate = lines["candidates"][0]
        observation = next(o for o in candidate["value_proposals"]["numeric_observations"] if o["field"] == "net_weight")
        journal = line_choices.record_line_choices(1,1,request_id=str(uuid4()),expected_revision=0,
            expected_line_evidence_fingerprint=lines["line_evidence_fingerprint"],reviewed_values=True,
            selections=[{"candidate_id":candidate["candidate_id"],"observation_id":observation["id"],
                         "notation":"decimal_comma","reason":"Synthetic original reviewed"}])
        self.receipt = journal["entries"][0]["receipt"]

    def payload(self, selected=True):
        report = self.helper.inspect()
        lines = invoice_lines.inspect_invoice_lines(1,1)
        return {"expected_dataset_id":report["dataset_id"],"expected_dataset_sha256":report["dataset_sha256"],
                "expected_preflight_fingerprint":report["fingerprint"],
                "expected_line_evidence_fingerprint":lines["line_evidence_fingerprint"],
                "expected_line_choices_revision":1,
                "placements":[{"receipt_sha256":self.receipt["receipt_sha256"],
                    "observation_id":self.receipt["choices"][0]["observation_id"],"target_goods_item_number":1,
                    "reviewed_mass_unit":True,"reviewed_correspondence":True,
                    "reason":"This source row matches this item"}] if selected else []}

    def preview(self, payload=None, actor=1):
        return mass_proposal.preview_mass_proposal(1,actor,self.record_id,**(payload or self.payload()))

    def mutate_item(self, operation):
        def change(data):
            ship = next(n for n in data["metadata"]["declaration_template"]["children"] if n["tag"] == "GoodsShipment")
            operation(ship, next(n for n in ship["children"] if n["tag"] == "GoodsItem"))
        self.helper.modify_latest(change, version=3)

    def test_preview_is_read_only_deterministic_and_not_ready(self):
        writes = []
        def capture(_c,_cur,statement,_p,_ctx,_many):
            if statement.lstrip().upper().startswith(("INSERT","UPDATE","DELETE","REPLACE")):
                writes.append(statement)
        payload = self.payload()
        event.listen(self.fixture.engine,"before_cursor_execute",capture)
        try:
            result = self.preview(payload)
            self.assertEqual(result,self.preview(payload))
        finally:
            event.remove(self.fixture.engine,"before_cursor_execute",capture)
        self.assertEqual(writes,[])
        self.assertEqual(result["state"],"proposed")
        self.assertEqual(result["placements"][0]["assessment"]["proposed_value"],"1.25")
        for key in ("changed","eligible_for_mapping","business_rules_checked","ready_for_submission","handoff_available"):
            self.assertIs(result[key],False)
        self.assertEqual(self.preview(self.payload(False))["state"],"awaiting_selection")

    def test_stale_dataset_ledger_and_source_rejected(self):
        payload = self.payload()
        for key,value in (("expected_dataset_id",999),("expected_dataset_sha256","a"*64),
                          ("expected_preflight_fingerprint","a"*64),("expected_line_choices_revision",2),
                          ("expected_line_evidence_fingerprint","a"*64)):
            bad = deepcopy(payload); bad[key] = value
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview(bad)
        with self.fixture.sessions() as db:
            doc=db.get(DraftDocument,1);doc.filename="changed.xlsx";db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview(payload)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview(self.payload())

    def test_missing_duplicate_item_or_duplicate_placement_fails_closed(self):
        payload=self.payload(); payload["placements"][0]["target_goods_item_number"]=2
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview(payload)
        payload=self.payload();payload["placements"]*=2
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview(payload)
        self.mutate_item(lambda ship,item: ship["children"].append(deepcopy(item)))
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview()

    def test_existing_different_mass_blocks_equal_preserves_original(self):
        def mass(ship,item):
            leaf=next((n for n in item["children"] if n["tag"]=="netMass"),None)
            if leaf is None:item["children"].append({"tag":"netMass","text":"9","children":[]})
            else:leaf["text"]="9"
        self.mutate_item(mass)
        result=self.preview()
        self.assertEqual(result["state"],"blocked")
        self.assertEqual(result["placements"][0]["assessment"]["diagnostics"],["mass_existing_value_conflict"])

    def test_existing_equal_lexical_mass_is_preserved(self):
        def mass(ship,item):
            leaf=next((n for n in item["children"] if n["tag"]=="netMass"),None)
            if leaf is None:item["children"].append({"tag":"netMass","text":"+01.2500","children":[]})
            else:leaf["text"]="+01.2500"
        self.mutate_item(mass)
        result=self.preview()
        self.assertEqual(result["placements"][0]["assessment"]["status"],"already_present")
        self.assertEqual(result["placements"][0]["current_value"],"+01.2500")
        self.assertEqual(result,self.preview())

    def test_receipt_missing_or_internally_rehashed_value_is_rejected(self):
        payload=self.payload();payload["placements"][0]["receipt_sha256"]="a"*64
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview(payload)
        with self.fixture.sessions() as db:
            draft=db.get(OrderDraft,1);data=deepcopy(draft.extracted_data)
            receipt=data[line_choices.LEDGER_KEY]["entries"][0]
            receipt["choices"][0].update(raw_value="5,00",decimal_value="5.00")
            receipt["receipt_sha256"]=packages._digest({k:v for k,v in receipt.items() if k!="receipt_sha256"})
            draft.extracted_data=data;db.commit()
        # Even a self-consistent journal hash is not a substitute for the
        # freshly extracted source option on the same original cell.
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview()

    def test_explicit_strict_dto_and_foreign_access_before_sources(self):
        payload=self.payload()
        for value in (False,1,"true"):
            bad=deepcopy(payload);bad["placements"][0]["reviewed_mass_unit"]=value
            with self.assertRaises(ValidationError):mass_proposal.MassProposalIn.model_validate(bad)
        bad=deepcopy(payload);bad["placements"][0]["decimal_value"]="999"
        with self.assertRaises(ValidationError):mass_proposal.MassProposalIn.model_validate(bad)
        with patch.object(invoice_lines,"inspect_invoice_lines_in_session",side_effect=AssertionError("source read")):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):self.preview(payload,actor=2)

    def test_source_change_during_calculation_rechecked(self):
        original=mass_proposal.assess_mass_placement
        def drift(*args,**kwargs):
            with self.fixture.sessions() as db:
                doc=db.get(DraftDocument,1);doc.filename="late-change.xlsx";db.commit()
            return original(*args,**kwargs)
        with patch.object(mass_proposal,"assess_mass_placement",side_effect=drift):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview()

    def test_record_archived_during_calculation_rechecks_editability(self):
        original=mass_proposal.assess_mass_placement
        def archive(*args,**kwargs):
            with self.fixture.sessions() as db:
                db.execute(text("UPDATE records SET is_archived=:archived WHERE id=:id"),
                           {"archived":True,"id":self.record_id});db.commit()
            return original(*args,**kwargs)
        with patch.object(mass_proposal,"assess_mass_placement",side_effect=archive):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview()
