"""No network / Office execution: bounded local text adapters, on verified bytes."""
from datetime import date, datetime
import io
import json
import logging
import math
import os
import re
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile
import hashlib
from uuid import uuid4

MAX_TEXT = 100_000
MAX_NORMALIZED_ARTIFACT_BYTES = 25 * 1024 * 1024
MAX_XML = 8 * 1024 * 1024
MAX_EXPANDED = 24 * 1024 * 1024
MAX_CELLS = 20_000
MAX_STRUCTURED_ROWS = 200
MAX_STRUCTURED_COLUMNS = 40
MAX_STRUCTURED_CELLS = 2_000
MAX_STRUCTURED_CHARS = 40_000
MAX_STRUCTURED_CELL_CHARS = 1_000
OCR_ORIENTATION_THUMBNAIL = 1200
MAX_LAYOUT_WORDS_PER_PAGE = 10_000
MAX_LAYOUT_PAGES = 20
# The parent accepts at most 2 MB for the entire extraction payload. Layout is
# optional and must never displace the old text/review result from that budget.
MAX_LAYOUT_BYTES = 500_000
MAX_EXTRACTION_WITH_LAYOUT_BYTES = 1_900_000


class _StructuredRows:
    """A bounded sidecar; never truncate a cell or store a partial row."""

    def __init__(self):
        self.rows = []
        self.limited = False
        self.cell_count = 0
        self.char_count = 0

    def add(self, source, cells, uncertain=False):
        if self.limited:
            return
        if (len(self.rows) >= MAX_STRUCTURED_ROWS or len(cells) > MAX_STRUCTURED_COLUMNS or
                self.cell_count + len(cells) > MAX_STRUCTURED_CELLS or
                any(len(cell["text"]) > MAX_STRUCTURED_CELL_CHARS for cell in cells) or
                self.char_count + sum(len(cell["text"]) for cell in cells) > MAX_STRUCTURED_CHARS):
            self.limited = True
            return
        self.rows.append({"source": source, "cells": cells, "structure_uncertain": uncertain})
        self.cell_count += len(cells)
        self.char_count += sum(len(cell["text"]) for cell in cells)

    def result(self):
        return {"structured_rows": self.rows, "structured_rows_limited": self.limited}


def _xlsx_coordinate(column, row):
    letters = ""
    while column:
        column, digit = divmod(column - 1, 26)
        letters = chr(65 + digit) + letters
    return f"{letters}{row}"


def fail(code, message):
    return {"text": "", "warnings": [f"{code}: {message}"], "locations": [], "method": "unavailable"}


def check_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if len(archive.infolist()) > 1000:
            raise ValueError("archive_limit")
        if sum(item.file_size for item in archive.infolist()) > MAX_EXPANDED:
            raise ValueError("archive_limit")
        for item in archive.infolist():
            if item.file_size > MAX_XML or item.flag_bits & 1 or "vbaproject" in item.filename.lower():
                raise ValueError("office_content_blocked")
        return archive.namelist()


def word_xml(data):
    from defusedxml import ElementTree as ET
    names = check_zip(data)
    lines, locations = [], []
    structured = _StructuredRows()
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in names:
            if name != "word/document.xml" and not (name.startswith("word/header") or name.startswith("word/footer")):
                continue
            root = ET.fromstring(archive.read(name))
            # Complex fields may enclose an entire result table while their
            # markers live in paragraphs outside its cells. Fail closed for
            # all tables in that part; do not infer active field ranges.
            part_has_fields = any(root.findall('.//w:' + tag, ns)
                                  for tag in ('fldSimple', 'fldChar', 'instrText'))
            for index, paragraph in enumerate(root.findall(".//w:p", ns)):
                text = "".join(node.text or "" for node in paragraph.findall(".//w:t", ns)).strip()
                if text:
                    lines.append(text)
                    locations.append({"line": len(lines), "part": name, "paragraph": index + 1})
            # Tables commonly separate labels and values into adjacent cells.
            table_index = {table: index for index, table in enumerate(root.findall(".//w:tbl", ns), 1)}
            parents = {child: parent for parent in root.iter() for child in parent}
            for table, table_number in table_index.items():
                nested = False
                ancestor = parents.get(table)
                while ancestor is not None:
                    if ancestor.tag == "{" + ns["w"] + "}tbl":
                        nested = True
                        break
                    ancestor = parents.get(ancestor)
                for row_number, row in enumerate(table.findall("w:tr", ns), 1):
                    physical_cells = row.findall("w:tc", ns)
                    cell_texts = [" ".join(node.text or "" for node in cell.findall(".//w:t", ns)).strip()
                                  for cell in physical_cells]
                    uncertain = part_has_fields or nested or bool(row.findall("w:trPr/w:gridBefore", ns) or
                                               row.findall("w:trPr/w:gridAfter", ns)) or any(
                                              cell.findall(".//w:tbl", ns) or
                                              cell.findall(".//w:gridSpan", ns) or
                                              cell.findall(".//w:vMerge", ns) or
                                              cell.findall(".//w:hMerge", ns) or
                                              cell.findall(".//w:fldSimple", ns) or
                                              cell.findall(".//w:fldChar", ns) or
                                              cell.findall(".//w:instrText", ns) for cell in physical_cells)
                    structured.add({"kind": "docx", "part": name, "table": table_number, "row": row_number},
                                   [{"column": column, "text": value, "kind": "literal"}
                                    for column, value in enumerate(cell_texts, 1)], uncertain)
            for index, row in enumerate(root.findall(".//w:tr", ns)):
                cells = [" ".join(node.text or "" for node in cell.findall(".//w:t", ns)).strip() for cell in row.findall("w:tc", ns)]
                if len(cells) == 2 and all(cells):
                    lines.append(cells[0].rstrip(":") + ": " + cells[1])
                    locations.append({"line": len(lines), "part": name, "table_row": index + 1})
    return {"text": "\n".join(lines), "warnings": [], "locations": locations, "method": "docx_xml",
            "structured_rows_field_detection_version": 2,
            **structured.result()}


