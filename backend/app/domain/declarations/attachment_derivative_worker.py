"""Disposable stdin/stdout-only lossless PDF-copy worker; no application settings.

Not a general execution endpoint. No file persistence, external tools, network,
JavaScript, OCR, lossy image changes or cryptographic signature assertions.
"""
import base64
import hashlib
import io
import json
import logging
import math
from pathlib import Path
import sys

MAX_BYTES = 15 * 1024 * 1024
MAX_JSON = 20 * 1024 * 1024
_FORBIDDEN = {"/Sig", "/ByteRange", "/Perms", "/DocMDP", "/XFA", "/AcroForm",
              "/JavaScript", "/JS", "/Launch", "/OpenAction", "/AA", "/EmbeddedFiles",
              "/EmbeddedFile", "/Filespec", "/EF", "/RichMedia", "/Annots", "/Action",
              "/URI", "/GoToR", "/GoToE", "/SubmitForm", "/ImportData", "/Rendition", "/Movie", "/Sound",
              "/FFilter", "/FDecodeParms"}


class UnsafePdf(ValueError):
    pass


def _scan(reader):
    """Scan reachable objects AND xref/orphan objects; uncertainty blocks output."""
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject, StreamObject
    seen, visited, count = set(), set(), 0
    pending = [(reader.trailer, 0)]
    for generation, objects in reader.xref.items():
        for number in objects:
            if number:
                pending.append((IndirectObject(number, generation, reader), 0))
    for number in reader.xref_objStm:
        pending.append((IndirectObject(number, 0, reader), 0))
    while pending:
        item, depth = pending.pop()
        count += 1
        if count > 100_000 or depth > 80:
            raise UnsafePdf("object_scan_limit")
        if isinstance(item, IndirectObject):
            key = (item.idnum, item.generation)
            if key in seen:
                continue
            seen.add(key)
            item = item.get_object()
            if item is None:
                raise UnsafePdf("object_scan_uncertain")
        if isinstance(item, NameObject) and str(item) in _FORBIDDEN:
            raise UnsafePdf("signed_or_active_or_unsafe_pdf")
        if isinstance(item, (DictionaryObject, ArrayObject)):
            if id(item) in visited:
                continue
            visited.add(id(item))
        if isinstance(item, DictionaryObject):
            if isinstance(item, StreamObject) and "/F" in item:
                raise UnsafePdf("external_file_stream")
            for key, value in item.items():
                if str(key) == '/OpenAction':
                    # Only a direct initial-view destination, never an action
                    # dictionary, named destination, JS or remote file action.
                    if (not isinstance(value, ArrayObject) or len(value) != 2
                            or not isinstance(value[0], IndirectObject)
                            or not isinstance(value[1], NameObject) or str(value[1]) not in {'/Fit', '/FitB'}
                            or not any(page.indirect_reference == value[0] for page in reader.pages)):
                        raise UnsafePdf('signed_or_active_or_unsafe_pdf')
                    continue
                if str(key) in _FORBIDDEN:
                    raise UnsafePdf("signed_or_active_or_unsafe_pdf")
                pending.append((value, depth + 1))
        elif isinstance(item, ArrayObject):
            pending.extend((value, depth + 1) for value in item)


def _reader(data):
    import pypdf
    from pypdf import PdfReader
    if pypdf.__version__ != "6.21.1":
        raise UnsafePdf("pdf_dependency_version")
    class Warnings(logging.Handler):
        seen = False

        def emit(self, record):
            self.seen = True

    logger = logging.getLogger("pypdf")
    warnings = Warnings(logging.WARNING)
    prior_level, prior_propagate = logger.level, logger.propagate
    logger.setLevel(logging.WARNING)
    logger.propagate = False
    logger.addHandler(warnings)
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise UnsafePdf("encrypted_pdf")
        if not 1 <= len(reader.pages) <= 20:
            raise UnsafePdf("page_count_limit")
        _scan(reader)
        if warnings.seen:
            raise UnsafePdf("pdf_parser_warning_uncertain")
        return reader
    except UnsafePdf:
        raise
    except Exception as exc:
        raise UnsafePdf("pdf_structure_invalid_or_uncertain") from exc
    finally:
        logger.removeHandler(warnings)
        logger.setLevel(prior_level)
        logger.propagate = prior_propagate


def _make_subset(reader, pages, *, optimize=False):
    from pypdf import PdfWriter
    writer = PdfWriter()
    for number in pages:
        writer.add_page(reader.pages[number - 1])
    if optimize:
        for page in writer.pages:
            page.compress_content_streams(level=6)
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    stream = io.BytesIO()
    writer.write(stream)
    data = stream.getvalue()
    if not 0 < len(data) <= MAX_BYTES:
        raise UnsafePdf("output_size_limit")
    return data


def _geometry(page):
    return {"boxes": {key: [str(value) for value in getattr(page, key)]
                      for key in ("mediabox", "cropbox", "trimbox", "bleedbox", "artbox")},
            "rotation": page.rotation,
            "user_unit": str(page.get("/UserUnit", 1)),
            "text": page.extract_text() or ""}


