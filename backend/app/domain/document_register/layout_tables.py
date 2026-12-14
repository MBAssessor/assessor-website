"""Pure, source-bound OCR geometry proposals; never re-OCR or persist anything.

Coordinates remain evidence from the same OCR receipt. Header boxes, rather
than the order of numbers in flattened text, determine the selected columns.
All output is a review proposal; unknown units and ambiguous cells stay visible.
"""
from copy import deepcopy
import hashlib
import json
import math
import re
from statistics import median
from uuid import NAMESPACE_URL, uuid5

from app.domain.document_register.candidates import _validate
from app.domain.document_register.cross_document import reconcile_documents


VERSION = "layout_tables_v1"
_SHA = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_DECIMAL = re.compile(r"[0-9]{1,16}(?:\.[0-9]{1,6})?\Z", re.ASCII)
_ALIASES = {
    "net": "net_weight", "netto": "net_weight", "neto": "net_weight", "нетто": "net_weight",
    "gross": "gross_weight", "brutto": "gross_weight", "bruto": "gross_weight", "брутто": "gross_weight",
    "sku": "ref_item", "article": "ref_item", "артикул": "ref_item", "artikulas": "ref_item",
    "pallet": "ref_package", "pallets": "ref_package", "паллет": "ref_package", "паллеты": "ref_package",
    "lot": "ref_lot", "batch": "ref_lot", "партия": "ref_lot", "partija": "ref_lot",
    "date": "other_date", "дата": "other_date", "tare": "other_tare", "тара": "other_tare",
    "wood": "other_wood", "дерева": "other_wood", "foil": "other_foil", "фольги": "other_foil",
    "carton": "other_carton", "картона": "other_carton", "expiry": "other_expiry", "срок": "other_expiry",
    "description": "other_description", "наименование": "other_description",
    "упаковка": "other_packaging", "quantity": "quantity", "qty": "quantity",
}


def _bad(code):
    raise ValueError(code)