def excel(data, suffix):
    warnings, lines, locations = [], [], []
    structured = _StructuredRows()
    count = 0
    if suffix == ".xlsx":
        check_zip(data)
        import openpyxl
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False, keep_vba=False)
        if len(book.worksheets) > 20:
            raise ValueError("sheet_limit")
        try:
            for sheet in book.worksheets:
                if sheet.sheet_state != "visible":
                    warnings.append("hidden_sheet: Paslėptas lapas neinterpretuotas.")
                    continue
                for row_number, row in enumerate(sheet.iter_rows(), 1):
                    count += len(row)
                    if count > MAX_CELLS:
                        raise ValueError("cell_limit")
                    values = []
                    for cell in row:
                        if cell.data_type == "f":
                            warnings.append(f"formula_requires_review: {sheet.title}!{cell.coordinate}")
                            values.append("")
                        else:
                            values.append(_scalar(cell.value))
                    if any(cell.value is not None for cell in row):
                        structured.add({"kind": "xlsx", "sheet": sheet.title, "row": row_number},
                                       [{"column": column, "coordinate": _xlsx_coordinate(column, row_number),
                                         "text": value, "kind": "formula_unresolved" if cell.data_type == "f" else "literal"}
                                        for column, (cell, value) in enumerate(zip(row, values), 1)])
                    if any(values):
                        lines.append(_row_text(values))
                        locations.append({"line": len(lines), "sheet": sheet.title, "row": row_number,
                                          "cells": [_xlsx_coordinate(column, row_number) for column, cell in enumerate(row, 1)
                                                    if cell.value is not None]})
        finally:
            book.close()
    else:
        import xlrd
        book = xlrd.open_workbook(file_contents=data, on_demand=True, ragged_rows=True, logfile=io.StringIO())
        if book.nsheets > 20:
            raise ValueError("sheet_limit")
        warnings.append("xls_cached_values: Senajame XLS gali būti tik išsaugoti formulių rezultatai; būtina peržiūra.")
        try:
            for sheet in book.sheets():
                if sheet.visibility:
                    continue
                for number in range(sheet.nrows):
                    row = sheet.row(number)
                    count += len(row)
                    if count > MAX_CELLS:
                        raise ValueError("cell_limit")
                    values = [_scalar(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)) if cell.ctype == xlrd.XL_CELL_DATE
                              else _scalar(cell.value) for cell in row]
                    if any(values):
                        structured.add({"kind": "xls", "sheet": sheet.name, "row": number + 1},
                                       [{"column": column, "text": value, "kind": "cached_or_literal"}
                                        for column, value in enumerate(values, 1)])
                    if any(values):
                        lines.append(_row_text(values))
                        locations.append({"line": len(lines), "sheet": sheet.name, "row": number + 1})
        finally:
            book.release_resources()
    return {"text": "\n".join(lines), "warnings": list(dict.fromkeys(warnings)), "locations": locations,
            "method": "xlsx_cells" if suffix == ".xlsx" else "xls_cells", **structured.result()}


def _scalar(value):
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        # Never append decimal places to identifiers or round source amounts.
        return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
    return str(value).strip()


def _row_text(values):
    if len(values) >= 2 and values[0] and any(values[1:]):
        return values[0].rstrip(":") + ": " + "\t".join(value for value in values[1:] if value)
    return " ".join(value for value in values if value)


