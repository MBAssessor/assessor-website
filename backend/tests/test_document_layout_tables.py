"""Pure OCR geometry tests. Real source authorization belongs to the caller."""
from copy import deepcopy
import hashlib
import unittest

from app.domain.document_register.layout_tables import extract_layout_observations, validate_layout


SHA = "a" * 64


def word(text, x, y, w=30, h=10, confidence=95):
    return (text, x, y, w, h, confidence)


def headers(units=True):
    values = [word("паллет", 10, 20, 45), word("Партия", 150, 20, 40),
              word("брутто,", 300, 20, 50), word("нетто,", 450, 20, 45)]
    if units:
        values += [word("кг", 320, 40, 15), word("кг", 470, 40, 15)]
    return values


def row(identity="139", y=80, gross="930", net="900", lot="B1"):
    return [word(identity, 10, y), word(lot, 150, y), word(gross, 310, y), word(net, 460, y)]


def context(pages, width=600, height=300):
    texts, locations, words, sizes, offset = [], [], [], [], 0
    for number, specs in enumerate(pages, 1):
        body = " ".join(spec[0] for spec in specs)
        cursor = offset
        for index, (text, x, y, w, h, confidence) in enumerate(specs):
            words.append({"text": text, "left": x, "top": y, "width": w, "height": h,
                          "confidence": confidence, "page": number,
                          "start": cursor, "end": cursor + len(text)})
            cursor += len(text) + 1
        locations.append({"page": number, "start": offset, "end": offset + len(body),
                          "text_available": bool(body.strip()), "uncertain": False, "method": "tesseract_local"})
        texts.append(body)
        sizes.append({"page": number, "width": width, "height": height, "rotation_degrees": 0})
        offset += len(body) + 1
    text = "\n".join(texts)
    review = {"text": text, "pages": locations, "source_sha256": SHA}
    layout = {"version": 1, "source_sha256": SHA,
              "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
              "coordinate_space": "ocr_oriented_pixels", "words": words, "page_sizes": sizes}
    doc = {"logical_document_id": "packing-1", "document_id": 1, "source_sha256": SHA,
           "document_kind": "packing_list", "page_start": 1, "page_end": len(pages)}
    return review, doc, layout


