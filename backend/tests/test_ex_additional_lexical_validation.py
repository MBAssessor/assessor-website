"""Source-pinned local lexical checks and real retained XSD witnesses."""

from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from lxml import etree

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_additional_lexical_validation as lexical


SPEC = profile("ex-ie515-3.10")
XSD = Path(__file__).resolve().parents[1] / "app/customs/xsd/ex-ie515-3.10"
HEADER = "Declaration/Authorisation[1]/referenceNumber[1]"
ITEM = "Declaration/GoodsShipment[1]/GoodsItem[1]/Authorisation[1]/referenceNumber[1]"
CONTAINER = ("Declaration/GoodsShipment[1]/Consignment[1]/"
             "TransportEquipment[1]/containerIdentificationNumber[1]")


def _schema_group(path):
    root = SPEC["tree"]
    shipment = rows(root, "GoodsShipment")[0]
    if path == lexical.AUTH:
        return rows(root, "Authorisation")[0]
    if path == lexical.ITEM_AUTH:
        return rows(rows(shipment, "GoodsItem")[0], "Authorisation")[0]
    return rows(rows(shipment, "Consignment")[0], "TransportEquipment")[0]


def _add_group(parent, schema, tag, raw):
    group = blank(schema)
    field = rows(group, tag)[0]
    field["text"] = raw
    parent["children"].append(group)
    return group


def fixture(*, header=None, item=None, container=None):
    root = blank(SPEC["tree"])
    shipment = rows(root, "GoodsShipment")[0]
    if header is not None:
        _add_group(root, _schema_group(lexical.AUTH), "referenceNumber", header)
    if item is not None:
        _add_group(rows(shipment, "GoodsItem")[0],
                   _schema_group(lexical.ITEM_AUTH), "referenceNumber", item)
    if container is not None:
        consignment = rows(shipment, "Consignment")[0]
        _add_group(consignment, _schema_group(lexical.EQUIPMENT),
                   "containerIdentificationNumber", container)
    return root


def xsd_validator(type_name, file_name):
    """Build an isolated XMLSchema from the actual retained simpleType."""
    ns = {"xs": "http://www.w3.org/2001/XMLSchema"}
    source = etree.parse(str(XSD / file_name))
    found = source.xpath(f'//xs:simpleType[@name="{type_name}"]', namespaces=ns)
    assert len(found) == 1
    schema_root = etree.Element("{%s}schema" % ns["xs"], nsmap=ns)
    element = etree.SubElement(schema_root, "{%s}element" % ns["xs"], name="value")
    simple = deepcopy(found[0])
    simple.attrib.pop("name")
    element.append(simple)
    return etree.XMLSchema(schema_root)


def xsd_accepts(validator, value):
    node = etree.Element("value")
    node.text = value
    return validator.validate(node)


class AdditionalLexicalTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC):
        saved_tree, saved_spec = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("no DB")):
            issues, conditions, coverage = lexical.validate_additional_lexical(spec, tree)
        self.assertEqual(tree, saved_tree)
        self.assertEqual(spec, saved_spec)
        self.assertEqual(coverage["rules"], [lexical.R1143, lexical.R940])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        return issues, conditions

    def test_exact_bindings_and_indexed_field_pages(self):
        bound, _ = lexical._bindings(SPEC)
        self.assertEqual(bound, {lexical.AUTH: True, lexical.ITEM_AUTH: True,
                                 lexical.EQUIPMENT: True})
        issues, conditions = self.direct(fixture(header="A", item="B", container="C"))
        self.assertEqual(issues, [])
        self.assertEqual([(c["path"], c["rules"], c["source_pages"])
                          for c in conditions],
                         [(HEADER, [lexical.R1143], [125, 505]),
                          (ITEM, [lexical.R1143], [146, 505]),
                          (CONTAINER, [lexical.R940], [139, 477])])
        self.assertTrue(all(c["status"] == "constraint" for c in conditions))

    def test_authorisation_raw_ascii_space_unicode_and_boundaries(self):
        for raw in (" ", " " * 35, " A ", "!~", "A" * 35):
            with self.subTest(valid=repr(raw)):
                issues, conditions = self.direct(fixture(header=raw, item=raw))
                self.assertEqual(issues, [])
                self.assertEqual(len(conditions), 2)
        for raw in ("Ž", "🙂", "A\u00a0B", "A\tB", "A\nB", "A\x7fB", "A" * 36):
            with self.subTest(invalid=repr(raw)):
                issues, conditions = self.direct(fixture(header=raw, item=raw))
                self.assertEqual([i["path"] for i in issues], [HEADER, ITEM])
                self.assertTrue(all(c["status"] == "constraint" for c in conditions))

    def test_container_exact_pattern_ascii_and_boundaries(self):
        for raw in ("A", "AB", "A B", "A  B", "!~", "A" * 17):
            with self.subTest(valid=repr(raw)):
                issues, conditions = self.direct(fixture(container=raw))
                self.assertEqual(issues, [])
                self.assertEqual(conditions[0]["source_pages"], [139, 477])
        for raw in (" ", "  ", " A", "A ", " A ", "A" * 18,
                    "A\tB", "A\x7fB", "AŽ", "🙂"):
            with self.subTest(invalid=repr(raw)):
                issues, conditions = self.direct(fixture(container=raw))
                self.assertEqual([i["path"] for i in issues], [CONTAINER])
                self.assertEqual(conditions[0]["status"], "constraint")

    def test_missing_empty_multiitem_and_repeated_equipment(self):
        self.assertEqual(self.direct(fixture()), ([], []))
        self.assertEqual(self.direct(fixture(header="", item="", container="")),
                         ([], []))
        tree = fixture(item="A", container="B")
        shipment = rows(tree, "GoodsShipment")[0]
        shipment["children"].append(deepcopy(rows(shipment, "GoodsItem")[0]))
        consignment = rows(shipment, "Consignment")[0]
        consignment["children"].append(deepcopy(rows(consignment, "TransportEquipment")[0]))
        issues, conditions = self.direct(tree)
        self.assertEqual(issues, [])
        self.assertEqual([c["path"] for c in conditions],
                         [ITEM, ITEM.replace("GoodsItem[1]", "GoodsItem[2]"),
                          CONTAINER, CONTAINER.replace("TransportEquipment[1]",
                                                       "TransportEquipment[2]")])

    def test_schema_drift_and_ambiguous_fields_pending(self):
        for binding, tag in ((lexical.AUTH, "referenceNumber"),
                             (lexical.ITEM_AUTH, "referenceNumber"),
                             (lexical.EQUIPMENT, "containerIdentificationNumber")):
            with self.subTest(binding=binding):
                spec = deepcopy(SPEC)
                root = spec["tree"]
                shipment = rows(root, "GoodsShipment")[0]
                parent = (rows(root, "Authorisation")[0] if binding == lexical.AUTH
                          else rows(rows(shipment, "GoodsItem")[0], "Authorisation")[0]
                          if binding == lexical.ITEM_AUTH else
                          rows(rows(shipment, "Consignment")[0], "TransportEquipment")[0])
                rows(parent, tag)[0]["facets"]["pattern"] = [".*"]
                tree = fixture(header="Ž", item="Ž", container="Ž")
                issues, conditions = self.direct(tree, spec)
                target = [c for c in conditions if c["path"].endswith(
                    ("Authorisation[1]/referenceNumber[1]" if tag == "referenceNumber"
                     else "TransportEquipment[1]/containerIdentificationNumber[1]"))]
                self.assertTrue(any(c["status"] == "pending" for c in target))
                self.assertTrue(all(c["source_pages"] == [] for c in target
                                    if c["status"] == "pending"))
        tree = fixture(header="A", item="B", container="C")
        author = rows(tree, "Authorisation")[0]
        author["children"].append(deepcopy(rows(author, "referenceNumber")[0]))
        first = rows(author, "referenceNumber")[0]
        first["children"] = [{"tag": "rogue", "text": "X", "children": []}]
        issues, conditions = self.direct(tree)
        self.assertEqual(issues, [])
        self.assertEqual([c["status"] for c in conditions[:2]], ["pending", "pending"])
        self.assertEqual([c["path"] for c in conditions[:2]],
                         [HEADER, HEADER.replace("referenceNumber[1]", "referenceNumber[2]")])

    def test_source_and_structural_drift_fail_closed(self):
        for mutation in ("source_sha", "root_page", "item_group", "container_page"):
            with self.subTest(mutation=mutation):
                spec = deepcopy(SPEC)
                shipment = rows(spec["tree"], "GoodsShipment")[0]
                if mutation == "source_sha":
                    spec["source_files"] = None
                elif mutation == "root_page":
                    spec["tree"]["source_page"] = 999
                elif mutation == "item_group":
                    rows(shipment, "GoodsItem")[0]["max"] = 1
                else:
                    equipment = rows(rows(shipment, "Consignment")[0],
                                     "TransportEquipment")[0]
                    rows(equipment, "containerIdentificationNumber")[0]["source_page"] = 999
                issues, conditions = self.direct(
                    fixture(header="Ž", item="Ž", container="Ž"), spec)
                pending = {c["path"] for c in conditions if c["status"] == "pending"}
                expected = ({HEADER, ITEM, CONTAINER} if mutation in
                            ("source_sha", "root_page") else
                            {ITEM} if mutation == "item_group" else {CONTAINER})
                self.assertEqual(pending, expected)
                self.assertEqual({i["path"] for i in issues},
                                 {HEADER, ITEM, CONTAINER} - expected)
        tree = fixture(container="A")
        shipment = rows(tree, "GoodsShipment")[0]
        equipment = rows(rows(shipment, "Consignment")[0], "TransportEquipment")[0]
        rows(equipment, "containerIdentificationNumber")[0]["text"] = 123
        issues, conditions = self.direct(tree)
        self.assertEqual(issues, [])
        self.assertEqual(conditions[0]["status"], "pending")
        self.assertEqual(conditions[0]["source_pages"], [])

    def test_real_xsd_witnesses_four_rules(self):
        auth = xsd_validator("AuthorisationReferenceNumberST", "cdmSTypes.xsd")
        container = xsd_validator("TransportEquipmentContainerIdentificationNumberST",
                                  "cdmSTypes.xsd")
        message = xsd_validator("MessageMessageIdentificationST",
                                "cdmSupplementarySTypes.xsd")
        lrn = xsd_validator("LRNST", "cdmSTypes.xsd")
        for validator, accepted, rejected in (
            (auth, [" ", "A" * 35], ["", "Ž", "A" * 36]),
            (container, ["A", "A A", "A" * 17], [" A", "A ", " ", "A" * 18]),
            (message, ["A", "A-1", "A" * 40], ["", "A_B", "A" * 41]),
            (lrn, ["A", r"A_:/-.\\B", "A" * 22], ["", "A B", "A" * 23]),
        ):
            for raw in accepted:
                with self.subTest(type=str(validator), accepted=repr(raw)):
                    self.assertTrue(xsd_accepts(validator, raw))
            for raw in rejected:
                with self.subTest(type=str(validator), rejected=repr(raw)):
                    self.assertFalse(xsd_accepts(validator, raw))


if __name__ == "__main__":
    unittest.main()