class _BoundedArtifactBuffer(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_NORMALIZED_ARTIFACT_BYTES:
            raise ValueError('normalized_artifact_size_limit')
        return super().write(data)


def image_ocr(data, artifact_directory=None):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 16_000_000
    with Image.open(io.BytesIO(data)) as source:
        if source.width * source.height > 16_000_000 or getattr(source, "n_frames", 1) != 1:
            raise ValueError("image_limit")
        image = ImageOps.exif_transpose(source).convert("RGB")
    normalized = None
    if artifact_directory:
        target = Path(artifact_directory) / 'normalized.pdf'
        # Complete encoding is bounded BEFORE any persistent bytes are written.
        with _BoundedArtifactBuffer() as encoded:
            image.save(encoded, "PDF", resolution=150.0)
            with target.open('xb') as destination:
                destination.write(encoded.getbuffer())
                destination.flush()
                os.fsync(destination.fileno())
        os.chmod(target, 0o600)
        normalized = {"filename": target.name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                      "source_sha256": hashlib.sha256(data).hexdigest(), "size_bytes": target.stat().st_size}
    result = _ocr_image(image)
    if "review" in result:
        result["review"]["source_sha256"] = hashlib.sha256(data).hexdigest()
    if "layout_v1" in result:
        result["layout_v1"]["source_sha256"] = hashlib.sha256(data).hexdigest()
    return dict(result, normalized_artifact=normalized)


def _review_bundle(pages, source_sha256):
    chunks, locations = [], []
    offset = 0
    for number, (text, method, mean, minimum, uncertain) in enumerate(pages, 1):
        if number > 1:
            offset += 1
        end = offset + len(text)
        if end > MAX_TEXT:
            raise ValueError("document_text_limit")
        chunks.append(text)
        locations.append({"page": number, "start": offset, "end": end, "method": method,
                          "mean_confidence": mean, "minimum_confidence": minimum,
                          "uncertain": uncertain, "text_available": bool(text.strip())})
        offset = end
    return {"version": 1, "source_sha256": source_sha256, "text": "\n".join(chunks),
            "pages": locations, "complete": all(page["text_available"] for page in locations),
            "requires_review": True}


def _layout_warning(result, code='unavailable'):
    result['warnings'] = list(dict.fromkeys([*result.get('warnings', []),
        f'ocr_layout_{code}: OCR žodžių koordinatės nepatvirtintos; tekstas paliktas peržiūrai.']))
    return result


def _attach_layout(result, layout):
    """Optional metadata must not invalidate an otherwise usable old result."""
    if layout is None:
        return result
    try:
        if len(json.dumps(layout, ensure_ascii=True).encode('ascii')) > MAX_LAYOUT_BYTES:
            return _layout_warning(result, 'byte_limit')
        combined = {**result, 'layout_v1': layout}
        if len(json.dumps(combined, ensure_ascii=True).encode('ascii')) > MAX_EXTRACTION_WITH_LAYOUT_BYTES:
            return _layout_warning(result, 'byte_limit')
        return combined
    except (ValueError, TypeError, UnicodeError, OverflowError):
        return _layout_warning(result)


def _ocr_layout(api, image, tesserocr, text, *, rotation=0):
    """Capture this recognition's word geometry without another OCR pass.

    Offsets are exact Unicode positions in GetUTF8Text. Only whitespace may
    separate iterator words; lost, reordered or normalized tokens invalidate the
    entire page layout instead of manufacturing a span by searching ahead.
    Coordinates refer to the oriented OCR image, not PDF points or raw pixels.
    """
    width, height = image.width, image.height
    if (type(width) is not int or type(height) is not int or width <= 0 or height <= 0
            or width * height > 16_000_000 or type(text) is not str
            or not text.strip() or len(text) > MAX_TEXT
            or type(rotation) is not int or rotation not in (0, 90, 180, 270)):
        raise ValueError('layout_page_invalid')
    level = tesserocr.RIL.WORD
    iterator = api.GetIterator()
    if iterator is None:
        raise ValueError('layout_iterator_unavailable')
    words, offset, visited = [], 0, 0
    while True:
        visited += 1
        if visited > MAX_LAYOUT_WORDS_PER_PAGE * 4:
            raise ValueError('layout_iterator_limit')
        word = iterator.GetUTF8Text(level)
        # Native Tesseract exposes table ruling lines as whitespace-only WORD
        # entries. They contain no text and have no usable word geometry. Do
        # not consume a character or search ahead for them: exact coverage of
        # all actual text is still required below, and iteration stays bounded.
        if type(word) is str and not word.strip():
            if not iterator.Next(level):
                break
            continue
        if len(words) >= MAX_LAYOUT_WORDS_PER_PAGE:
            raise ValueError('layout_word_limit')
        box, confidence = iterator.BoundingBox(level), iterator.Confidence(level)
        if (type(word) is not str or not word or word != word.strip()
                or any(char.isspace() for char in word)
                or type(box) not in (tuple, list) or len(box) != 4
                or any(type(value) is not int for value in box)
                or not 0 <= box[0] < box[2] <= width or not 0 <= box[1] < box[3] <= height
                or type(confidence) not in (int, float) or not math.isfinite(confidence)
                or not 0 <= confidence <= 100):
            raise ValueError('layout_word_invalid')
        while offset < len(text) and text[offset].isspace():
            offset += 1
        if not text.startswith(word, offset):
            raise ValueError('layout_text_mismatch')
        end = offset + len(word)
        words.append({'text': word, 'left': box[0], 'top': box[1],
                      'width': box[2] - box[0], 'height': box[3] - box[1],
                      'confidence': round(confidence, 3), 'page': 1, 'start': offset, 'end': end})
        offset = end
        if not iterator.Next(level):
            break
    if not words or text[offset:].strip():
        raise ValueError('layout_text_mismatch')
    return {'version': 1, 'coordinate_space': 'ocr_oriented_pixels', 'source_sha256': '',
            'text_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(), 'words': words,
            'page_sizes': [{'page': 1, 'width': width, 'height': height, 'rotation_degrees': rotation}]}


def _cmr_header_candidate(word, words, width, height):
    return (.65 <= width / height <= .78
            and any(w['text'] == 'CMR' and w['confidence'] >= 85 for w in words)
            and re.fullmatch(r'(?:[0-9]{6}|[0-9]{8}|[0-9]{10})', word['text'])
            and word['confidence'] >= 85 and word['width'] > word['height']
            and .5 * width <= word['left'] <= .8 * width
            and .35 * height <= word['top'] <= .65 * height)


def _cmr_header_anchors(tokens):
    """Exact independently read numbered label; no fuzzy OCR correction."""
    text = [t.strip('.,|[]').casefold() for t, _ in tokens]
    pairs = [i for i in range(len(text)-1) if text[i:i+2] == ['statistical', 'no']]
    if len(pairs) != 1:
        return None
    i = pairs[0]
    numbers = [[j] for j in range(i) if text[j] == '10']
    numbers += [[j, j+1] for j in range(i-1) if text[j:j+2] == ['1', '0']]
    if len(numbers) != 1:
        return None
    confidence = [tokens[j][1] for j in numbers[0] + [i, i+1]]
    if any(not 85 <= v <= 100 for v in confidence):
        return None
    return {'text': '10 Statistical No', 'minimum_confidence': min(confidence),
            'mean_confidence': round(sum(confidence)/len(confidence), 3)}


def _cmr_header_check(image, word, tesserocr, model_directory):
    from PIL import ImageOps
    h = word['height']
    rect = [max(0, word['left']-2*h), max(0, word['top']-3*h),
            min(image.width, word['left']+word['width']+2*h), word['top']-3]
    if rect[3] <= rect[1] or (rect[2]-rect[0])*(rect[3]-rect[1]) > 250_000:
        return None
    crop = image.crop(rect)
    enlarged = crop.resize((crop.width*3, crop.height*3))
    bordered = ImageOps.expand(enlarged, border=15, fill=255)
    reads = []
    try:
        for psm in (6, 11):
            with tesserocr.PyTessBaseAPI(path=model_directory, lang='eng', psm=psm) as api:
                api.SetImage(bordered); api.Recognize()
                iterator = api.GetIterator(); tokens = []
                if iterator is None:
                    return None
                while True:
                    value = (iterator.GetUTF8Text(tesserocr.RIL.WORD) or '').strip()
                    if value:
                        tokens.append((value, iterator.Confidence(tesserocr.RIL.WORD)))
                    if len(tokens) > 32:
                        return None
                    if not iterator.Next(tesserocr.RIL.WORD):
                        break
                read = _cmr_header_anchors(tokens)
                if read is None:
                    return None
                reads.append({'psm': psm, **read})
        return {'page': word['page'], 'start': word['start'], 'end': word['end'],
            'rect': rect, 'rotation': 0, 'scale': 3, 'border': 15, 'language': 'eng',
            'kind': 'cmr_header', 'reads': reads,
            'crop_sha256': hashlib.sha256(crop.tobytes()).hexdigest()}
    finally:
        bordered.close(); enlarged.close(); crop.close()


def _crop_checks(image, layout, tesserocr, model_directory, languages):
    """Independent bounded native reads; never alter original words/confidence."""
    if (not hasattr(image, 'crop') or not hasattr(tesserocr.PSM, 'SINGLE_LINE')
            or not hasattr(tesserocr.PSM, 'SINGLE_WORD')):
        return None
    from PIL import ImageOps
    checks, attempted = [], 0
    for word in layout['words']:
        if _cmr_header_candidate(word, layout['words'], image.width, image.height):
            if attempted >= 8:
                break
            attempted += 1
            check = _cmr_header_check(image, word, tesserocr, model_directory)
            if check is not None:
                checks.append(check)
            continue
        token = word['text'].casefold()
        numeric = bool(re.fullmatch(r'[0-9][0-9.,]*', token, re.ASCII))
        kind = ('number' if numeric and word['confidence'] < 70 else
                'unit' if token in {'kr', 'kt', 'кт'} or token in {'kg', 'кг'} and word['confidence'] < 70 else None)
        if kind is None:
            continue
        if attempted >= 8:
            break
        attempted += 1
        left, top = max(0, word['left'] - 3), max(0, word['top'] - 3)
        right = min(image.width, word['left'] + word['width'] + 3)
        bottom = min(image.height, word['top'] + word['height'] + 3)
        if (right - left) * (bottom - top) > 250_000:
            continue
        language = ('rus' if kind == 'unit' and 'rus' in languages.split('+')
                    and (token in {'kr', 'kt', 'кт', 'кг'}) else languages)
        successes = []
        crop = image.crop((left, top, right, bottom))
        try:
            digest = hashlib.sha256(crop.tobytes()).hexdigest()
            angles = (90, 270) if word['height'] > word['width'] else (0, 180)
            for angle in angles:
                rotated = crop.rotate(angle, expand=True)
                enlarged = rotated.resize((rotated.width * 3, rotated.height * 3))
                bordered = ImageOps.expand(enlarged, border=15, fill=255)
                reads = []
                try:
                    for psm in (7, 8):
                        with tesserocr.PyTessBaseAPI(path=model_directory, lang=language, psm=psm) as api:
                            api.SetImage(bordered); api.Recognize()
                            text = api.GetUTF8Text().strip()
                            confidences, mean = api.AllWordConfidences(), api.MeanTextConf()
                            minimum = min(confidences) if confidences else -1
                            normalized = text.casefold()
                            if (not 70 <= minimum <= 100 or not 70 <= mean <= 100
                                    or (kind == 'number' and text != word['text'])
                                    or (kind == 'unit' and normalized not in {'kg', 'кг'})):
                                break
                            reads.append({'psm': psm, 'text': text,
                                'minimum_confidence': minimum, 'mean_confidence': mean})
                    if len(reads) == 2:
                        successes.append({'page': word['page'], 'start': word['start'], 'end': word['end'],
                            'rect': [left, top, right, bottom], 'rotation': angle, 'scale': 3, 'border': 15,
                            'language': language, 'kind': kind, 'reads': reads, 'crop_sha256': digest})
                finally:
                    bordered.close(); enlarged.close(); rotated.close()
            if len(successes) == 1:
                checks.append(successes[0])
        finally:
            crop.close()
    return checks


def _orientation_score(confidence, text):
    """Compare only bounded thumbnail recognition, never business field values."""
    if type(text) is not str or len(text) > MAX_TEXT or not text.strip():
        return 0
    return sum(max(value - 50, 0) for value in (confidence or []) if type(value) is int and 0 <= value <= 100)


def _oriented_ocr_image(image, tesserocr, model_directory, languages):
    """A small OSD proposal must beat the original view before any rotation.

    Low-confidence OSD alone can invert an upright invoice. Compare original
    and suggested orientation with the same multilingual thumbnail recognizer;
    at most two probes are made. Missing/unsuccessful OSD retains the original.
    """
    diagnostics = {"rotation_degrees": 0, "orientation_method": "unavailable"}
    if not (Path(model_directory) / "osd.traineddata").is_file() or not hasattr(tesserocr.PSM, "OSD_ONLY"):
        return image, diagnostics
    probe = image.convert("L")
    try:
        probe.thumbnail((OCR_ORIENTATION_THUMBNAIL, OCR_ORIENTATION_THUMBNAIL))
        try:
            with tesserocr.PyTessBaseAPI(path=model_directory, lang="osd", psm=tesserocr.PSM.OSD_ONLY) as detector:
                detector.SetImage(probe)
                orientation = detector.DetectOrientationScript()
        except RuntimeError:
            # OSD is a proposal source; sparse pages may have no detectable
            # script. The full-size recognizer still has its original safeguards.
            return image, diagnostics
        if not isinstance(orientation, dict):
            return image, diagnostics
        angle, confidence = orientation.get("orient_deg"), orientation.get("orient_conf")
        if type(angle) is not int or angle not in (0, 90, 180, 270):
            return image, diagnostics
        if type(confidence) not in (int, float) or not math.isfinite(confidence) or not 0 <= confidence <= 100:
            return image, diagnostics
        diagnostics.update(orientation_method="osd_probe", orientation_confidence=round(confidence, 3))
        if not angle:
            return image, diagnostics
        # The OSD engine has ended before this probe engine is initialized.
        # It too ends before the caller creates the full-resolution engine.
        with tesserocr.PyTessBaseAPI(path=model_directory, lang=languages, psm=tesserocr.PSM.AUTO) as api:
            api.SetImage(probe)
            api.Recognize()
            original_score = _orientation_score(api.AllWordConfidences(), api.GetUTF8Text())
            candidate = probe.rotate(angle, expand=True)
            try:
                api.SetImage(candidate)
                api.Recognize()
                rotated_score = _orientation_score(api.AllWordConfidences(), api.GetUTF8Text())
            finally:
                candidate.close()
        # A meaningful improvement is required; close scores keep the original.
        if rotated_score >= max(150, original_score * 1.15):
            diagnostics["rotation_degrees"] = angle
            return image.rotate(angle, expand=True), diagnostics
        return image, diagnostics
    finally:
        probe.close()


def _ocr_image(image):
    # Tesseract API does not create a child process or execute document content.
    try:
        import tesserocr
    except ImportError:
        return fail("document_dependency_missing", "OCR priemonė neįdiegta; originalas paliktas peržiūrai.")
    model_directory = os.environ.get("DOCUMENT_TESSDATA", "")
    languages = os.environ.get("DOCUMENT_OCR_LANG", "eng+lit")
    if not model_directory or not all((Path(model_directory) / (language + ".traineddata")).is_file() for language in languages.split("+")):
        return fail("ocr_models_missing", "OCR kalbų duomenys neparuošti; dokumentas paliktas peržiūrai.")
    oriented, diagnostics = _oriented_ocr_image(image, tesserocr, model_directory, languages)
    diagnostics["ocr_languages"] = languages
    layout, layout_failed = None, False
    try:
        with tesserocr.PyTessBaseAPI(path=model_directory, lang=languages, psm=tesserocr.PSM.AUTO) as api:
            api.SetImage(oriented)
            api.Recognize()
            confidence = api.AllWordConfidences()
            mean = api.MeanTextConf()
            text = api.GetUTF8Text()
            if len(text) <= MAX_TEXT:
                try:
                    layout = _ocr_layout(api, oriented, tesserocr, text,
                                         rotation=diagnostics['rotation_degrees'])
                except Exception:
                    # Geometry is optional. Unsupported native iterators and
                    # malformed coordinates cannot erase the legacy OCR text.
                    layout_failed = True
    finally:
        if oriented is not image:
            oriented.close()
    minimum = min(confidence) if confidence else None
    uncertain = not confidence or minimum < 70 or mean < 85
    if len(text) > MAX_TEXT:
        return fail("document_text_limit", "Viršyta dokumento teksto riba.")
    uncertain = uncertain or not bool(text.strip())
    review = _review_bundle([(text, "tesseract_local", mean, minimum, uncertain)], "")
    location = dict(diagnostics, image=1, mean_confidence=mean, minimum_confidence=minimum)
    if uncertain:
        result = dict(fail("ocr_uncertain", "OCR rezultatą būtina sutikrinti su originalu; jis nenaudojamas automatiniams laukams."),
                      review=review, locations=[location])
    else:
        result = {"text": text, "warnings": ["ocr_requires_review: OCR tekstą ir skaičius būtina sutikrinti su originalu."],
                  "locations": [location], "method": "tesseract_local", "review": review}
    if layout_failed:
        _layout_warning(result)
    return _attach_layout(result, layout)



_PDF_WORKER_MODULE = None
_PDF_WORKER_SHA256 = 'dd527abaabbbd1bea5b1089669122cee7487f87ea69bd97602aad2fd8859fab2'


def _isolated_pdf_worker():
    """Load only validated retained sibling bytes, without changing sys.path.

    One process-local module snapshot; the legacy non-isolated invocation is
    unchanged. No PDF/model/engine function runs while loading the module.
    """
    global _PDF_WORKER_MODULE
    if _PDF_WORKER_MODULE is not None:
        return _PDF_WORKER_MODULE
    import stat
    import types
    parent = str(Path(__file__).parent)
    if (not sys.flags.isolated or sys.platform != 'linux'
            or re.fullmatch(r'/srv/assessor/(?:test-releases|preparation-releases)/[A-Za-z0-9][A-Za-z0-9._-]{0,127}/payload/backend/app/domain/drafts', parent) is None):
        raise ImportError('pdf_worker_source_root_untrusted')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    owned = set()
    data = bytearray()
    try:
        fd = os.open('/', flags); owned.add(fd)
        for component in parent.split('/')[1:]:
            value = os.fstat(fd)
            if not stat.S_ISDIR(value.st_mode) or value.st_uid != 0 or value.st_mode & 0o022:
                raise ImportError('pdf_worker_source_directory_untrusted')
            child = os.open(component, flags, dir_fd=fd); owned.add(child)
            owned.remove(fd); _dependency_close(fd); fd = child
        directory = os.fstat(fd)
        if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != 0 or directory.st_mode & 0o022:
            raise ImportError('pdf_worker_source_directory_untrusted')
        source = os.open('pdf_text_worker.py', os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=fd)
        owned.add(source)
        before = os.fstat(source)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != 0 or before.st_nlink != 1
                or before.st_mode & 0o022 or not 0 < before.st_size <= 262144):
            raise ImportError('pdf_worker_source_metadata_untrusted')
        while len(data) < 262145:
            chunk = os.read(source, min(65536, 262145-len(data)))
            if not chunk:break
            data.extend(chunk)
        if (len(data) != before.st_size or len(data) > 262144
                or hashlib.sha256(data).hexdigest() != _PDF_WORKER_SHA256
                or _dependency_identity(os.fstat(source)) != _dependency_identity(before)
                or _dependency_identity(os.stat('pdf_text_worker.py', dir_fd=fd, follow_symlinks=False)) != _dependency_identity(before)
                or _dependency_identity(os.fstat(fd)) != _dependency_identity(directory)):
            raise ImportError('pdf_worker_source_changed')
    finally:
        # Existing close helper removes each FD before its only close attempt.
        # Ambiguous cleanup prevents loading; never retry an FD number.
        _dependency_close_all(owned)
    module = types.ModuleType('_validated_document_pdf_worker')
    module.__file__ = parent + '/pdf_text_worker.py'
    exec(compile(bytes(data), module.__file__, 'exec'), module.__dict__)
    _PDF_WORKER_MODULE = module
    return module


