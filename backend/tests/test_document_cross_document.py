"""Cross-document proposal invariants; synthetic inputs, no DB/source auth claim."""
from copy import deepcopy
import unittest

from app.domain.document_register.cross_document import reconcile_documents


SHA = "a" * 64
FINGERPRINT = "b" * 64


def document(identity="inv1", kind="invoice", physical=1, **changes):
    return {"logical_document_id": identity, "document_kind": kind, "document_id": physical,
            "source_sha256": SHA, "page_start": 1, "page_end": 2,
            "references": [], "fields": {}, **changes}


def evidence(doc, raw="source"):
    return {"document_id": doc["document_id"], "source_sha256": doc["source_sha256"],
            "page": 1, "start": 0, "end": len(raw), "raw_value": raw}


def reference(doc, kind="invoice", value=None):
    return {"kind": kind,
            "value": {"number": "INV-1", "date": "2026-08-13", "issuer": "SELLER-1"} if value is None else value,
            "evidence": evidence(doc)}


def observation(doc, value):
    return {"value": value, "evidence": evidence(doc, "unreadable" if value is None else value)}


def line(doc, identity="line1", item="SKU-1", fields=None, **changes):
    return {"line_id": identity, "logical_document_id": doc["logical_document_id"],
            "references": [] if item is None else [reference(doc, "item", item)],
            "fields": {name: observation(doc, value) for name, value in (fields or {}).items()}, **changes}


def run(documents, lines, required=None):
    return reconcile_documents(scope_id="draft19", source_fingerprint=FINGERPRINT,
                               documents=documents, lines=lines,
                               required_fields=[] if required is None else required)