def _quality(source, output, pages):
    import pypdfium2 as pdfium
    if pdfium.PYPDFIUM_INFO.version != "5.14.0":
        raise UnsafePdf("render_dependency_version")
    before, after = _reader(source), _reader(output)
    if len(after.pages) != len(pages):
        raise UnsafePdf("output_page_count_mismatch")
    original_pdf, copied_pdf = pdfium.PdfDocument(source), pdfium.PdfDocument(output)
    matches, total = [], 0
    try:
        for out_index, number in enumerate(pages):
            if _geometry(before.pages[number - 1]) != _geometry(after.pages[out_index]):
                raise UnsafePdf("page_geometry_or_text_mismatch")
            a, b = original_pdf[number - 1], copied_pdf[out_index]
            try:
                width, height = a.get_size()
                if not all(math.isfinite(v) and v > 0 for v in (width, height)):
                    raise UnsafePdf("page_geometry_invalid")
                pixels = math.ceil(width * 2) * math.ceil(height * 2)
                total += pixels
                if pixels > 12_000_000 or total > 60_000_000:
                    raise UnsafePdf("render_pixel_limit")
                rendered = []
                for page in (a, b):
                    bitmap = page.render(scale=2, rev_byteorder=False)
                    try:
                        rendered.append((bitmap.width, bitmap.height, bitmap.stride,
                                         hashlib.sha256(bytes(bitmap.buffer)).hexdigest()))
                    finally:
                        bitmap.close()
                if rendered[0] != rendered[1]:
                    raise UnsafePdf("page_pixel_mismatch")
                matches.append({"source_page": number, "output_page": out_index + 1,
                                "pixel_sha256": rendered[0][3], "width": rendered[0][0], "height": rendered[0][1]})
            finally:
                a.close()
                b.close()
    finally:
        original_pdf.close()
        copied_pdf.close()
    return {"all_selected_pages_match": True, "render_dpi": 144, "rendered_pixels": total,
            "geometry_rotation_text_match": True, "pages": matches,
            "scope": "selected_page_comparison_not_business_or_signature_validation"}


def prepare(data, source_sha256, pages):
    if (type(data) is not bytes or not 0 < len(data) <= MAX_BYTES or
            type(source_sha256) is not str or hashlib.sha256(data).hexdigest() != source_sha256):
        raise UnsafePdf("source_invalid")
    if (type(pages) is not list or not 1 <= len(pages) <= 20 or
            any(type(p) is not int or not 1 <= p <= 20 for p in pages) or pages != sorted(set(pages))):
        raise UnsafePdf("pages_invalid")
    source = _reader(data)
    if pages[-1] > len(source.pages):
        raise UnsafePdf("pages_out_of_range")
    whole = pages == list(range(1, len(source.pages) + 1))
    baseline = data if whole else _make_subset(source, pages)
    optimized = _make_subset(source, pages, optimize=True)
    output = optimized if len(optimized) < len(baseline) else baseline
    representation = ("optimized_copy" if output is optimized else
                      "unchanged_original" if whole else "subset_copy")
    quality = _quality(data, output, pages)
    manifest = {"contract_version": 1, "source_sha256": source_sha256,
                "output_sha256": hashlib.sha256(output).hexdigest(), "source_size": len(data),
                "output_size": len(output), "representation": representation,
                "page_map": [{"source_page": p, "output_page": i} for i, p in enumerate(pages, 1)],
                "parameters": {"lossless_only": True, "content_compression_level": 6,
                               "image_resampling": False, "render_dpi": 144},
                "signature": {"structural_result": "noSigDetected", "cryptographically_validated": False},
                "quality": quality, "warnings": [] if output is optimized else ["no_size_benefit"],
                "antivirus_status": "pending", "can_send": False,
                "customs_format": "unknown", "feature_auto_run": False}
    return {"state": "candidate", "data": base64.b64encode(output).decode("ascii"), "manifest": manifest}


def main():
    # Only the bounded stdlib/bootstrap module is imported before the limit.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from app.domain.drafts.pdf_text_worker import _limit_memory
    job = _limit_memory(512 * 1024 * 1024)
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (40, 40))
    raw = sys.stdin.buffer.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON:
        raise UnsafePdf("request_size_limit")
    request = json.loads(raw)
    if type(request) is not dict or set(request) != {"data", "source_sha256", "pages"}:
        raise UnsafePdf("request_invalid")
    data = base64.b64decode(request["data"], validate=True)
    return prepare(data, request["source_sha256"], request["pages"])


if __name__ == "__main__":
    try:
        result = main()
    except UnsafePdf as exc:
        result = {"state": "blocked", "reason": str(exc), "can_send": False}
    except Exception:
        result = {"state": "blocked", "reason": "pdf_processing_failed", "can_send": False}
    encoded = json.dumps(result, separators=(",", ":")).encode("ascii")
    if len(encoded) > MAX_JSON:
        encoded = b'{"state":"blocked","reason":"output_json_limit","can_send":false}'
    sys.stdout.buffer.write(encoded)