def pdf_document(data):
    if sys.flags.isolated:
        helper = _isolated_pdf_worker()
        MAX_PAGES, pdf_text = helper.MAX_PAGES, helper.extract
    else:
        from pdf_text_worker import MAX_PAGES, extract as pdf_text
    result = pdf_text(data, include_pages=True)
    pages = result.pop("pages", None)
    # Only a successfully preflighted document with missing text may reach OCR.
    # Encryption, page/stream/size limits and malformed content never fall back.
    if not pages or not any(not page.strip() for page in pages):
        output = dict(result, method="pdf_text", locations=[{"page": i + 1, "method": "pdf_text"} for i in range(len(pages or []))])
        if pages:
            # The safe PDF parser completed every page. Bind native text to the
            # same review contract as OCR, without bypassing human confirmation.
            output["review"] = _review_bundle(
                [(text, "pdf_text", None, None, False) for text in pages],
                hashlib.sha256(data).hexdigest(),
            )
        return output
    if len(pages) > MAX_PAGES:
        return fail("pdf_ocr_page_limit", f"PDF su OCR leidžiama iki {MAX_PAGES} puslapių; reikia peržiūros.")
    import pypdfium2 as pdfium
    chunks, locations, review_pages, warnings = [], [], [], []
    layouts = []
    trusted = True
    total_pixels = 0
    with pdfium.PdfDocument(data) as document:
        if len(document) != len(pages):
            return fail("pdf_page_mismatch", "PDF skaitytuvų puslapių skaičiai nesutampa.")
        for number, text in enumerate(pages):
            location = {"page": number + 1, "method": "pdf_text"}
            review_page = (text, "pdf_text", None, None, False)
            if not text.strip():
                page = document[number]
                try:
                    width, height = page.get_size()
                    scale = 200 / 72
                    if not all(math.isfinite(value) and 0 < value <= 2880 for value in (width, height)):
                        return fail("pdf_ocr_pixel_limit", "PDF puslapis per didelis OCR.")
                    pixels = math.ceil(width * scale) * math.ceil(height * scale)
                    total_pixels += pixels
                    if pixels > 16_000_000 or total_pixels > 32_000_000:
                        return fail("pdf_ocr_pixel_limit", "Viršyta PDF OCR vaizdo riba.")
                    # Native grayscale avoids allocating a full RGB bitmap for
                    # large scanned pages before OCR under the same memory cap.
                    bitmap = page.render(scale=scale, may_draw_forms=False, grayscale=True)
                    try:
                        image = bitmap.to_pil()
                        try:
                            recognized = _ocr_image(image)
                        finally:
                            image.close()
                    finally:
                        bitmap.close()
                finally:
                    page.close()
                if any(warning.startswith("document_text_limit") for warning in recognized.get("warnings", [])):
                    return fail("document_text_limit", "Viršyta dokumento teksto riba.")
                warnings.extend(recognized.get("warnings", []))
                review = recognized.get("review")
                if review:
                    confidence = review["pages"][0]
                    review_page = (review["text"], "tesseract_local", confidence["mean_confidence"],
                                   confidence["minimum_confidence"], confidence["uncertain"])
                else:
                    confidence = (recognized.get("locations") or [{}])[0]
                    review_page = (recognized["text"], "tesseract_local", confidence.get("mean_confidence"),
                                   confidence.get("minimum_confidence"),
                                   not bool(recognized["text"].strip()))
                if recognized.get('layout_v1'):
                    # The local sidecar refers to this page's review text,
                    # which may remain display-only when OCR is uncertain.
                    layouts.append((number + 1, recognized['layout_v1']))
                if not recognized["text"].strip():
                    trusted = False
                    location = {"page": number + 1, "method": "ocr_failed"}
                    diagnostics = (recognized.get("locations") or [{}])[0]
                    for key in ("rotation_degrees", "orientation_method", "orientation_confidence", "ocr_languages"):
                        if key in diagnostics:
                            location[key] = diagnostics[key]
                else:
                    text = recognized["text"]
                    location = dict(recognized["locations"][0], page=number + 1, method="tesseract_local", dpi=200)
                    location.pop("image", None)
            chunks.append(text)
            locations.append(location)
            review_pages.append(review_page)
            if sum(len(item[0]) for item in review_pages) + len(review_pages) - 1 > MAX_TEXT:
                return fail("document_text_limit", "Viršyta dokumento teksto riba.")
    warnings.append("ocr_requires_review: OCR tekstą ir skaičius būtina sutikrinti su originalu.")
    result = {"text": "\n".join(chunks) if trusted else "", "warnings": list(dict.fromkeys(warnings)),
            "method": "pdf_text_and_local_ocr" if trusted else "unavailable",
            "locations": locations if trusted else [item for item in locations if item["method"] == "ocr_failed"],
            "review": _review_bundle(review_pages, hashlib.sha256(data).hexdigest())}
    if layouts:
        try:
            if len(result['review']['pages']) > MAX_LAYOUT_PAGES:
                raise ValueError('layout_page_limit')
            words, sizes, crop_checks = [], [], []
            crop_checks_supported = False
            for number, layout in layouts:
                page = result['review']['pages'][number - 1]
                page_text = result['review']['text'][page['start']:page['end']]
                if (layout['text_sha256'] != hashlib.sha256(page_text.encode('utf-8')).hexdigest()
                        or len(layout['page_sizes']) != 1 or not 1 <= len(layout['words']) <= MAX_LAYOUT_WORDS_PER_PAGE):
                    raise ValueError('layout_text_mismatch')
                sizes.append({**layout['page_sizes'][0], 'page': number})
                words.extend({**word, 'page': number, 'start': page['start'] + word['start'],
                              'end': page['start'] + word['end']} for word in layout['words'])
                if 'crop_checks' in layout:
                    crop_checks_supported = True
                    crop_checks.extend({**check, 'page': number, 'start': page['start'] + check['start'],
                                        'end': page['start'] + check['end']} for check in layout['crop_checks'])
            combined = {'version': 1, 'coordinate_space': 'ocr_oriented_pixels',
                        'source_sha256': result['review']['source_sha256'],
                        'text_sha256': hashlib.sha256(result['review']['text'].encode('utf-8')).hexdigest(),
                        'words': words, 'page_sizes': sizes}
            if crop_checks_supported:
                combined['crop_checks'] = crop_checks
            result = _attach_layout(result, combined)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError):
            _layout_warning(result)
    return result


