"""Local-only preparation API integration, synthetic RAM DB and EML."""
import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
import test_preparation_clarifications as clarification_fixtures
import test_preparation_review_artifact as artifact_fixtures
import test_preparation_source_choices as choice_fixtures
from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user, get_db
from app.models import User


def client_for(fixture):
    app = FastAPI()
    app.include_router(order_drafts.router, prefix="/api")
    def database():
        with fixture.sessions() as db:
            yield db
    with fixture.sessions() as db:
        actor = db.get(User, 1)
        _ = actor.role
        db.expunge(actor)
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: actor
    return TestClient(app), actor


class PreparationApiTests(unittest.TestCase):
    def test_known_gap_manual_assessment_api_preserves_blockers_and_history(self):
        from uuid import uuid4
        import json
        helper = artifact_fixtures.PreparationReviewArtifactTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        artifact = helper.build()
        client, actor = client_for(helper.fixture)
        base = "/api/admin/order_drafts/1/preparation"
        with client:
            report = client.get(base + "/business_review").json()
            original_blockers = report["hard_blockers"]
            source = artifact["attachment_manifest"]["accepted"][0]
            payload = {"request_id": str(uuid4()), "expected_report_fingerprint": report["fingerprint"],
                       "expected_binding_fingerprint": report["binding_fingerprint"],
                       "gap_id": report["gaps"][0]["gap_id"], "result": "satisfied",
                       "applicable_rule": "Synthetic rule citation", "authority_title": "Synthetic review basis",
                       "authority_version": "synthetic-v1", "authority_section": "Synthetic section 1",
                       "rationale": "Synthetic manual assessment, not final authorization",
                       "evidence_refs": [{"document_id": source["document_ids"][0],
                                          "sha256": source["sha256"], "locator": "Synthetic page 1"}],
                       "reviewed_gap": True, "supersedes_request_id": None}
            for change in ({"reviewed_gap": 1}, {"evidence_refs": []},
                           {"authority_title": "\ud800"}):
                response = client.post(base + "/business_assessments",
                                       content=json.dumps(dict(payload, **change)).encode("utf-8"),
                                       headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(client.get(base + "/business_assessments").json()["items"], [])
            made = client.post(base + "/business_assessments", json=payload)
            self.assertEqual(made.status_code, 200, made.text)
            self.assertFalse(made.json()["ready_for_submission"] or made.json()["handoff_available"])
            self.assertEqual(made.json()["hard_blockers"], original_blockers)
            self.assertEqual(client.post(base + "/business_assessments", json=payload).status_code, 200)
            self.assertEqual(client.get(base + "/business_review").json(), report)
            revised = dict(payload, request_id=str(uuid4()), result="unresolved", evidence_refs=[],
                           supersedes_request_id=payload["request_id"])
            replaced = client.post(base + "/business_assessments", json=revised)
            self.assertEqual(replaced.status_code, 200, replaced.text)
            self.assertEqual(sorted(item["state"] for item in replaced.json()["items"]),
                             ["current", "superseded"])
            actor.id = 2
            self.assertEqual(client.get(base + "/business_assessments").status_code, 403)
            self.assertEqual(client.post(base + "/business_assessments", json=payload).status_code, 403)

    def test_business_review_requirements_are_read_only_current_and_tenant_scoped(self):
        from copy import deepcopy
        from sqlalchemy import text
        from app.models import DraftDocument, OrderDraft

        helper = artifact_fixtures.PreparationReviewArtifactTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        artifact = helper.build()
        client, actor = client_for(helper.fixture)
        base = "/api/admin/order_drafts/1/preparation/business_review"
        with helper.fixture.sessions() as db:
            before = (deepcopy(db.get(OrderDraft, 1).extracted_data),
                      db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(),
                      list(db.execute(text("SELECT * FROM record_datasets ORDER BY id")).all()))
        with client:
            response = client.get(base)
            self.assertEqual(response.status_code, 200, response.text)
            report = response.json()
            inventory = report["rule_inventory"]
            scope_inventory = report["scope_inventory"]
            self.assertEqual(scope_inventory["contract_version"], "1")
            self.assertEqual(scope_inventory["catalog_version"], "1")
            self.assertEqual(scope_inventory["scope"], "preparation_scope_dimensions")
            self.assertEqual(len(scope_inventory["dimensions"]), 8)
            self.assertEqual(len({item["id"] for item in scope_inventory["dimensions"]}), 8)
            self.assertRegex(scope_inventory["catalog_sha256"], r"^[0-9a-f]{64}$")
            self.assertFalse(scope_inventory["inventory_exhaustive"])
            self.assertFalse(scope_inventory["case_applicability_assessed"])
            self.assertEqual(inventory["profile_sha256"], artifact["binding"]["business_rule_catalog_sha256"])
            self.assertEqual(inventory["summary"]["definition_count"], 108)
            self.assertEqual(inventory["summary"]["schema_linked_rule_count"], 108)
            self.assertFalse(inventory["official_source_provenance_verified"] or inventory["inventory_exhaustive"])
            self.assertEqual(inventory['summary']['validator_declared_rule_count'], 137)
            self.assertEqual(len(inventory['summary']['unmatched']['schema_links_without_validator_declaration']), 6)
            external = [gap for gap in report['gaps'] if gap['rules'] == ['R587LT']]
            self.assertEqual(len(external), 1)
            self.assertEqual(external[0]['kind'], 'pending_condition')
            self.assertEqual(external[0]['path'], 'Declaration/lrn[1]')
            context = artifact['profile_inspection']['uniqueness_context']
            self.assertFalse(context['external_check_performed'])
            self.assertIsNone(context['unique'])
            self.assertNotEqual(context['sender_identification_number'], context['sender_path'])
            office_gaps = [gap for gap in report['gaps'] if gap['rules'] in (['R731LT'], ['R1236LT'])]
            self.assertEqual({gap['path'] for gap in office_gaps}, {
                'Declaration/CustomsOfficeOfExport[1]/referenceNumber[1]',
                'Declaration/CustomsOfficeOfPresentation[1]/referenceNumber[1]',
                'Declaration/CustomsOfficeOfExit[1]/referenceNumber[1]'})
            self.assertTrue(all(gap['kind'] == 'pending_condition' for gap in office_gaps))
            self.assertFalse(report["ready_for_submission"])
            self.assertFalse(report["changed"])
            self.assertNotIn("xml_text", report)
            self.assertNotIn("dataset_snapshot", report)
            self.assertEqual(client.get(base).json(), report)
            actor.id = 2
            self.assertEqual(client.get(base).status_code, 403)
            actor.id = 1
            with helper.fixture.sessions() as db:
                after = (deepcopy(db.get(OrderDraft, 1).extracted_data),
                         db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(),
                         list(db.execute(text("SELECT * FROM record_datasets ORDER BY id")).all()))
                self.assertEqual(before, after)
                doc = db.get(DraftDocument, 1)
                doc.extracted_fields = dict(doc.extracted_fields or {}, synthetic_change="stale")
                db.commit()
            self.assertEqual(client.get(base).status_code, 409)

    def assert_strict_review_flag(self, client, fixture, url, payload, field):
        from copy import deepcopy
        from sqlalchemy import inspect as inspect_db, text
        from app.models import OrderDraft

        has_datasets = inspect_db(fixture.engine).has_table("record_datasets")

        def snapshot():
            with fixture.sessions() as db:
                return (deepcopy(db.get(OrderDraft, 1).extracted_data),
                        db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(),
                        list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 "
                                             "FROM record_datasets ORDER BY id")).all())
                        if has_datasets else None)

        before = snapshot()
        for value in (1, 1.0, False, 0, "true", None):
            with self.subTest(field=field, invalid_value=repr(value)):
                response = client.post(url, json=dict(payload, **{field: value}))
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(snapshot(), before)

    def test_actual_template_writer_frozen_dataset_can_be_read_without_rehash_or_writes(self):
        import json
        from sqlalchemy import text
        import test_preparation_form_save as fixtures
        from app.domain.preparation.record_adapter import load_frozen_dataset
        helper = fixtures.PreparationFormSaveTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        with helper.fixture.sessions() as db:
            saved = helper.save(db)
            row = db.execute(text("SELECT id,dataset_json,dataset_sha256 FROM record_datasets WHERE record_id=:id"),
                             {"id": saved["id"]}).mappings().one()
            # Synthetic fixture state only: this does not exercise or authorize freeze.
            db.execute(text("UPDATE record_datasets SET status='frozen' WHERE id=:id"), {"id": row["id"]})
            db.commit()
            before = {table: db.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
                      for table in ("records", "record_datasets", "audit_log")}
            record, loaded, data = load_frozen_dataset(db, saved["id"], row["id"], 1)
            self.assertEqual(record["id"], saved["id"])
            self.assertEqual(loaded["dataset_sha256"], row["dataset_sha256"])
            self.assertEqual(data, json.loads(row["dataset_json"]))
            after = {table: db.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
                     for table in ("records", "record_datasets", "audit_log")}
            self.assertEqual(before, after)

    def test_reviewed_reference_apply_creates_one_version_and_retry_is_idempotent(self):
        import json
        from uuid import uuid4
        from sqlalchemy import text
        import test_preparation_reference_proposal as fixtures
        helper = fixtures.PreparationReferenceProposalTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        client, actor = client_for(helper.fixture)
        base = f"/api/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}"
        with client:
            proposal_payload = helper.payload([helper.item_transport()])
            proposal = client.post(base + "/reference_proposal", json=proposal_payload)
            self.assertEqual(proposal.status_code, 200, proposal.text)
            payload = dict(proposal_payload, request_id=str(uuid4()), reviewed_placements=True,
                           reason="Synthetic reviewed transport placement",
                           expected_proposal_fingerprint=proposal.json()["proposal_fingerprint"])
            with helper.fixture.sessions() as db:
                source = db.execute(text("SELECT * FROM record_datasets WHERE id=:id"),
                                    {"id": proposal_payload["expected_dataset_id"]}).one()
                count = db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
            for invalid in (dict(payload, reviewed_placements=1), dict(payload, reviewed_placements=False),
                            dict(payload, placements=[]), dict(payload, submit=True)):
                self.assertEqual(client.post(base + "/reference_proposal/apply", json=invalid).status_code, 422)
            malformed = dict(payload, reason="\ud800")
            response = client.post(base + "/reference_proposal/apply", content=json.dumps(malformed).encode("utf-8"),
                                   headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 422, response.text)
            actor.id = 2
            self.assertEqual(client.post(base + "/reference_proposal/apply", json=payload).status_code, 403)
            actor.id = 1
            response = client.post(base + "/reference_proposal/apply", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertTrue(result["changed"])
            self.assertEqual(result["source_dataset_id"], proposal_payload["expected_dataset_id"])
            self.assertFalse(result["ready_for_submission"] or result["handoff_available"])
            self.assertTrue(result["template_review_required"])
            replay = client.post(base + "/reference_proposal/apply", json=payload)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertTrue(replay.json()["replayed"])
            self.assertEqual(replay.json()["dataset_id"], result["dataset_id"])
            self.assertEqual(client.post(base + "/reference_proposal/apply", json=dict(payload, reason="Changed intent")).status_code, 409)
            report = client.get(base + "/preflight").json()
            self.assertEqual(report["dataset_id"], result["dataset_id"])
            self.assertTrue(any("/GoodsItem[1]/TransportDocument[1]" in row["path"]
                                for row in report["attachment_preflight"]["canonical_occurrences"]))
            fresh_payload = helper.payload([helper.item_transport()], report=report)
            fresh_proposal = client.post(base + "/reference_proposal", json=fresh_payload).json()
            no_op_payload = dict(fresh_payload, request_id=str(uuid4()), reviewed_placements=True,
                                 reason="Existing reference reviewed", expected_proposal_fingerprint=fresh_proposal["proposal_fingerprint"])
            no_op = client.post(base + "/reference_proposal/apply", json=no_op_payload)
            self.assertEqual(no_op.status_code, 200, no_op.text)
            self.assertFalse(no_op.json()["changed"])
            with helper.fixture.sessions() as db:
                self.assertEqual(db.execute(text("SELECT * FROM record_datasets WHERE id=:id"),
                                            {"id": proposal_payload["expected_dataset_id"]}).one(), source)
                self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_datasets WHERE record_id=:id"),
                                            {"id": helper.record_id}).scalar_one(), 2)
                self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(), count + 1)

    def test_document_reference_proposal_api_requires_explicit_targets_and_has_no_writes(self):
        import test_preparation_attachment_preflight as fixtures
        from sqlalchemy import text
        helper = fixtures.PreparationAttachmentPreflightTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        helper.prepare()
        client, actor = client_for(helper.fixture)
        base = f"/api/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}"
        with client:
            report = client.get(base + "/preflight").json()
            payload = {"expected_dataset_id": report["dataset_id"],
                       "expected_dataset_sha256": report["dataset_sha256"],
                       "expected_preflight_fingerprint": report["fingerprint"],
                       "expected_plan_fingerprint": report["attachment_preflight"]["plan"]["fingerprint"],
                       "placements": []}
            with helper.fixture.sessions() as db:
                before = {table: db.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
                          for table in ("records", "record_datasets", "audit_log")}
            response = client.post(base + "/reference_proposal", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            options = response.json()
            ref = next(row for row in options["plan_references"] if row["kind"] == "transport")
            target = next(row for row in options["target_options"]
                          if row["kind"] == "transport" and "/GoodsItem[1]" in row["parent_path"])
            payload["placements"] = [{"reference_index": ref["index"], "parent_path": target["parent_path"]}]
            response = client.post(base + "/reference_proposal", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual(body["placements"][0]["state"], "would_add")
            self.assertFalse(body["changed"] or body["business_rules_checked"]
                             or body["ready_for_submission"] or body["handoff_available"])
            self.assertNotIn("tree", body)
            self.assertNotIn("xml", body)
            self.assertEqual(body, client.post(base + "/reference_proposal", json=payload).json())
            payload["placements"][0]["number"] = "CLIENT_OVERRIDE"
            self.assertEqual(client.post(base + "/reference_proposal", json=payload).status_code, 422)
            payload["placements"][0].pop("number")
            import json
            malformed = dict(payload, placements=[{"reference_index": ref["index"], "parent_path": "\ud800"}])
            response = client.post(base + "/reference_proposal", content=json.dumps(malformed).encode("utf-8"),
                                   headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 422, response.text)
            for invalid in (dict(payload, expected_dataset_sha256="\ud800" * 80),
                            dict(payload, unrecognized={"\ud800": "bad"})):
                response = client.post(base + "/reference_proposal", content=json.dumps(invalid).encode("utf-8"),
                                       headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"], "reference_proposal_invalid_utf8")
            stale = dict(payload, expected_plan_fingerprint="0" * 64)
            self.assertEqual(client.post(base + "/reference_proposal", json=stale).status_code, 409)
            actor.id = 2
            self.assertEqual(client.post(base + "/reference_proposal", json=payload).status_code, 403)
            with helper.fixture.sessions() as db:
                after = {table: db.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
                         for table in ("records", "record_datasets", "audit_log")}
            self.assertEqual(before, after)

    def test_item_transport_presence_is_exposed_and_unplanned_reference_is_not_ignored(self):
        import test_preparation_attachment_preflight as fixtures
        from sqlalchemy import text
        helper=fixtures.PreparationAttachmentPreflightTests();helper.setUp();self.addCleanup(helper.doCleanups)
        helper.set_canonical_references()
        def move_transport(data):
            ship=next(n for n in data["metadata"]["declaration_template"]["children"] if n["tag"]=="GoodsShipment")
            consignment=next(n for n in ship["children"] if n["tag"]=="Consignment")
            item=next(n for n in ship["children"] if n["tag"]=="GoodsItem")
            transport=next(n for n in consignment["children"] if n["tag"]=="TransportDocument")
            consignment["children"].remove(transport);item["children"].append(transport)
        helper.helper.modify_latest(move_transport,version=3)
        helper.prepare()
        client,actor=client_for(helper.fixture)
        path=f"/api/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}/preflight"
        with client:
            response=client.get(path);self.assertEqual(response.status_code,200,response.text)
            preview=response.json()["attachment_preflight"]
            self.assertEqual(preview["state"],"matched")
            refs=[row for row in preview["canonical_occurrences"] if row["kind"]=="transport"]
            self.assertEqual(len(refs),1)
            self.assertIn("GoodsItem[1]/TransportDocument[1]",refs[0]["path"])
            self.assertFalse(response.json()["ready_for_submission"])
            def add_unplanned(data):
                ship=next(n for n in data["metadata"]["declaration_template"]["children"] if n["tag"]=="GoodsShipment")
                item=next(n for n in ship["children"] if n["tag"]=="GoodsItem")
                item["children"].append({"tag":"TransportDocument","text":"","children":[
                    {"tag":"type","text":"N730","children":[]},
                    {"tag":"referenceNumber","text":"SYN-UNPLANNED","children":[]}]})
            helper.helper.modify_latest(add_unplanned,version=4)
            with helper.fixture.sessions() as db:
                before=list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all())
                audit=db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
            result=client.get(path);self.assertEqual(result.status_code,200,result.text)
            preview=result.json()["attachment_preflight"]
            self.assertEqual(preview["state"],"mismatch")
            self.assertIn({"kind":"transport","code":"N730","number":"SYN-UNPLANNED"},preview["comparison"]["missing_in_plan"])
            with helper.fixture.sessions() as db:
                self.assertEqual(before,list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all()))
                self.assertEqual(audit,db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one())

    def test_full_ie515_preview_is_bound_read_only_and_requires_explicit_role(self):
        import test_preparation_ie515_preview as fixtures
        from sqlalchemy import text
        from app.models import DraftDocument
        helper=fixtures.PreparationIe515PreviewTests();helper.setUp();self.addCleanup(helper.doCleanups)
        helper.set_full_tree()
        client,actor=client_for(helper.fixture)
        base=f"/api/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}"
        with helper.fixture.sessions() as db:
            before=list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all())
            audits=db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        with client:
            report=client.get(base+"/preflight").json()
            payload={"expected_dataset_id":report["dataset_id"],"expected_dataset_sha256":report["dataset_sha256"],
                "expected_preflight_fingerprint":report["fingerprint"]}
            self.assertEqual(client.post(base+"/ie515_preview",json=payload).status_code,422)
            payload["sender_role"]="declarant"
            response=client.post(base+"/ie515_preview",json=payload)
            self.assertEqual(response.status_code,200,response.text)
            preview=response.json()
            self.assertEqual(preview["state"],"valid")
            self.assertTrue(preview["checked"] and preview["valid"] and preview["full_scope"] and preview["envelope_checked"])
            self.assertEqual(len(preview["schema_hashes"]),4)
            self.assertEqual(preview["base_preflight_fingerprint"],report["fingerprint"])
            self.assertFalse(preview["changed"] or preview["business_rules_checked"] or preview["ready_for_submission"] or preview["handoff_available"])
            repeated=client.post(base+"/ie515_preview",json=payload)
            self.assertEqual(repeated.status_code,200,repeated.text)
            self.assertNotEqual(preview["xml_sha256"],repeated.json()["xml_sha256"])
            self.assertEqual(report,client.get(base+"/preflight").json())
            self.assertEqual(client.post(base+"/ie515_preview",json=dict(payload,expected_dataset_sha256="0"*64)).status_code,409)
            with helper.fixture.sessions() as db:
                doc=db.get(DraftDocument,1);doc.extracted_fields=dict(doc.extracted_fields,currency="USD");db.commit()
            self.assertEqual(client.post(base+"/ie515_preview",json=payload).status_code,409)
            actor.id=2
            self.assertEqual(client.post(base+"/ie515_preview",json=payload).status_code,403)
        with helper.fixture.sessions() as db:
            self.assertEqual(before,list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all()))
            self.assertEqual(audits,db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one())

    def test_draft_review_receipt_keeps_flags_and_rejects_stale_replay(self):
        import test_preparation_form_save as fixtures
        from sqlalchemy import text
        from uuid import uuid4
        from app.models import DraftDocument
        helper=fixtures.PreparationFormSaveTests();helper.setUp();self.addCleanup(helper.doCleanups)
        with helper.fixture.sessions() as db:
            saved=helper.save(db)
            before=list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all())
            audit_before=db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        client,actor=client_for(helper.fixture)
        base=f"/api/admin/order_drafts/1/preparation/saved_forms/{saved['id']}"
        with client:
            preflight=client.get(base+"/preflight").json()
            history=client.get(base+"/draft_reviews")
            self.assertEqual(history.status_code,200,history.text)
            self.assertEqual(history.json()["items"],[])
            payload={"request_id":str(uuid4()),"expected_dataset_id":preflight["dataset_id"],
                "expected_dataset_sha256":preflight["dataset_sha256"],"expected_preflight_fingerprint":preflight["fingerprint"],
                "reviewed_snapshot":True,"reason":"Synthetic review; business checks remain open"}
            rejected=dict(payload,reviewed_snapshot=False)
            self.assertEqual(client.post(base+"/draft_reviews",json=rejected).status_code,422)
            self.assert_strict_review_flag(client, helper.fixture, base+"/draft_reviews", payload, "reviewed_snapshot")
            self.assertEqual(client.post(base+"/draft_reviews",json=dict(payload,reason="Bad\x00note")).status_code,422)
            result=client.post(base+"/draft_reviews",json=payload)
            self.assertEqual(result.status_code,200,result.text)
            receipt=result.json()["items"][0]["receipt"]
            self.assertTrue(result.json()["changed"])
            self.assertEqual(result.json()["items"][0]["state"],"current")
            self.assertEqual(receipt["observed"]["blockers"],preflight["blockers"])
            self.assertFalse(result.json()["ready_for_submission"] or result.json()["handoff_available"])
            replay=client.post(base+"/draft_reviews",json=payload)
            self.assertEqual(replay.status_code,200,replay.text)
            self.assertTrue(replay.json()["replayed"])
            self.assertFalse(replay.json()["changed"])
            self.assertEqual(client.get(base+"/preflight").json(),preflight)
            self.assertEqual(client.post(base+"/draft_reviews",json=dict(payload,reason="Different intent")).status_code,409)
            with helper.fixture.sessions() as db:
                doc=db.get(DraftDocument,1);doc.extracted_fields=dict(doc.extracted_fields,currency="USD");db.commit()
            stale=client.get(base+"/draft_reviews").json()
            self.assertEqual(stale["items"][0]["state"],"stale")
            self.assertEqual(stale["items"][0]["receipt"],receipt)
            self.assertEqual(client.post(base+"/draft_reviews",json=payload).status_code,409)
            actor.id=2
            self.assertEqual(client.get(base+"/draft_reviews").status_code,403)
            self.assertEqual(client.post(base+"/draft_reviews",json=payload).status_code,403)
        with helper.fixture.sessions() as db:
            self.assertEqual(before,list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all()))
            self.assertEqual(audit_before+1,db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one())

    def test_draft_attachment_preflight_is_read_only_and_scoped(self):
        import test_preparation_form_save as fixtures
        from sqlalchemy import text
        helper=fixtures.PreparationFormSaveTests();helper.setUp();self.addCleanup(helper.doCleanups)
        with helper.fixture.sessions() as db:
            saved=helper.save(db)
            lrn=db.execute(text("SELECT lrn FROM records WHERE id=:id"),{"id":saved["id"]}).scalar_one()
        selection=helper.fixture.selection();selection["lrn"]=lrn
        helper.fixture.prepare(selection)
        with helper.fixture.sessions() as db:
            before=list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all())
            count=db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        client,actor=client_for(helper.fixture)
        path=f"/api/admin/order_drafts/1/preparation/saved_forms/{saved['id']}/preflight"
        with client:
            response=client.get(path)
            self.assertEqual(response.status_code,200,response.text)
            report=response.json();preview=report["attachment_preflight"]
            self.assertEqual(preview["scope"],"draft_attachment_presence_only")
            self.assertEqual(preview["state"],"mismatch")
            self.assertTrue(preview["identity"]["lrn_matches"])
            self.assertEqual(preview["package"]["state"],"prepared")
            self.assertEqual(len(preview["plan_references"]),3)
            self.assertEqual(len(preview["comparison"]["missing_in_form"]),2)
            self.assertFalse(preview["changed"] or preview["ready_for_submission"] or preview["handoff_available"])
            self.assertEqual(report,client.get(path).json())
            actor.id=2
            self.assertEqual(client.get(path).status_code,403)
        with helper.fixture.sessions() as db:
            self.assertEqual(before,list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all()))
            self.assertEqual(count,db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one())

    def test_preflight_initial_source_freshness_detects_source_drift_without_writes(self):
        import test_preparation_form_save as fixtures
        from sqlalchemy import text
        from app.models import DraftDocument
        helper=fixtures.PreparationFormSaveTests();helper.setUp();self.addCleanup(helper.doCleanups)
        with helper.fixture.sessions() as db:
            saved=helper.save(db)
            before=list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all())
        client,actor=client_for(helper.fixture)
        path=f"/api/admin/order_drafts/1/preparation/saved_forms/{saved['id']}/preflight"
        with client:
            first=client.get(path)
            self.assertEqual(first.status_code,200,first.text)
            self.assertEqual(first.json()["initial_source_freshness"]["state"],"current")
            with helper.fixture.sessions() as db:
                doc=db.get(DraftDocument,1)
                doc.extracted_fields=dict(doc.extracted_fields,currency="USD")
                db.commit()
            second=client.get(path)
            self.assertEqual(second.status_code,200,second.text)
            report=second.json()
            self.assertEqual(report["initial_source_freshness"]["state"],"stale")
            self.assertEqual(report["initial_source_freshness"]["scope"],"initial_save_sources_only")
            self.assertNotEqual(first.json()["fingerprint"],report["fingerprint"])
            self.assertFalse(report["changed"] or report["ready_for_submission"] or report["handoff_available"])
            actor.id=2
            self.assertEqual(client.get(path).status_code,403)
        with helper.fixture.sessions() as db:
            self.assertEqual(before,list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all()))

    def test_projection_refresh_requires_correspondence_and_preserves_prior_versions(self):
        import test_preparation_goods_projection as fixtures
        from sqlalchemy import text
        import json
        helper=fixtures.PreparationGoodsProjectionTests();helper.setUp();self.addCleanup(helper.doCleanups)
        helper.write()
        helper.new_version(lambda data: next(c for c in helper.goods_node(data)["children"] if c["tag"]=="descriptionOfGoods").update(text="Synthetic corrected goods"))
        client,actor=client_for(helper.fixture)
        base=f"/api/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}"
        with client:
            report=client.get(base+"/preflight").json()
            self.assertTrue(report["can_refresh_goods"])
            payload={"expected_dataset_id":report["dataset_id"],"expected_dataset_sha256":report["dataset_sha256"],
                "expected_preflight_fingerprint":report["fingerprint"],"reviewed_projection":True,"reason":"Synthetic correspondence review"}
            self.assertEqual(client.post(base+"/goods_projection/refresh",json=payload).status_code,422)
            payload["reviewed_correspondence"]=True
            for field in ("reviewed_projection", "reviewed_correspondence"):
                self.assert_strict_review_flag(client, helper.fixture, base+"/goods_projection/refresh", payload, field)
            response=client.post(base+"/goods_projection/refresh",json=payload)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()["version_no"],5)
            self.assertFalse(response.json()["ready_for_submission"])
            self.assertEqual(client.post(base+"/goods_projection/refresh",json=payload).status_code,409)
            result=client.get(base+"/preflight").json()
            self.assertEqual(result["projection_state"],"current")
            self.assertFalse(result["can_refresh_goods"])
            actor.id=2
            self.assertEqual(client.post(base+"/goods_projection/refresh",json=payload).status_code,403)
        with helper.fixture.sessions() as db:
            rows=db.execute(text("SELECT version_no,status,dataset_json FROM record_datasets ORDER BY version_no")).all()
            self.assertEqual(len(rows),5)
            self.assertTrue(all(row.status=="draft" for row in rows))
            self.assertEqual(json.loads(rows[2].dataset_json)["goods_items"][0]["description"],"Widget")
            latest=json.loads(rows[4].dataset_json)
            self.assertEqual(latest["goods_items"][0]["description"],"Synthetic corrected goods")
            self.assertTrue(latest["metadata"]["template_review_required"])

    def test_initial_goods_projection_adds_only_draft_version_and_rejects_retry_or_foreign_actor(self):
        import test_preparation_form_preflight as fixtures
        from sqlalchemy import text
        import json
        helper=fixtures.PreparationFormPreflightTests();helper.setUp();self.addCleanup(helper.doCleanups)
        def populate(data):
            shipment=next(c for c in data["metadata"]["declaration_template"]["children"] if c["tag"]=="GoodsShipment")
            item=next(c for c in shipment["children"] if c["tag"]=="GoodsItem")
            for c in item["children"]:
                if c["tag"]=="goodsItemNumber":c["text"]="1"
                if c["tag"]=="descriptionOfGoods":c["text"]="Synthetic API projection goods"
                if c["tag"]=="CommodityCode":
                    for code in c["children"]:
                        if code["tag"]=="harmonisedSystemSubheadingCode":code["text"]="123456"
                        if code["tag"]=="combinedNomenclatureCode":code["text"]="78"
        helper.modify_latest(populate,version=2)
        client,actor=client_for(helper.fixture)
        base=f"/api/admin/order_drafts/1/preparation/saved_forms/{helper.record_id}"
        with client:
            preflight=client.get(base+"/preflight").json()
            self.assertTrue(preflight["can_synchronize_goods"])
            payload={"expected_dataset_id":preflight["dataset_id"],"expected_dataset_sha256":preflight["dataset_sha256"],
                "expected_preflight_fingerprint":preflight["fingerprint"],"reviewed_projection":True,"reason":"Synthetic explicit projection review"}
            from app.models import DraftDocument
            with helper.fixture.sessions() as db:
                doc=db.get(DraftDocument,1)
                doc.extracted_fields=dict(doc.extracted_fields,currency="USD")
                db.commit()
            self.assertEqual(client.post(base+"/goods_projection",json=payload).status_code,409)
            fresh=client.get(base+"/preflight").json()
            self.assertEqual(fresh["initial_source_freshness"]["state"],"stale")
            self.assertTrue(fresh["can_synchronize_goods"])
            payload["expected_preflight_fingerprint"]=fresh["fingerprint"]
            self.assert_strict_review_flag(client, helper.fixture, base+"/goods_projection", payload, "reviewed_projection")
            response=client.post(base+"/goods_projection",json=payload)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()["version_no"],3)
            self.assertFalse(response.json()["ready_for_submission"])
            self.assertEqual(client.post(base+"/goods_projection",json=payload).status_code,409)
            current=client.get(base+"/preflight").json()
            self.assertTrue(current["goods_comparison"]["matches"])
            self.assertFalse(current["dataset_validation"]["ok"] or current["can_synchronize_goods"])
            actor.id=2
            self.assertEqual(client.post(base+"/goods_projection",json=payload).status_code,403)
        with helper.fixture.sessions() as db:
            rows=db.execute(text("SELECT status,dataset_json FROM record_datasets ORDER BY version_no")).all()
            self.assertEqual(len(rows),3)
            self.assertTrue(all(row.status=="draft" for row in rows))
            before,latest=json.loads(rows[0].dataset_json),json.loads(rows[-1].dataset_json)
            self.assertEqual(before["goods_items"],[])
            self.assertEqual(latest["goods_items"][0]["commodity_code"],"12345678")
            self.assertTrue(latest["metadata"]["template_review_required"])

    def test_saved_form_preflight_reports_gap_without_changing_dataset_or_tenant_scope(self):
        import test_preparation_form_save as fixtures
        from sqlalchemy import text
        helper=fixtures.PreparationFormSaveTests();helper.setUp();self.addCleanup(helper.doCleanups)
        with helper.fixture.sessions() as db:
            saved=helper.save(db)
            before=list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all())
        client,actor=client_for(helper.fixture)
        path=f"/api/admin/order_drafts/1/preparation/saved_forms/{saved['id']}/preflight"
        with client:
            response=client.get(path)
            self.assertEqual(response.status_code,200,response.text)
            value=response.json()
            self.assertEqual(value["goods_comparison"]["canonical_count"],1)
            self.assertEqual(value["goods_comparison"]["dataset_count"],0)
            self.assertFalse(value["goods_comparison"]["matches"] or value["dataset_validation"]["ok"])
            self.assertFalse(value["ready_for_submission"] or value["changed"])
            self.assertEqual(value,client.get(path).json())
            actor.id=2
            self.assertEqual(client.get(path).status_code,403)
        with helper.fixture.sessions() as db:
            self.assertEqual(before,list(db.execute(text("SELECT id,status,dataset_json,dataset_sha256 FROM record_datasets")).all()))

    def test_selected_goods_descriptions_build_proposal_and_reject_stale_or_foreign_source(self):
        import test_preparation_invoice_lines as fixtures
        helper=fixtures.InvoiceLineTests();helper.setUp();self.addCleanup(helper.doCleanups)
        client,actor=client_for(helper.fixture)
        base="/api/admin/order_drafts/1/preparation"
        with client:
            rows=client.get(base+"/invoice_lines").json()
            payload={"fields":[],"reviewed_scope":True,"expected_evidence_fingerprint":rows["evidence_fingerprint"],
                "goods_candidate_ids":[rows["candidates"][0]["candidate_id"]],
                "expected_line_evidence_fingerprint":rows["line_evidence_fingerprint"]}
            result=client.post(base+"/declaration_proposal",json=payload)
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()["applied_goods"][0]["description"],"Synthetic goods A")
            self.assertFalse(result.json()["ready_for_submission"] or result.json()["record_created"])
            helper.mutate_artifact(lambda a:a["structured_rows"][1]["cells"][0].update(text="Changed synthetic description"))
            self.assertEqual(client.post(base+"/declaration_proposal",json=payload).status_code,409)
            actor.id=2
            self.assertEqual(client.post(base+"/declaration_proposal",json=payload).status_code,403)

    def test_invoice_line_observations_are_read_only_and_tenant_scoped(self):
        import test_preparation_invoice_lines as fixtures
        helper=fixtures.InvoiceLineTests();helper.setUp();self.addCleanup(helper.doCleanups)
        client,actor=client_for(helper.fixture)
        path="/api/admin/order_drafts/1/preparation/invoice_lines"
        with client:
            result=client.get(path)
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(len(result.json()["candidates"]),2)
            self.assertFalse(result.json()["changed"] or result.json()["ready_for_submission"])
            actor.id=2
            self.assertEqual(client.get(path).status_code,403)
    def test_saved_form_links_api_survives_new_request_and_keeps_tenant_scope(self):
        import test_preparation_form_save as fixtures
        helper=fixtures.PreparationFormSaveTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        with helper.fixture.sessions() as db:saved=helper.save(db)
        client,actor=client_for(helper.fixture)
        path="/api/admin/order_drafts/1/preparation/saved_forms"
        with client:
            first=client.get(path)
            self.assertEqual(first.status_code,200,first.text)
            self.assertEqual(first.json()["items"][0]["record_id"],saved["id"])
            self.assertFalse(first.json()["changed"] or first.json()["ready_for_submission"])
            self.assertEqual(first.json(),client.get(path).json())
            opened=client.get(path+f"/{saved['id']}")
            self.assertEqual(opened.status_code,200,opened.text)
            self.assertTrue(opened.json()["can_edit"])
            self.assertEqual(opened.json()["customs_form_id"],"ex-ie515-3.10")
            actor.id=2
            self.assertEqual(client.get(path).status_code,403)
            self.assertEqual(client.get(path+f"/{saved['id']}").status_code,403)

    def test_grouping_proposal_is_read_only_unconfirmed_and_client_scoped(self):
        helper = choice_fixtures.SourceChoiceTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        client, actor = client_for(helper.fixture)
        base = "/api/admin/order_drafts/1/preparation"
        with client:
            before = client.get(base + "/sources").json()
            result = client.get(base + "/grouping_proposal")
            self.assertEqual(result.status_code, 200, result.text)
            body = result.json()
            self.assertEqual(body["state"], "proposal_requires_review")
            self.assertFalse(body["confirmed"])
            self.assertFalse(body["ready_for_submission"])
            self.assertEqual(body["evidence_fingerprint"], before["evidence_fingerprint"])
            self.assertEqual(before, client.get(base + "/sources").json())
            self.assertEqual(body, client.get(base + "/grouping_proposal").json())
            actor.id = 2
            self.assertEqual(client.get(base + "/grouping_proposal").status_code, 403)

    def test_question_answer_review_cycle_requires_exact_reply_source_and_revision(self):
        helper = clarification_fixtures.ClarificationTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        client, actor = client_for(helper.fixture)
        base = "/api/admin/order_drafts/1/preparation"
        with client:
            source = client.get(base + "/sources")
            self.assertEqual(source.status_code, 200, source.text)
            self.assertFalse(source.json()["core_fields_changed"])
            created = client.post(base + "/clarifications", json={"fields": ["temperature"], "question": "Kokia temperatūra?",
                "expected_source_fingerprint": source.json()["clarification_source_fingerprint"]})
            self.assertEqual(created.status_code, 200, created.text)
            ledger = created.json()
            question_id = ledger["items"][0]["id"]
            replies = client.get(base + "/replies")
            self.assertEqual([r["id"] for r in replies.json()], [10])
            self.assertEqual(client.get(base + "/replies/10").json()["body_text"], helper.body)
            answer = client.post(base + f"/clarifications/{question_id}/answer", json={"answer_text": "+4 C",
                "inbound_message_id": 10, "expected_revision": ledger["revision"]})
            self.assertEqual(answer.status_code, 200, answer.text)
            reviewed = client.post(base + f"/clarifications/{question_id}/review", json={
                "expected_revision": answer.json()["revision"], "accept": True})
            self.assertEqual(reviewed.status_code, 200, reviewed.text)
            self.assertFalse(reviewed.json()["sent"])
            self.assertFalse(reviewed.json()["applied_to_declaration"])
            actor.id = 2
            self.assertEqual(client.get(base + "/sources").status_code, 403)
            self.assertEqual(client.get(base + "/replies/10").status_code, 403)

    def test_saved_declaration_search_and_review_artifact_api_do_not_enable_submission(self):
        helper = artifact_fixtures.PreparationReviewArtifactTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        client, actor = client_for(helper.fixture)
        base = "/api/admin/order_drafts/1/preparation"
        with client:
            matches = client.get(base + "/declarations?q=SYN")
            self.assertEqual(matches.status_code, 200, matches.text)
            self.assertEqual(matches.json()[0]["dataset_id"], 12)
            payload = {"record_id": 11, "dataset_id": 12, "sender_role": "declarant",
                       "expected_source_fingerprint": helper.plan_source(), "reviewed_binding": True}
            self.assert_strict_review_flag(client, helper.fixture, base+"/review_artifact", payload, "reviewed_binding")
            made = client.post(base + "/review_artifact", json=payload)
            self.assertEqual(made.status_code, 200, made.text)
            self.assertFalse(made.json()["ready_for_submission"])
            self.assertEqual(made.json()["binding"]["source_evidence_binding_version"], "1")
            self.assertEqual(len(made.json()["binding"]["source_evidence_fingerprint"]), 64)
            self.assertEqual(len(made.json()["binding"]["line_evidence_fingerprint"]), 64)
            self.assertEqual(client.get(base + "/review_artifact").json()["xml_sha256"], made.json()["xml_sha256"])
            payload["submit"] = True
            self.assertEqual(client.post(base + "/review_artifact", json=payload).status_code, 422)
            self.assertFalse(client.get(base).json()["permissions"]["submit"])

    def test_canonical_proposal_api_requires_explicit_source_scope_and_never_creates_record(self):
        helper = choice_fixtures.SourceChoiceTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        client, actor = client_for(helper.fixture)
        base = "/api/admin/order_drafts/1/preparation"
        with client:
            evidence = client.get(base + "/sources").json()
            selected = [c["candidate_id"] for c in evidence["inventory"]["candidates"]
                        if c["field"] in {"currency", "total_amount"}]
            applied = client.post(base + "/source_choices", json={"candidate_ids": selected,
                "expected_evidence_fingerprint": evidence["evidence_fingerprint"], "reason": "Reviewed scope"})
            self.assertEqual(applied.status_code, 200, applied.text)
            current = client.get(base + "/sources").json()
            payload = {"fields": ["currency", "total_amount"], "reviewed_scope": True,
                       "expected_evidence_fingerprint": current["evidence_fingerprint"]}
            self.assert_strict_review_flag(client, helper.fixture, base+"/declaration_proposal", payload, "reviewed_scope")
            result = client.post(base + "/declaration_proposal", json=payload)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertFalse(result.json()["record_created"])
            self.assertFalse(result.json()["ready_for_submission"])
            self.assertEqual(len(result.json()["applied_fields"]), 2)
            payload["reviewed_scope"] = False
            self.assertEqual(client.post(base + "/declaration_proposal", json=payload).status_code, 422)
            payload["reviewed_scope"] = True
            actor.id = 2
            self.assertEqual(client.post(base + "/declaration_proposal", json=payload).status_code, 403)


if __name__ == "__main__":
    unittest.main()