class LayoutTablesTests(unittest.TestCase):
    def test_header_geometry_assigns_cited_values_and_package_lot_refs(self):
        review, doc, layout = context([headers() + row() + row("140", 120)])
        original = deepcopy((review, doc, layout))
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(len(result["lines"]), 2)
        first = result["lines"][0]
        self.assertEqual(first["fields"]["net_weight"]["value"], "900")
        self.assertEqual(first["fields"]["gross_weight"]["value"], "930")
        self.assertEqual(first["fields"]["mass_unit"]["value"], "kg")
        self.assertEqual(first["references"][0]["value"], "139")
        self.assertEqual(first["references"][1]["value"], "B1")
        for obs in [*first["fields"].values(), *first["references"]]:
            source = obs["evidence"]
            self.assertEqual(review["text"][source["start"]:source["end"]], source["raw_value"])
        self.assertEqual((review, doc, layout), original)
        self.assertFalse(result["can_apply"])
        self.assertNotIn("package_count", first["fields"])

    def test_ocr_order_does_not_assign_wrong_columns(self):
        # Gross/net appear in a different text order; their boxes are decisive.
        specs = headers() + [word("139", 10, 80), word("900", 460, 80), word("930", 310, 80)]
        review, doc, layout = context([specs])
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(result["lines"][0]["fields"]["gross_weight"]["value"], "930")
        self.assertEqual(result["lines"][0]["fields"]["net_weight"]["value"], "900")

    def test_english_sku_columns_reversed_net_gross_follow_their_headers(self):
        specs = [word("SKU", 10, 20), word("Lot", 150, 20),
                 word("Net", 300, 20), word("Gross", 450, 20),
                 word("kg", 320, 40, 15), word("kg", 470, 40, 15)]
        specs += [word("SKU-A1", 10, 80, 55), word("B1", 150, 80),
                  word("900", 310, 80), word("930", 460, 80)]
        review, doc, layout = context([specs])
        result = extract_layout_observations(review, doc, layout)
        first = result["lines"][0]
        self.assertEqual(first["references"][0]["kind"], "item")
        self.assertEqual(first["references"][0]["value"], "SKU-A1")
        self.assertEqual(first["fields"]["net_weight"]["value"], "900")
        self.assertEqual(first["fields"]["gross_weight"]["value"], "930")

    def test_duplicate_physical_ids_are_preserved_not_silently_deduplicated(self):
        review, doc, layout = context([headers() + row() + row("139", 120)])
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(len(result["lines"]), 2)
        self.assertNotEqual(result["lines"][0]["line_id"], result["lines"][1]["line_id"])
        self.assertEqual([line["references"][0]["value"] for line in result["lines"]], ["139", "139"])

    def test_vertical_native_coordinates_rotation_is_evidence_only(self):
        original = headers() + row() + row("140", 120)
        rotated = [(text, 300 - y - h, x, h, w, confidence)
                   for text, x, y, w, h, confidence in original]
        review, doc, layout = context([rotated], width=300, height=600)
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(len(result["lines"]), 2)
        self.assertEqual(result["lines"][0]["fields"]["net_weight"]["value"], "900")
        self.assertIn("layout_coordinate_rotation", [warning["code"] for warning in result["warnings"]])

    def test_unknown_ocr_unit_is_not_corrected_to_kg(self):
        specs = headers(False) + [word("KT", 320, 40), word("KT", 470, 40)] + row()
        review, doc, layout = context([specs])
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(result["lines"][0]["fields"]["net_weight"]["value"], "900")
        self.assertNotIn("mass_unit", result["lines"][0]["fields"])
        self.assertIn("layout_mass_unit_unknown", [warning["code"] for warning in result["warnings"]])

    def test_one_known_weight_unit_does_not_authorize_both_weights(self):
        review, doc, layout = context([headers(False) + [word("kg", 320, 40)] + row()])
        result = extract_layout_observations(review, doc, layout)
        self.assertNotIn("mass_unit", result["lines"][0]["fields"])

    def test_cell_continuation_multiple_baselines_not_summed(self):
        specs = headers() + row() + row("140", 120, net="300") + [word("600", 460, 142)]
        review, doc, layout = context([specs])
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(len(result["lines"]), 2)
        self.assertNotIn("net_weight", result["lines"][1]["fields"])
        self.assertIn("layout_cell_multiple_baselines", [warning["code"] for warning in result["warnings"]])

    def test_grouped_number_in_same_cell_and_baseline(self):
        specs = headers() + [word("139", 10, 80), word("1", 310, 80, 8), word("200", 325, 80, 25), word("900", 460, 80)]
        review, doc, layout = context([specs])
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(result["lines"][0]["fields"]["gross_weight"]["value"], "1200")
        self.assertEqual(result["lines"][0]["fields"]["gross_weight"]["evidence"]["raw_value"], "1 200")

    def test_noncontiguous_cell_text_not_fabricated(self):
        specs = headers() + [word("139", 10, 80), word("1", 310, 80, 8),
                             word("LOT-X", 150, 80), word("200", 325, 80, 25), word("900", 460, 80)]
        review, doc, layout = context([specs])
        result = extract_layout_observations(review, doc, layout)
        self.assertNotIn("gross_weight", result["lines"][0]["fields"])
        self.assertIn("layout_cell_span_noncontiguous", [warning["code"] for warning in result["warnings"]])

    def test_consecutive_same_size_document_page_can_carry_explicit_header(self):
        review, doc, layout = context([headers() + row() + row("140", 120), row("141", 30) + row("142", 70)])
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(len(result["lines"]), 4)
        self.assertIn("layout_header_carried_from_previous_page", [warning["code"] for warning in result["warnings"]])
        self.assertEqual(result["lines"][2]["fields"]["mass_unit"]["evidence"]["page"], 1)

    def test_repeated_header_and_resized_page_not_guessed(self):
        review, doc, layout = context([headers() + row(), headers() + row("140")])
        self.assertEqual(len(extract_layout_observations(review, doc, layout)["lines"]), 2)
        review, doc, layout = context([headers() + row(), row("141", 30) + row("142", 70)])
        layout["page_sizes"][1]["width"] = 700
        result = extract_layout_observations(review, doc, layout)
        self.assertEqual(len(result["lines"]), 1)
        self.assertIn("layout_header_unavailable", [warning["code"] for warning in result["warnings"]])

    def test_missing_or_duplicate_header_never_uses_number_order(self):
        for specs in [row(), headers() + [word("нетто", 520, 20)] + row()]:
            review, doc, layout = context([specs])
            self.assertEqual(extract_layout_observations(review, doc, layout)["lines"], [])

    def test_unavailable_layout_page_visible_and_no_cross_segment_header_inheritance(self):
        review, doc, layout = context([headers() + row(), row("141", 30) + row("142", 70)])
        doc["page_start"] = 2
        self.assertEqual(extract_layout_observations(review, doc, layout)["lines"], [])
        layout["words"] = [word for word in layout["words"] if word["page"] != 2]
        layout["page_sizes"] = [size for size in layout["page_sizes"] if size["page"] != 2]
        result = extract_layout_observations(review, doc, layout)
        self.assertIn("layout_page_unavailable", [warning["code"] for warning in result["warnings"]])

    def test_low_confidence_and_ambiguous_comma_remain_proposals(self):
        specs = headers() + row(gross="1,000")
        specs[-1] = word("900", 460, 80, confidence=30)
        review, doc, layout = context([specs])
        result = extract_layout_observations(review, doc, layout)
        self.assertIsNone(result["lines"][0]["fields"]["gross_weight"]["value"])
        codes = [warning["code"] for warning in result["warnings"]]
        self.assertIn("layout_cell_number_uncertain", codes)
        self.assertIn("layout_cell_low_confidence", codes)
        self.assertFalse(result["provenance_verified"])

    def test_rejects_wrong_hash_offsets_coordinates_missing_duplicate_words(self):
        review, doc, good = context([headers() + row()])
        invalid = []
        for key, value in [("source_sha256", "c" * 64), ("text_sha256", "c" * 64),
                           ("coordinate_space", "unknown"), ("version", True)]:
            altered = deepcopy(good)
            altered[key] = value
            invalid.append(altered)
        for key, value in [("start", 1), ("text", "fake"), ("width", 9999), ("confidence", float('nan')),
                           ("page", True), ("height", 0), ("left", -1)]:
            altered = deepcopy(good)
            altered["words"][0][key] = value
            invalid.append(altered)
        altered = deepcopy(good); altered["words"].pop(0); invalid.append(altered)
        altered = deepcopy(good); altered["words"].append(deepcopy(altered["words"][0])); invalid.append(altered)
        for packet in invalid:
            with self.subTest(packet=packet):
                with self.assertRaises(ValueError):
                    validate_layout(review, packet, source_sha256=SHA)

    def test_row_limit_rejects_not_truncates(self):
        specs = headers() + [value for n in range(201) for value in row(str(n + 1), 80 + n * 12)]
        review, doc, layout = context([specs], height=3000)
        with self.assertRaisesRegex(ValueError, "layout_table_row_limit"):
            extract_layout_observations(review, doc, layout)


if __name__ == "__main__":
    unittest.main()