def legacy_word(data):
    if not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        return fail("doc_invalid", "Reikalingas tikras Word 97–2003 DOC dokumentas.")
    executable = os.environ.get("DOCUMENT_ANTIWORD", "antiword")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "original.doc"
        path.write_bytes(data)
        result = subprocess.run([executable, "-w", "0", "-m", "UTF-8.txt", str(path)],
                                capture_output=True, timeout=8, check=False)
        if result.returncode or len(result.stdout) > 400_000:
            return fail("doc_conversion_failed", "Seno Word dokumento nuskaityti nepavyko.")
        return {"text": result.stdout.decode("utf-8", errors="strict"),
                "warnings": ["doc_requires_review: Senas Word formatas; būtina peržiūra."],
                "locations": [{"part": "legacy_word_text"}], "method": "antiword_local"}


def pdf_layout_crop_checks(envelope):
    """Re-read bounded original pixels; never run or replace primary OCR text."""
    import pypdfium2 as pdfium
    import tesserocr
    length = int.from_bytes(envelope[:4], 'big')
    if not 0 < length <= 800_000 or len(envelope) <= length + 4:
        raise ValueError('crop_seed_limit')
    seed = json.loads(envelope[4:4 + length])
    data = envelope[4 + length:]
    review, layout = seed['review'], seed['layout']
    source = hashlib.sha256(data).hexdigest()
    if (set(seed) != {'review', 'layout'} or not data.startswith(b'%PDF-')
            or review['source_sha256'] != source or layout['source_sha256'] != source
            or layout['text_sha256'] != hashlib.sha256(review['text'].encode()).hexdigest()
            or len(layout['words']) > 20000 or not 0 < len(layout['page_sizes']) <= 20):
        raise ValueError('crop_seed_source_invalid')
    model_directory = os.environ.get('DOCUMENT_TESSDATA', '')
    languages = os.environ.get('DOCUMENT_OCR_LANG', 'eng+lit')
    if not model_directory or not all((Path(model_directory)/(n+'.traineddata')).is_file() for n in languages.split('+')):
        raise ValueError('crop_models_unavailable')
    checks, pixels = [], 0
    with pdfium.PdfDocument(data) as document:
        if len(document) > 20:
            raise ValueError('crop_page_limit')
        for size in layout['page_sizes']:
            number = size['page']
            if type(number) is not int or not 1 <= number <= len(document):
                raise ValueError('crop_page_invalid')
            page_words = [w for w in layout['words'] if w['page'] == number]
            if not any((w['confidence'] < 70 and re.fullmatch(r'[0-9][0-9.,]*', w['text'], re.ASCII))
                       or w['text'].casefold() in {'kr', 'kt', 'кт'}
                       or w['confidence'] < 70 and w['text'].casefold() in {'kg', 'кг'}
                       or size['rotation_degrees'] == 0 and _cmr_header_candidate(w, page_words, size['width'], size['height'])
                       for w in page_words):
                continue
            page = document[number - 1]
            try:
                width, height = page.get_size()
                if not all(math.isfinite(v) and 0 < v <= 2880 for v in (width, height)):
                    raise ValueError('crop_pixel_limit')
                count = math.ceil(width * 200 / 72) * math.ceil(height * 200 / 72)
                pixels += count
                if count > 16_000_000 or pixels > 32_000_000:
                    raise ValueError('crop_pixel_limit')
                bitmap = page.render(scale=200 / 72, may_draw_forms=False, grayscale=True)
                try:
                    image = bitmap.to_pil()
                    oriented = image.rotate(size['rotation_degrees'], expand=True) if size['rotation_degrees'] else image
                    try:
                        if oriented.size != (size['width'], size['height']):
                            raise ValueError('crop_geometry_changed')
                        result = _crop_checks(oriented, {'words': page_words}, tesserocr, model_directory, languages)
                        if result is None:
                            raise ValueError('crop_native_unavailable')
                        checks.extend(result)
                    finally:
                        if oriented is not image: oriented.close()
                        image.close()
                finally:
                    bitmap.close()
            finally:
                page.close()
    return _attach_layout({'text': '', 'locations': [], 'warnings': [], 'method': 'exact_layout_crop_checks'},
                          {**layout, 'crop_checks': checks})


