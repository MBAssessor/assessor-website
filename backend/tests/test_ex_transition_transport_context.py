"""Pending-only R773/R776/R777 IE515 departure transport diagnostics."""

from copy import deepcopy
from hashlib import sha256
import unittest
from unittest.mock import patch

from app.services.customs_forms import blank, profile
from app.services.ex_goods_validation import rows
from app.services import ex_transition_transport_context as transport


SPEC = profile("ex-ie515-3.10")
BASE = "Declaration/GoodsShipment[1]/Consignment[1]/DepartureTransportMeans[1]"


def schema_means(spec=SPEC):
    shipment = rows(spec["tree"], "GoodsShipment")[0]
    consignment = rows(shipment, "Consignment")[0]
    return rows(consignment, "DepartureTransportMeans")[0]


def used_means(tree):
    shipment = rows(tree, "GoodsShipment")[0]
    consignment = rows(shipment, "Consignment")[0]
    return rows(consignment, "DepartureTransportMeans")


def set_field(means, tag, raw):
    found = rows(means, tag)
    if found:
        found[0]["text"] = raw
    else:
        means["children"].append({"tag": tag, "text": raw, "children": []})


def fixture(*, used=True, kind=None, number=None, nationality=None):
    tree = blank(SPEC["tree"])
    if used:
        means = blank(schema_means())
        if kind is not None:
            set_field(means, "typeOfIdentification", kind)
        if number is not None:
            set_field(means, "identificationNumber", number)
        if nationality is not None:
            set_field(means, "nationality", nationality)
        consignment = rows(rows(tree, "GoodsShipment")[0], "Consignment")[0]
        consignment["children"].append(means)
    return tree