class CrossDocumentTests(unittest.TestCase):
    def test_legacy_prices_neither_conflict_nor_create_required_tasks(self):
        invoice,packing=document(),document('pack1','packing_list',2)
        invoice['references']=[reference(invoice)];packing['references']=[reference(packing)]
        rows=[line(invoice,fields={'description':'Goods','unit_price':'1'}),
              line(packing,'other',fields={'unit_price':'999'})]
        before=deepcopy(rows)
        result=run([invoice,packing],rows,['unit_price'])
        self.assertNotIn('unit_price',result['goods'][0]['fields'])
        self.assertEqual(result['conflicts'],[])
        self.assertEqual(result['tasks'],[])
        self.assertEqual(rows,before)

    def test_invoice_and_packing_exact_relationship_and_cited_fields(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        invoice["references"] = [reference(invoice)]
        packing["references"] = [reference(packing)]
        rows = [line(invoice, fields={"description": "Goods", "line_amount": "10", "currency": "EUR"}),
                line(packing, "packing-line", fields={"net_weight": "2", "gross_weight": "3"})]
        original = deepcopy((invoice, packing, rows))
        result = run([invoice, packing], rows, ["net_weight", "gross_weight", "line_amount"])
        self.assertEqual(result["line_links"][0]["state"], "proposed")
        goods = result["goods"][0]
        self.assertEqual(goods["source_line_ids"], ["line1", "packing-line"])
        self.assertEqual(goods["fields"]["gross_weight"]["value"], "3")
        self.assertEqual(goods["fields"]["gross_weight"]["observations"][0]["evidence"]["document_id"], 2)
        self.assertEqual(result["tasks"], [])
        self.assertEqual((invoice, packing, rows), original)
        self.assertFalse(result["can_apply"])
        self.assertFalse(result["provenance_verified"])
        self.assertFalse(result["can_send"])

    def test_description_or_unique_remaining_row_never_links(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        packing["references"], invoice["references"] = [reference(packing)], [reference(invoice)]
        result = run([invoice, packing], [line(invoice, item=None, fields={"description": "Same"}),
                                        line(packing, "p1", item=None, fields={"description": "Same", "net_weight": "4"})], ["net_weight"])
        self.assertEqual(result["line_links"][0]["state"], "unassigned")
        self.assertIsNone(result["goods"][0]["fields"]["net_weight"]["value"])
        self.assertEqual(result["goods"][0]["missing_fields"], ["net_weight"])

    def test_no_document_reference_no_global_sku_match(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        result = run([invoice, packing], [line(invoice), line(packing, "p1")])
        self.assertEqual(result["document_links"][1]["state"], "unassigned")
        self.assertEqual(result["line_links"][0]["state"], "unassigned")

    def test_duplicate_invoice_identity_is_conflict_not_arbitrary_winner(self):
        docs = [document(), document("inv2", "invoice", 2), document("pack1", "packing_list", 3)]
        for doc in docs:
            doc["references"] = [reference(doc)]
        result = run(docs, [line(docs[0]), line(docs[1], "line2"), line(docs[2], "p1")])
        link = next(item for item in result["document_links"] if item["logical_document_id"] == "pack1")
        self.assertEqual(link["state"], "conflict")
        self.assertEqual(link["invoice_document_ids"], ["inv1", "inv2"])
        self.assertEqual(result["line_links"][0]["state"], "unassigned")

    def test_invoice_identity_issuer_and_date_matter(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        invoice["references"] = [reference(invoice)]
        packing["references"] = [reference(packing, value={"number": "INV-1", "date": "2026-08-14", "issuer": "SELLER-2"})]
        result = run([invoice, packing], [line(invoice), line(packing, "p1")])
        self.assertEqual(result["document_links"][1]["state"], "conflict")

    def test_explicit_unresolved_invoice_never_falls_back_to_transport(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        invoice["references"] = [reference(invoice), reference(invoice, "transport", "CMR-1")]
        packing["references"] = [reference(packing, value={"number": "OTHER", "date": "2026-08-13", "issuer": "SELLER-1"}),
                                 reference(packing, "transport", "CMR-1")]
        result = run([invoice, packing], [line(invoice), line(packing, "p1")])
        self.assertEqual(result["document_links"][1]["state"], "conflict")
        self.assertEqual(result["line_links"][0]["state"], "unassigned")

    def test_shared_transport_can_cover_two_invoices_but_currency_is_separate(self):
        docs = [document(), document("inv2", "invoice", 2), document("awb1", "awb", 3)]
        for doc in docs:
            doc["references"] = [reference(doc, "transport", "MAWB-1")]
        rows = [line(docs[0], fields={"currency": "EUR", "line_amount": "10"}),
                line(docs[1], "line2", item="SKU-2", fields={"currency": "USD", "line_amount": "20"}),
                line(docs[2], "awb-line", item="SKU-2", fields={"gross_weight": "3"})]
        result = run(docs, rows)
        link = next(item for item in result["document_links"] if item["logical_document_id"] == "awb1")
        self.assertEqual(link["invoice_document_ids"], ["inv1", "inv2"])
        self.assertEqual(result["line_links"][0]["invoice_line_ids"], ["line2"])
        self.assertEqual([item["fields"]["currency"]["value"] for item in result["goods"]], ["EUR", "USD"])
        self.assertNotIn("total_amount", result)

    def test_shared_package_is_ambiguous_does_not_copy_weight_to_each_item(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        for doc in [invoice, packing]:
            doc["references"] = [reference(doc)]
        rows = [line(invoice), line(invoice, "line2", item="SKU-2"),
                line(packing, "p1", item=None, fields={"gross_weight": "100"})]
        for row, doc in zip(rows, [invoice, invoice, packing]):
            row["references"].append(reference(doc, "package", "PALLET-1"))
        result = run([invoice, packing], rows, ["gross_weight"])
        self.assertEqual(result["line_links"][0]["state"], "ambiguous")
        self.assertEqual(result["line_links"][0]["invoice_line_ids"], ["line1", "line2"])
        self.assertTrue(all(item["fields"]["gross_weight"]["value"] is None for item in result["goods"]))

    def test_same_item_different_lot_is_conflict(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        for doc in [invoice, packing]:
            doc["references"] = [reference(doc)]
        rows = [line(invoice), line(packing, "p1")]
        rows[0]["references"].append(reference(invoice, "lot", "L1"))
        rows[1]["references"].append(reference(packing, "lot", "L2"))
        result = run([invoice, packing], rows)
        self.assertEqual(result["line_links"][0]["state"], "conflict")
        self.assertEqual(result["goods"][0]["source_line_ids"], ["line1"])

    def test_conflicting_fields_preserve_both_citations_and_no_winner(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        for doc in [invoice, packing]:
            doc["references"] = [reference(doc)]
        result = run([invoice, packing], [line(invoice, fields={"net_weight": "2"}),
                                        line(packing, "p1", fields={"net_weight": "3"})], ["net_weight", "origin"])
        field = result["goods"][0]["fields"]["net_weight"]
        self.assertIsNone(field["value"])
        self.assertEqual(field["state"], "conflict")
        self.assertEqual([item["value"] for item in field["observations"]], ["2", "3"])
        self.assertEqual(len(result["tasks"]), 1)
        self.assertEqual(result["tasks"][0]["fields"], ["net_weight", "origin"])

    def test_decimal_equivalence_not_false_conflict_and_zero_not_missing(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        for doc in [invoice, packing]:
            doc["references"] = [reference(doc)]
        result = run([invoice, packing], [line(invoice, fields={"net_weight": "0.000000"}),
                                        line(packing, "p1", fields={"net_weight": "0"})], ["net_weight"])
        self.assertEqual(result["goods"][0]["fields"]["net_weight"]["value"], "0")
        self.assertEqual(result["tasks"], [])

    def test_awb_chargeable_weight_is_not_gross_and_document_total_not_inherited(self):
        invoice, awb = document(), document("awb1", "awb", 2)
        for doc in [invoice, awb]:
            doc["references"] = [reference(doc)]
        awb["fields"] = {"gross_weight": observation(awb, "30"), "shipper": observation(awb, "Transport party")}
        result = run([invoice, awb], [line(invoice), line(awb, "a1", fields={"chargeable_weight": "40"})],
                     ["gross_weight", "exporter"])
        goods = result["goods"][0]
        self.assertEqual(goods["fields"]["chargeable_weight"]["value"], "40")
        self.assertIsNone(goods["fields"]["gross_weight"]["value"])
        self.assertIsNone(goods["fields"]["exporter"]["value"])
        self.assertEqual(result["document_fields"][0]["fields"]["gross_weight"]["value"], "30")

    def test_no_role_inference_and_unknown_is_not_zero(self):
        invoice = document(fields={})
        invoice["fields"] = {"seller": observation(invoice, "Seller")}
        result = run([invoice], [line(invoice, fields={"net_weight": None})], ["net_weight", "exporter"])
        self.assertEqual(result["goods"][0]["missing_fields"], ["exporter", "net_weight"])
        self.assertIsNone(result["goods"][0]["fields"]["net_weight"]["value"])

    def test_deterministic_tasks_fingerprint_and_source_change(self):
        invoice, packing = document(), document("pack1", "packing_list", 2)
        rows = [line(invoice), line(packing, "p1")]
        first = run([invoice, packing], rows, ["origin", "hs_code"])
        second = run([packing, invoice], list(reversed(rows)), ["hs_code", "origin"])
        self.assertEqual(first["proposal_fingerprint"], second["proposal_fingerprint"])
        self.assertEqual(first["tasks"], second["tasks"])
        third = reconcile_documents(scope_id="draft19", source_fingerprint="c" * 64,
                                    documents=[invoice, packing], lines=rows,
                                    required_fields=["origin", "hs_code"])
        self.assertNotEqual(first["tasks"][0]["task_id"], third["tasks"][0]["task_id"])

    def test_rejects_spoofed_and_out_of_segment_evidence(self):
        invoice = document()
        good = line(invoice, fields={"quantity": "1"})
        for field, value in [("document_id", 2), ("source_sha256", "c" * 64), ("page", 3),
                             ("page", True), ("start", -1), ("end", 20), ("raw_value", "\u202esecret")]:
            with self.subTest(field=field):
                row = deepcopy(good)
                row["fields"]["quantity"]["evidence"][field] = value
                with self.assertRaises(ValueError):
                    run([invoice], [row])

    def test_rejects_extra_keys_duplicate_ids_refs_invalid_values(self):
        invoice = document()
        cases = [([dict(invoice, filename="INV-1.pdf")], []),
                 ([invoice, deepcopy(invoice)], []),
                 ([invoice], [line(invoice), line(invoice)]),
                 ([invoice], [line(invoice, fields={"quantity": "1,00"})]),
                 ([invoice], [line(invoice, fields={"origin": "Lithuania"})]),
                 ([invoice], [line(invoice, fields={"hs_code": "12345"})])]
        duplicate_refs = deepcopy(invoice)
        duplicate_refs["references"] = [reference(invoice), reference(invoice)]
        cases.append(([duplicate_refs], []))
        for documents, lines in cases:
            with self.subTest(documents=documents, lines=lines):
                with self.assertRaises(ValueError):
                    run(documents, lines)

    def test_bounds_and_strict_json(self):
        invoice = document()
        with self.assertRaises(ValueError):
            run([invoice] * 201, [])
        with self.assertRaises(ValueError):
            run([invoice], [line(invoice)] * 601)
        with self.assertRaises(ValueError):
            run([dict(invoice, fields={"quantity": {"value": 1.2, "evidence": evidence(invoice)}})], [])
        with self.assertRaises(ValueError):
            run([invoice], [], ["not_a_field"])
        self.assertEqual(run([], [])["goods"], [])


if __name__ == "__main__":
    unittest.main()