def extract(data, suffix, artifact_directory=None):
    if suffix == '.pdf-layout-crops':
        return pdf_layout_crop_checks(data)
    if suffix == ".pdf":
        return pdf_document(data)
    if suffix == ".docx":
        return word_xml(data)
    if suffix in {".xlsx", ".xls"}:
        return excel(data, suffix)
    if suffix in {".png", ".jpg", ".jpeg"}:
        return image_ocr(data, artifact_directory)
    if suffix == ".doc":
        return legacy_word(data)
    if suffix in {".txt", ".json", ".csv"}:
        return {"text": data.decode("utf-8", errors="strict"), "warnings": [], "locations": [{"part": "text"}], "method": "utf8_text"}
    return fail("unsupported_file_type", "Šio failo formato nuskaitymas nepalaikomas.")



# Opt-in dependency metadata only. Never invoked by the document dispatcher.
OCR_DEPENDENCY_SCHEMA = 'DOCUMENT_OCR_DEPENDENCY_METADATA_V1'
OCR_DEPENDENCY_MODEL_SHA = {
    'eng': '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2',
    'lit': '1e383df5b055583bc01cb5764ecdf74c540753f2cb3f8205e7105361da4bc989',
    'rus': 'e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225',
}
OCR_DEPENDENCY_FILE_CAP = 64 * 1024 * 1024