class TransitionTransportContextTests(unittest.TestCase):
    def direct(self, tree, spec=SPEC, **kwargs):
        before, spec_before = deepcopy(tree), deepcopy(spec)
        with patch("sqlite3.connect", side_effect=AssertionError("no DB query")):
            issues, conditions, coverage = transport.validate_transition_transport_context(
                spec, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertEqual(spec, spec_before)
        self.assertEqual(issues, [])
        self.assertEqual(coverage["rules"], [transport.R773, transport.R776, transport.R777])
        self.assertFalse(coverage["complete"])
        self.assertEqual(len(coverage["notes"]), 1)
        self.assertTrue(all(c["status"] == "pending" for c in conditions))
        return conditions

    def test_exact_rule_and_schema_bindings(self):
        bound, _ = transport._bindings(SPEC)
        self.assertEqual(bound, {transport.R773: True, transport.R776: True,
                                 transport.R777: True})
        for rule, digest in transport.RULE_SHA256.items():
            self.assertEqual(sha256(SPEC["rules"][rule].encode()).hexdigest(), digest)
        found = self.direct(fixture(kind="", number="ab12", nationality=""))
        self.assertEqual([(c["path"], c["rules"], c["source_pages"])
                          for c in found],
                         [(BASE + "/typeOfIdentification[1]", [transport.R773], [138]),
                          (BASE + "/nationality[1]", [transport.R777], [139]),
                          (BASE + "/identificationNumber[1]", [transport.R776], [])])

    def test_absent_optional_group_never_instantiated_and_used_empty_group_pending(self):
        self.assertEqual(self.direct(fixture(used=False)), [])
        found = self.direct(fixture(used=True))
        self.assertEqual([(c["path"], c["rules"], c["source_pages"])
                          for c in found],
                         [(BASE + "/typeOfIdentification[1]", [transport.R773], [138]),
                          (BASE + "/nationality[1]", [transport.R777], [139])])
        self.assertTrue(all("TPendDate" in c["reason"] for c in found))

    def test_blank_whitespace_and_supplied_fields(self):
        found = self.direct(fixture(kind="  ", number="ABC123", nationality="\t"))
        self.assertEqual([c["rules"] for c in found],
                         [[transport.R773], [transport.R777]])
        self.assertEqual(self.direct(fixture(kind="10", number="ABC123", nationality="LT")), [])

    def test_lowercase_numbers_are_pending_only_for_listed_or_ambiguous_type(self):
        for kind in sorted(transport.CASE_TYPES):
            with self.subTest(kind=kind):
                found = self.direct(fixture(kind=kind, number="ABc123", nationality="LT"))
                self.assertEqual([c["rules"] for c in found], [[transport.R776]])
                self.assertEqual(found[0]["source_pages"], [139])
                self.assertIn("TPendDate", found[0]["reason"])
        for kind in ("99", "00"):
            self.assertEqual(self.direct(fixture(kind=kind, number="ab", nationality="LT")), [])
        for kind in (None, "", "1", "ab", "10 ", "🙂"):
            with self.subTest(unknown=kind):
                found = self.direct(fixture(kind=kind, number="ab", nationality="LT"))
                self.assertEqual(found[-1]["rules"], [transport.R776])
                self.assertEqual(found[-1]["source_pages"], [])

    def test_uppercase_numeric_and_unicode_lowercase_without_normalization(self):
        for number in ("ABC123", "12345", "\u00c4BC", "10"):
            self.assertEqual(self.direct(fixture(kind="10", number=number,
                                                 nationality="LT")), [])
        found = self.direct(fixture(kind="10", number="\u00df", nationality="LT"))
        self.assertEqual([c["rules"] for c in found], [[transport.R776]])
        self.assertEqual(found[0]["source_pages"], [139])

    def test_repeated_means_and_duplicate_sources_keep_occurrence_paths(self):
        tree = fixture(kind="10", number="ab", nationality="LT")
        second = deepcopy(used_means(tree)[0])
        used_means(tree)[0]["children"].append({"tag": "typeOfIdentification",
                                                 "text": "20", "children": []})
        used_means(tree)[0]["children"].append({"tag": "identificationNumber",
                                                 "text": "XY", "children": []})
        consignment = rows(rows(tree, "GoodsShipment")[0], "Consignment")[0]
        consignment["children"].append(second)
        found = self.direct(tree)
        self.assertEqual([(c["path"], c["rules"], c["source_pages"])
                          for c in found],
                         [(BASE + "/typeOfIdentification[1]", [transport.R773], []),
                          (BASE + "/typeOfIdentification[2]", [transport.R773], []),
                          (BASE + "/identificationNumber[1]", [transport.R776], []),
                          (BASE + "/identificationNumber[2]", [transport.R776], []),
                          (BASE.replace("Means[1]", "Means[2]") + "/identificationNumber[1]",
                           [transport.R776], [139])])

    def test_existing_issues_and_invalid_raw_never_become_pass(self):
        tree = fixture(kind="10", number="ab", nationality="LT")
        used_means(tree)[0]["children"].append({"tag": "nationality",
                                                 "text": "\ud800", "children": []})
        prior = [{"path": BASE + "/identificationNumber[1]", "message": "format"}]
        found = self.direct(tree, existing_issues=prior, unavailable_lists=["467COM"])
        self.assertEqual(prior[0]["message"], "format")
        self.assertEqual([c["rules"] for c in found],
                         [[transport.R777], [transport.R777], [transport.R776]])
        self.assertTrue(all(c["source_pages"] == [] for c in found[:2]))

    def test_rule_field_ancestor_and_record_type_drift_fail_closed(self):
        base = fixture(kind="10", number="ab", nationality="")
        for change, expected in (
            ("r773", {transport.R773, transport.R776}),
            ("r776", {transport.R776}),
            ("r777", {transport.R777}),
            ("type_codelist", {transport.R773, transport.R776}),
            ("number_facet", {transport.R776}),
            ("nationality_page", {transport.R777}),
            ("means_group", {transport.R773, transport.R776, transport.R777}),
            ("duplicate_schema_type", {transport.R773, transport.R776}),
            ("root_page_bool", {transport.R773, transport.R776, transport.R777}),
            ("record_type", {transport.R773, transport.R776, transport.R777}),
        ):
            with self.subTest(change=change):
                spec = deepcopy(SPEC)
                means = schema_means(spec)
                if change.startswith("r") and change[1:].isdigit():
                    spec["rules"][change.upper() + "LT"] += " changed"
                elif change == "type_codelist": rows(means, "typeOfIdentification")[0]["codelist"] = "other"
                elif change == "number_facet": rows(means, "identificationNumber")[0]["facets"]["maxLength"] = "36"
                elif change == "nationality_page": rows(means, "nationality")[0]["source_page"] = 999
                elif change == "means_group": means["max"] = 1000
                elif change == "duplicate_schema_type": means["children"].append(
                    deepcopy(rows(means, "typeOfIdentification")[0]))
                elif change == "root_page_bool": spec["tree"]["source_page"] = True
                else: spec["record_type"] = "IM"
                found = self.direct(base, spec)
                affected = [c for c in found if c["rules"][0] in expected]
                self.assertEqual({c["rules"][0] for c in affected}, expected)
                self.assertTrue(all(c["source_pages"] == [] for c in affected))

    def test_no_local_clock_or_transition_activation(self):
        class PoisonClock:
            @staticmethod
            def today(): raise AssertionError("not customs validationDate")

            @staticmethod
            def now(): raise AssertionError("not customs validationDate")

        with patch.dict(vars(transport), {"date": PoisonClock, "datetime": PoisonClock}):
            found = self.direct(fixture(kind="10", number="ab", nationality=""))
        self.assertEqual({c["rules"][0] for c in found},
                         {transport.R776, transport.R777})

    def test_foreign_profile_no_ie515_obligation(self):
        self.assertEqual(transport.validate_transition_transport_context(
            {"id": "other"}, {}),
            ([], [], {"rules": [], "complete": False, "notes": []}))


if __name__ == "__main__":
    unittest.main()