def validate_layout(review, layout, *, source_sha256):
    """Validate the complete optional layout receipt, returning a page index.

    Missing OCR pages are allowed, but every included page must cover all of
    its non-whitespace review text exactly once. A sidecar with different text,
    source bytes, out-of-page coordinates or fabricated offsets is rejected.
    This does not authenticate ownership/CLEAN; the caller does that each time.
    """
    if type(review) is not dict or not {"text", "pages"} <= review.keys():
        _bad("layout_review_invalid")
    _validate(review["text"], review["pages"])
    if (type(source_sha256) is not str or not _SHA.fullmatch(source_sha256)
            or review.get("source_sha256", source_sha256) != source_sha256):
        _bad("layout_source_invalid")
    expected = {"version", "source_sha256", "text_sha256", "coordinate_space", "words", "page_sizes"}
    if (type(layout) is not dict or set(layout) not in (expected, expected | {'crop_checks'})
            or type(layout["version"]) is not int or layout["version"] != 1
            or layout["source_sha256"] != source_sha256
            or layout["text_sha256"] != hashlib.sha256(review["text"].encode("utf-8")).hexdigest()
            or layout["coordinate_space"] != "ocr_oriented_pixels"
            or type(layout["words"]) is not list or len(layout["words"]) > 20000
            or type(layout["page_sizes"]) is not list or len(layout["page_sizes"]) > 20):
        _bad("layout_receipt_invalid")
    try:
        if len(json.dumps(layout, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 4 * 1024 * 1024:
            _bad("layout_size_limit")
    except (TypeError, OverflowError, RecursionError, UnicodeError):
        _bad("layout_json_invalid")
    sizes = {}
    pages = {page["page"]: page for page in review["pages"]}
    for size in layout["page_sizes"]:
        if (type(size) is not dict or set(size) != {"page", "width", "height", "rotation_degrees"}
                or any(type(size[k]) is not int for k in size)
                or size["page"] not in pages or size["page"] in sizes
                or not 1 <= size["width"] <= 10000 or not 1 <= size["height"] <= 10000
                or size["width"] * size["height"] > 16_000_000
                or size["rotation_degrees"] not in {0, 90, 180, 270}):
            _bad("layout_page_size_invalid")
        sizes[size["page"]] = deepcopy(size)
    indexed = {number: [] for number in sizes}
    word_keys = {"text", "left", "top", "width", "height", "confidence", "page", "start", "end"}
    for word in layout["words"]:
        if type(word) is not dict or set(word) != word_keys:
            _bad("layout_word_shape")
        if (any(type(word[key]) is not int for key in word_keys - {"text", "confidence"})
                or type(word["text"]) is not str or not 1 <= len(word["text"]) <= 300
                or word["text"] != word["text"].strip()
                or type(word["confidence"]) not in (int, float)
                or not math.isfinite(word["confidence"]) or not 0 <= word["confidence"] <= 100
                or word["page"] not in sizes):
            _bad("layout_word_invalid")
        page, size = pages[word["page"]], sizes[word["page"]]
        if (not 0 <= word["left"] < word["left"] + word["width"] <= size["width"]
                or not 0 <= word["top"] < word["top"] + word["height"] <= size["height"]
                or not page["start"] <= word["start"] < word["end"] <= page["end"]
                or review["text"][word["start"]:word["end"]] != word["text"]):
            _bad("layout_word_source_mismatch")
        indexed[word["page"]].append(deepcopy(word))
    for number, words in indexed.items():
        if len(words) > 10000:
            _bad("layout_page_word_limit")
        cursor = pages[number]["start"]
        words.sort(key=lambda word: word["start"])
        for word in words:
            if word["start"] < cursor or review["text"][cursor:word["start"]].strip():
                _bad("layout_word_coverage_incomplete")
            cursor = word["end"]
        if review["text"][cursor:pages[number]["end"]].strip():
            _bad("layout_word_coverage_incomplete")
    if 'crop_checks' in layout:
        _validate_crop_checks(layout['crop_checks'], indexed, sizes)
    return {"words_by_page": indexed, "page_sizes": sizes}


def _validate_crop_checks(checks, indexed, sizes):
    """Validate independent reads without upgrading any original confidence."""
    if type(checks) is not list or len(checks) > len(sizes) * 8:
        _bad('layout_crop_checks_invalid')
    seen, counts = set(), {}
    keys = {'page', 'start', 'end', 'rect', 'rotation', 'scale', 'border', 'language', 'kind', 'reads', 'crop_sha256'}
    for check in checks:
        if type(check) is not dict or set(check) != keys:
            _bad('layout_crop_check_invalid')
        if (any(type(check[k]) is not int for k in ('page', 'start', 'end', 'rotation', 'scale', 'border'))
                or check['page'] not in sizes or check['scale'] != 3 or check['border'] != 15
                or type(check['kind']) is not str or check['kind'] not in {'number', 'unit', 'cmr_header'}
                or type(check['language']) is not str
                or re.fullmatch(r'[a-z][a-z0-9_]{0,31}(?:\+[a-z][a-z0-9_]{0,31}){0,7}', check['language'], re.ASCII) is None
                or len(check['language']) > 128
                or len(set(check['language'].split('+'))) != len(check['language'].split('+'))
                or type(check['crop_sha256']) is not str or not _SHA.fullmatch(check['crop_sha256'])):
            _bad('layout_crop_check_invalid')
        identity = check['page'], check['start'], check['end']
        matches = [w for w in indexed[check['page']] if (w['start'], w['end']) == identity[1:]]
        counts[check['page']] = counts.get(check['page'], 0) + 1
        if len(matches) != 1 or identity in seen or counts[check['page']] > 8:
            _bad('layout_crop_check_span_invalid')
        seen.add(identity)
        word, size = matches[0], sizes[check['page']]
        if check['kind'] == 'cmr_header':
            h = word['height']
            rect = [max(0, word['left']-2*h), max(0, word['top']-3*h),
                    min(size['width'], word['left']+word['width']+2*h), word['top']-3]
            if (size['rotation_degrees'] != 0 or not .65 <= size['width']/size['height'] <= .78
                    or not any(w['text'] == 'CMR' and w['confidence'] >= 85 for w in indexed[check['page']])
                    or re.fullmatch(r'(?:[0-9]{6}|[0-9]{8}|[0-9]{10})', word['text']) is None
                    or word['confidence'] < 85 or word['width'] <= h
                    or not .5*size['width'] <= word['left'] <= .8*size['width']
                    or not .35*size['height'] <= word['top'] <= .65*size['height']
                    or type(check['rect']) is not list or len(check['rect']) != 4
                    or any(type(v) is not int for v in check['rect']) or check['rect'] != rect or rect[3] <= rect[1]
                    or (rect[2]-rect[0])*(rect[3]-rect[1]) > 250_000
                    or check['rotation'] != 0 or check['language'] != 'eng'
                    or type(check['reads']) is not list or len(check['reads']) != 2):
                _bad('layout_cmr_header_invalid')
            for psm, read in zip((6, 11), check['reads']):
                if (type(read) is not dict or set(read) != {'psm', 'text', 'minimum_confidence', 'mean_confidence'}
                        or type(read['psm']) is not int or read['psm'] != psm or read['text'] != '10 Statistical No'
                        or any(type(read[k]) not in (int, float) or not math.isfinite(read[k])
                            or not 85 <= read[k] <= 100 for k in ('minimum_confidence', 'mean_confidence'))):
                    _bad('layout_cmr_header_reads_invalid')
            word['crop_check'] = deepcopy(check)
            continue
        expected_rect = [max(0, word['left'] - 3), max(0, word['top'] - 3),
                         min(size['width'], word['left'] + word['width'] + 3),
                         min(size['height'], word['top'] + word['height'] + 3)]
        if (type(check['rect']) is not list or len(check['rect']) != 4
                or any(type(v) is not int for v in check['rect']) or check['rect'] != expected_rect
                or check['rotation'] not in ((90, 270) if word['height'] > word['width'] else (0, 180))):
            _bad('layout_crop_check_geometry_invalid')
        token = word['text'].casefold()
        if (check['kind'] == 'number' and (word['confidence'] >= 70 or re.fullmatch(r'[0-9][0-9.,]*', token, re.ASCII) is None)
                or check['kind'] == 'unit' and not (token in {'kr', 'kt', 'кт'} or token in {'kg', 'кг'} and word['confidence'] < 70)):
            _bad('layout_crop_check_kind_invalid')
        reads = check['reads']
        if type(reads) is not list or len(reads) != 2:
            _bad('layout_crop_check_reads_invalid')
        for psm, read in zip((7, 8), reads):
            if (type(read) is not dict or set(read) != {'psm', 'text', 'minimum_confidence', 'mean_confidence'}
                    or type(read['psm']) is not int or read['psm'] != psm
                    or type(read['text']) is not str or not 0 < len(read['text']) <= 300
                    or any(type(read[k]) not in (int, float) or not math.isfinite(read[k])
                           or not 70 <= read[k] <= 100 for k in ('minimum_confidence', 'mean_confidence'))
                    or (check['kind'] == 'number' and read['text'] != word['text'])
                    or (check['kind'] == 'unit' and read['text'].casefold() not in {'kg', 'кг'})):
                _bad('layout_crop_check_reads_invalid')
        word['crop_check'] = deepcopy(check)


def _token(text):
    return text.casefold().strip(".,:;()[]|/")


def _rotate(words, size, angle):
    result = []
    for word in words:
        x, y, w, h = (word[k] for k in ("left", "top", "width", "height"))
        if angle == 90:
            x, y, w, h = size["height"] - y - h, x, h, w
        elif angle == 180:
            x, y = size["width"] - x - w, size["height"] - y - h
        elif angle == 270:
            x, y, w, h = y, size["width"] - x - w, h, w
        result.append({**word, "x": x, "y": y, "w": w, "h": h})
    return result


def _centrex(word):
    return word["x"] + word["w"] / 2


def _centrey(word):
    return word["y"] + word["h"] / 2


def _headers(words, page_width):
    anchors = [(word, _ALIASES[_token(word["text"])]) for word in words
               if _token(word["text"]) in _ALIASES and word["confidence"] >= 70]
    result = []
    for net, _ in [item for item in anchors if item[1] == "net_weight"]:
        for gross, _ in [item for item in anchors if item[1] == "gross_weight"]:
            tolerance = max(net["h"], gross["h"]) * 3
            if (abs(_centrey(net) - _centrey(gross)) > tolerance
                    or abs(_centrex(net) - _centrex(gross)) < max(net["w"], gross["w"])):
                continue
            band = [item for item in anchors if abs(_centrey(item[0]) - _centrey(net)) <= tolerance]
            primary = [item for item in band if item[1] in {"ref_item", "ref_package"}]
            if len(primary) != 1:
                continue
            chosen = {}
            duplicate = False
            for word, field in band:
                if field in chosen:
                    duplicate = True
                    break
                chosen[field] = word
            if duplicate or chosen.get("net_weight") != net or chosen.get("gross_weight") != gross:
                continue
            order = sorted(chosen, key=lambda field: _centrex(chosen[field]))
            centres = [_centrex(chosen[field]) for field in order]
            bounds = [0] + [(a + b) / 2 for a, b in zip(centres, centres[1:])] + [page_width]
            columns = {field: {"left": bounds[index], "right": bounds[index + 1],
                               "header": deepcopy(chosen[field])}
                       for index, field in enumerate(order)}
            result.append({"columns": columns, "primary": primary[0][1],
                           "header_bottom": max(word["y"] + word["h"] for word in chosen.values()),
                           "header_top": min(word["y"] for word in chosen.values())})
    return result


def _in_column(word, column):
    intersection = min(word["x"] + word["w"], column["right"]) - max(word["x"], column["left"])
    return intersection > 0 and intersection / word["w"] >= 0.8


def _primary_rows(words, header):
    col = header["columns"][header["primary"]]
    pattern = r"[0-9]{1,16}" if header["primary"] == "ref_package" else r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}"
    anchors = [word for word in words if word["y"] > header["header_bottom"]
               and _in_column(word, col) and re.fullmatch(pattern, word["text"], re.ASCII)]
    # A page footer may share the x position; require at least one mass-column
    # number near the proposed row before considering it a physical table row.
    candidates = []
    for word in sorted(anchors, key=lambda item: (item["y"], item["x"])):
        relevant = [other for other in words if abs(_centrey(other) - _centrey(word)) <= max(word["h"], other["h"])
                    and any(_in_column(other, header["columns"][field]) for field in ("net_weight", "gross_weight"))
                    and re.fullmatch(r"[0-9][0-9.,]*", other["text"], re.ASCII)]
        if relevant:
            candidates.append(word)
    return candidates


def _number(raw):
    if _DECIMAL.fullmatch(raw):
        return raw.rstrip("0").rstrip(".") if "." in raw else raw
    if re.fullmatch(r"[0-9]{1,3}(?: [0-9]{3})+(?:[.,][0-9]{1,6})?", raw, re.ASCII):
        clean = raw.replace(" ", "").replace(",", ".")
        if _DECIMAL.fullmatch(clean):
            return clean.rstrip("0").rstrip(".") if "." in clean else clean
    # An isolated 1,000 could be a decimal or grouped integer: do not guess.
    return None


def extract_layout_observations(review, document, layout):
    """Return source-bound line candidates and explicit geometry limitations.

    All four coordinate orientations are tried; only a unique header/row layout
    is accepted. Consecutive pages of the same reviewed logical document may
    reuse a prior header only at the exact same raster size/orientation, with
    matching row structure and an explicit continuation warning.
    """
    parsed = validate_layout(review, layout, source_sha256=document["source_sha256"])
    reconcile_documents(scope_id="layout-validation", source_fingerprint="0" * 64,
                        documents=[document], lines=[], required_fields=[])
    result_doc, lines, warnings = deepcopy(document), [], []
    previous = None

    def warn(code, page, **details):
        warnings.append({"code": code, "page": page, **details})

    def evidence(word):
        return {"document_id": document["document_id"], "source_sha256": document["source_sha256"],
                **{key: word[key] for key in ("page", "start", "end")}, "raw_value": word["text"]}

    for page in range(document["page_start"], document["page_end"] + 1):
        raw_words, size = parsed["words_by_page"].get(page), parsed["page_sizes"].get(page)
        if raw_words is None or size is None:
            warn("layout_page_unavailable", page)
            previous = None
            continue
        options = []
        for angle in (0, 90, 180, 270):
            words = _rotate(raw_words, size, angle)
            width = size["height"] if angle in {90, 270} else size["width"]
            for header in _headers(words, width):
                anchors = _primary_rows(words, header)
                if anchors:
                    options.append((angle, words, header, anchors, False))
        if not options and previous and previous["page"] == page - 1:
            old = previous["size"]
            if all(size[key] == old[key] for key in ("width", "height", "rotation_degrees")):
                words = _rotate(raw_words, size, previous["angle"])
                header = deepcopy(previous["header"])
                header["header_bottom"] = -1
                anchors = _primary_rows(words, header)
                if len(anchors) >= 2:
                    options.append((previous["angle"], words, header, anchors, True))
        if len(options) != 1:
            warn("layout_header_ambiguous" if options else "layout_header_unavailable", page,
                 alternatives=len(options))
            previous = None
            continue
        angle, words, header, anchors, carried = options[0]
        if carried:
            warn("layout_header_carried_from_previous_page", page)
        if angle:
            warn("layout_coordinate_rotation", page, degrees=angle)
        if not carried:
            header["unit_evidence"] = {}
            for field in ("net_weight", "gross_weight"):
                column = header["columns"][field]
                found = [word for word in words if _token(word["text"]) in {"kg", "кг"}
                         and _in_column(word, column)
                         and header["header_top"] <= _centrey(word) <= header["header_bottom"] + word["h"] * 3]
                if found:
                    header["unit_evidence"][field] = {"value": "kg", "evidence": evidence(found[0])}
        previous = {"page": page, "size": size, "angle": angle,
                    "header": deepcopy(header)}
        distances = [b["y"] - a["y"] for a, b in zip(anchors, anchors[1:]) if b["y"] > a["y"]]
        pitch = median(distances) if distances else max(anchors[0]["h"] * 3, 1)
        for index, anchor in enumerate(anchors):
            top = anchor["y"] - anchor["h"] * 0.5
            bottom = (anchors[index + 1]["y"] - anchors[index + 1]["h"] * 0.5
                      if index + 1 < len(anchors) else anchor["y"] + pitch * 1.25)
            if index and top <= anchors[index - 1]["y"] + anchors[index - 1]["h"] * 0.5:
                warn("layout_row_overlap", page, evidence=evidence(anchor))
                continue
            fields, refs, units = {}, [{"kind": header["primary"][4:], "value": anchor["text"],
                                      "evidence": evidence(anchor)}], []
            for field in ("net_weight", "gross_weight", "quantity", "ref_lot"):
                if field not in header["columns"]:
                    continue
                column = header["columns"][field]
                cell = [word for word in words if top <= _centrey(word) < bottom and _in_column(word, column)]
                numeric = [word for word in cell if re.fullmatch(r"[0-9][0-9.,]*", word["text"], re.ASCII)]
                if field == "ref_lot":
                    values = [word for word in cell if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}", word["text"], re.ASCII)]
                    if len(values) == 1:
                        refs.append({"kind": "lot", "value": values[0]["text"], "evidence": evidence(values[0])})
                    elif values:
                        warn("layout_lot_cell_ambiguous", page, evidence=[evidence(word) for word in values])
                    continue
                if not numeric:
                    warn("layout_cell_missing", page, field=field, row=anchor["text"])
                    continue
                numeric.sort(key=lambda word: word["x"])
                baseline = max(_centrey(word) for word in numeric) - min(_centrey(word) for word in numeric)
                if baseline > max(word["h"] for word in numeric) * 0.75:
                    warn("layout_cell_multiple_baselines", page, field=field, row=anchor["text"],
                         candidates=[evidence(word) for word in numeric])
                    continue
                a, b = min(word["start"] for word in numeric), max(word["end"] for word in numeric)
                raw = review["text"][a:b]
                if raw.split() != [word["text"] for word in numeric] or len(raw) > 300:
                    warn("layout_cell_span_noncontiguous", page, field=field, row=anchor["text"])
                    continue
                normalized = _number(" ".join(word["text"] for word in numeric))
                source = {"document_id": document["document_id"], "source_sha256": document["source_sha256"],
                          "page": page, "start": a, "end": b, "raw_value": raw}
                fields[field] = {"value": normalized, "evidence": source}
                if normalized is None:
                    warn("layout_cell_number_uncertain", page, field=field, evidence=source)
                if any(word["confidence"] < 70 for word in numeric):
                    warn("layout_cell_low_confidence", page, field=field, evidence=source)
                if field in {"net_weight", "gross_weight"}:
                    unit_words = [word for word in words if _token(word["text"]) in {"kg", "кг"}
                                  and _in_column(word, column)
                                  and (top <= _centrey(word) < bottom or
                                       header["header_top"] <= _centrey(word) <= header["header_bottom"] + word["h"] * 3)]
                    if unit_words:
                        units.append({"value": "kg", "evidence": evidence(unit_words[0])})
                    elif field in header.get("unit_evidence", {}):
                        units.append(deepcopy(header["unit_evidence"][field]))
                    else:
                        warn("layout_mass_unit_unknown", page, field=field, row=anchor["text"])
            if units and len(units) == sum(field in fields for field in ("net_weight", "gross_weight")):
                fields["mass_unit"] = deepcopy(units[0])
            if not any(field in fields for field in ("net_weight", "gross_weight", "quantity")):
                warn("layout_row_values_unresolved", page, evidence=evidence(anchor))
            identity = str(uuid5(NAMESPACE_URL,
                f"{document['source_sha256']}:{document['logical_document_id']}:{page}:layout:{anchor['start']}"))
            lines.append({"line_id": identity, "logical_document_id": document["logical_document_id"],
                          "references": refs, "fields": fields})
            if len(lines) > 200:
                _bad("layout_table_row_limit")
    reconcile_documents(scope_id="layout-validation", source_fingerprint="0" * 64,
                        documents=[result_doc], lines=lines, required_fields=[])
    return {"document": result_doc, "lines": lines, "warnings": warnings,
            "layout_valid": True, "analyzer_version": VERSION,
            "provenance_verified": False, "requires_review": True, "can_apply": False, "can_send": False}