class _DependencyHold(ValueError):
    pass


def _dependency_engine_metadata():
    # Package/native version metadata; no PyTessBaseAPI, model initialization or document.
    import importlib.metadata
    import importlib.util
    import re
    if importlib.util.find_spec('tesserocr') is None:
        raise _DependencyHold('ENGINE_MODULE_UNAVAILABLE')
    package = importlib.metadata.version('tesserocr')
    if type(package) is not str or re.fullmatch(r'[0-9][0-9A-Za-z.+_-]{0,63}', package) is None:
        raise _DependencyHold('ENGINE_VERSION_UNAVAILABLE')
    import tesserocr
    version = tesserocr.tesseract_version()
    if type(version) is not str or len(version) > 2048:
        raise _DependencyHold('ENGINE_VERSION_UNAVAILABLE')
    match = re.search(r'(?m)^tesseract ([0-9]+(?:\.[0-9]+){1,3})(?:\s|$)', version)
    if match is None:
        raise _DependencyHold('ENGINE_VERSION_UNAVAILABLE')
    return {'module_present': True, 'package_version': package, 'native_version': match.group(1)}



def _dependency_close(fd):
    try:
        os.close(fd)
    except OSError:
        # A failed close is ambiguous: never retry an fd number that may have
        # been reused, and never claim successful local cleanup.
        raise _DependencyHold('FD_CLEANUP_UNPROVEN') from None


def _dependency_close_all(owned):
    failed = False
    for fd in list(owned):
        owned.remove(fd)
        try:
            os.close(fd)
        except OSError:
            failed = True
    if failed:
        raise _DependencyHold('FD_CLEANUP_UNPROVEN')


def _dependency_identity(value):
    return tuple(getattr(value, key) for key in
                 ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns',
                  'st_mode', 'st_uid', 'st_gid', 'st_nlink'))


def _dependency_root(directory):
    import stat
    # Restrictive release-local public boundary, not an active-path guess.
    import re
    if re.fullmatch(r'/srv/assessor/(?:test-releases|preparation-releases)/[A-Za-z0-9][A-Za-z0-9._-]{0,127}/tessdata', directory) is None:
        raise _DependencyHold('CONFIGURED_PATH_OUTSIDE_PUBLIC_RELEASE_ROOT')
    if any(part in {'.', '..'} for part in directory.split('/')):
        raise _DependencyHold('CONFIGURED_PATH_INVALID')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open('/', flags)
    owned = {fd}
    try:
        for component in directory.split('/')[1:]:
            st = os.fstat(fd)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
                raise _DependencyHold('PUBLIC_ROOT_OWNER_OR_MODE_HOLD')
            child = os.open(component, flags, dir_fd=fd)
            owned.add(child)
            st = os.fstat(child)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
                raise _DependencyHold('PUBLIC_ROOT_OWNER_OR_MODE_HOLD')
            owned.remove(fd)
            _dependency_close(fd)
            fd = child
        owned.remove(fd)  # Single successful ownership transfer to the caller.
        return fd
    finally:
        _dependency_close_all(owned)


def _dependency_model(fd, language):
    import hashlib
    import stat
    name = language + '.traineddata'
    named = os.stat(name, dir_fd=fd, follow_symlinks=False)
    leaf = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=fd)
    try:
        before = os.fstat(leaf)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != 0
                or before.st_mode & 0o022 or before.st_nlink != 1
                or type(before.st_size) is not int or not 0 < before.st_size <= OCR_DEPENDENCY_FILE_CAP
                or _dependency_identity(named) != _dependency_identity(before)):
            raise _DependencyHold('MODEL_IDENTITY_OR_SIZE_HOLD')
        digest = hashlib.sha256()
        size = 0
        while True:
            data = os.read(leaf, 1024 * 1024)
            if not data:
                break
            size += len(data)
            if size > OCR_DEPENDENCY_FILE_CAP:
                raise _DependencyHold('MODEL_SIZE_HOLD')
            digest.update(data)
        after = os.fstat(leaf)
        named_after = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (size != before.st_size or _dependency_identity(before) != _dependency_identity(after)
                or _dependency_identity(after) != _dependency_identity(named_after)):
            raise _DependencyHold('MODEL_CURRENT_CAS_HOLD')
        actual = digest.hexdigest()
        return {'language': language, 'bytes': size, 'sha256': actual,
                'reference_match': actual == OCR_DEPENDENCY_MODEL_SHA[language], 'current_CAS': True}
    finally:
        _dependency_close(leaf)


def ocr_dependency_metadata(*, working_text_profile=False):
    """Selected inherited public config only. No environment mapping/dump or model run."""
    import re
    result = {'schema': OCR_DEPENDENCY_SCHEMA, 'status': 'HOLD', 'reason': 'UNAVAILABLE',
              'configured_public_path': None, 'configured_languages': None,
              'engine': None, 'models': [], 'model_directory_CAS': False,
              'fd_cleanup_complete': False, 'document_IO': False, 'model_initialization': False}
    root = None
    cleanup_ok = True
    try:
        # Exactly these two normal worker configuration getters; no os.environ copy/iteration.
        directory = os.environ.get('DOCUMENT_TESSDATA', '')
        languages = os.environ.get('DOCUMENT_OCR_LANG', 'eng+lit')
        if (type(directory) is not str or len(directory) > 4096 or directory != directory.strip()
                or not directory or any(ord(c) < 32 or ord(c) > 126 for c in directory)):
            raise _DependencyHold('CONFIGURED_PATH_MISSING_OR_INVALID')
        if type(languages) is not str or re.fullmatch(r'[a-z][a-z0-9_]{0,31}(?:\+[a-z][a-z0-9_]{0,31}){0,7}', languages) is None:
            raise _DependencyHold('CONFIGURED_LANGUAGE_INVALID')
        # Validate scope before any engine/model filesystem access.
        if re.fullmatch(r'/srv/assessor/(?:test-releases|preparation-releases)/[A-Za-z0-9][A-Za-z0-9._-]{0,127}/tessdata', directory) is None:
            raise _DependencyHold('CONFIGURED_PATH_OUTSIDE_PUBLIC_RELEASE_ROOT')
        result['configured_public_path'] = directory
        result['configured_languages'] = languages
        # Normal opt-in API metadata retains its two-language scope. Only the
        # fixed internal W10 preflight selects the reviewed three-language profile.
        if type(working_text_profile) is not bool or languages != ('eng+lit+rus' if working_text_profile else 'eng+lit'):
            raise _DependencyHold('CONFIGURED_LANGUAGE_PROFILE_UNREVIEWED')
        if sys.platform != 'linux' or any(not hasattr(os, flag) for flag in ('O_DIRECTORY', 'O_NOFOLLOW', 'O_CLOEXEC', 'O_NONBLOCK')):
            raise _DependencyHold('PLATFORM_UNSUPPORTED')
        root = _dependency_root(directory)
        root_before = _dependency_identity(os.fstat(root))
        result['engine'] = _dependency_engine_metadata()
        result['models'] = [_dependency_model(root, language) for language in (('eng', 'lit', 'rus') if working_text_profile else ('eng', 'lit'))]
        recheck = _dependency_root(directory)
        try:
            if _dependency_identity(os.fstat(root)) != root_before or _dependency_identity(os.fstat(recheck)) != root_before:
                raise _DependencyHold('MODEL_DIRECTORY_CURRENT_CAS_HOLD')
        finally:
            _dependency_close(recheck)
        result['model_directory_CAS'] = True
        if not all(item['reference_match'] is True for item in result['models']):
            raise _DependencyHold('DOCUMENTED_MODEL_REFERENCE_DIFFERS')
        result.update(status='MATCHES_DOCUMENTED_DEPENDENCIES_METADATA_ONLY', reason='DOCUMENTED_REFERENCE_MATCH')
    except _DependencyHold as exc:
        if str(exc) == 'FD_CLEANUP_UNPROVEN':
            cleanup_ok = False
        result.update(status='HOLD', reason=str(exc))
    except (FileNotFoundError, NotADirectoryError):
        result.update(status='HOLD', reason='EXACT_CONFIGURED_MODEL_PATH_UNAVAILABLE')
    except PermissionError:
        result.update(status='HOLD', reason='EXACT_CONFIGURED_MODEL_ACCESS_DENIED')
    except Exception:
        result.update(status='HOLD', reason='DEPENDENCY_METADATA_UNAVAILABLE')
    finally:
        if root is not None:
            try:
                _dependency_close(root)
            except _DependencyHold:
                cleanup_ok = False
                result.update(status='HOLD', reason='FD_CLEANUP_UNPROVEN')
        result['fd_cleanup_complete'] = cleanup_ok
    return result


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in {"--dependency-metadata", "--working-text-profile-metadata"}:
        if len(sys.argv) != 2:
            raise SystemExit(2)
        sys.stdout.buffer.write(json.dumps(ocr_dependency_metadata(working_text_profile=sys.argv[1] == "--working-text-profile-metadata"), ensure_ascii=True, allow_nan=False).encode("ascii"))
        raise SystemExit(0)

    logging.disable(logging.CRITICAL)
    os.environ["OMP_THREAD_LIMIT"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    try:
        if sys.flags.isolated:
            _limit_memory = _isolated_pdf_worker()._limit_memory
        else:
            from pdf_text_worker import _limit_memory
        job = _limit_memory(512 * 1024 * 1024)
        data = sys.stdin.buffer.read(25 * 1024 * 1024 + 1)
        if len(data) > 25 * 1024 * 1024:
            raise ValueError("input_limit")
        result = extract(data, sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
        if len(result["text"]) > MAX_TEXT or len(result["locations"]) > 20_000:
            result = fail("document_text_limit", "Viršyta dokumento teksto riba.")
    except (ImportError, FileNotFoundError):
        result = fail("document_dependency_missing", "Nuskaitymo priemonė neįdiegta; dokumentas paliktas peržiūrai.")
    except Exception:
        result = fail("document_invalid", "Dokumentas nepalaikomas, sugadintas, užšifruotas arba viršijo saugias ribas.")
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=True).encode("ascii"))
