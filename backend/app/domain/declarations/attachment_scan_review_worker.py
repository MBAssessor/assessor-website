"""Bounded scan-only raster review worker. No storage, network or approval."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys

MAX_SOURCE_BYTES = 15 * 1024 * 1024
MAX_JSON = 22 * 1024 * 1024
MAX_OUTPUT_BYTES = 2_500_000
MAX_PIXELS = 32_000_000
PROFILE = 'scan_review_132dpi_jpeg80_444_v2'
DPI = 132


class ReviewBlocked(ValueError):
    pass


def _scan_only(reader):
    from pypdf.generic import ContentStream
    total = 0
    dimensions = []
    for page in reader.pages:
        boxes = [list(getattr(page, k)) for k in ('mediabox', 'cropbox', 'trimbox', 'bleedbox', 'artbox')]
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        if (page.rotation != 0 or page.get('/UserUnit', 1) != 1 or page.mediabox.left != 0 or page.mediabox.bottom != 0
                or width <= 0 or height <= 0 or width > 1800 or height > 1800 or any(b != boxes[0] for b in boxes)):
            raise ReviewBlocked('scan_review_geometry_unsupported')
        # Avoid rasterizing searchable/digital text or losing mixed vector content.
        if (page.extract_text() or '').strip():
            raise ReviewBlocked('scan_review_text_layer_present')
        resources = page.get('/Resources', {}).get_object()
        xobjects = resources.get('/XObject', {}).get_object() if '/XObject' in resources else {}
        if not xobjects or any(obj.get_object().get('/Subtype') != '/Image' for obj in xobjects.values()):
            raise ReviewBlocked('scan_review_not_image_only')
        operations = ContentStream(page.get_contents(), reader).operations
        if not operations or any(op not in (b'q', b'Q', b'cm', b'Do') for _, op in operations):
            raise ReviewBlocked('scan_review_not_image_only')
        if any(op == b'Do' and (len(args) != 1 or args[0] not in xobjects) for args, op in operations):
            raise ReviewBlocked('scan_review_not_image_only')
        total += int(width * DPI / 72 + 1) * int(height * DPI / 72 + 1)
        if total > MAX_PIXELS:
            raise ReviewBlocked('scan_review_pixel_budget')
        dimensions.append((width, height))
    return dimensions


def prepare(data, source_sha256, *, allow_oversize=False):
    from PIL import Image, ImageChops, ImageStat
    import pypdfium2 as pdfium
    from pypdf import PdfReader, PdfWriter
    from app.domain.declarations.attachment_derivative_worker import _reader, UnsafePdf
    if type(data) is not bytes or not 0 < len(data) <= MAX_SOURCE_BYTES or hashlib.sha256(data).hexdigest() != source_sha256:
        raise ReviewBlocked('source_invalid')
    try:
        source = _reader(data)  # Retain the existing signature/active-object rejection.
    except UnsafePdf as exc:
        raise ReviewBlocked(str(exc)) from exc
    dimensions = _scan_only(source)
    original = pdfium.PdfDocument(data)
    images = []
    try:
        for i in range(len(dimensions)):
            page = original[i]
            try:
                bitmap = page.render(scale=DPI / 72)
                try:
                    images.append(bitmap.to_pil().convert('RGB').copy())
                finally:
                    bitmap.close()
            finally:
                page.close()
        temporary = io.BytesIO()
        images[0].save(temporary, format='PDF', save_all=True, append_images=images[1:], resolution=DPI, quality=80,
                       subsampling=0, optimize=True, creationDate='', modDate='')
        writer = PdfWriter()
        rendered_pdf = PdfReader(io.BytesIO(temporary.getvalue()), strict=True)
        for i, page in enumerate(rendered_pdf.pages):
            page.scale_to(*dimensions[i])
            writer.add_page(page)
        output_stream = io.BytesIO(); writer.write(output_stream); output = output_stream.getvalue()
        limit = MAX_SOURCE_BYTES if allow_oversize else MAX_OUTPUT_BYTES
        if not 0 < len(output) <= limit or len(output) >= len(data):
            raise ReviewBlocked('scan_review_no_acceptable_size_benefit')
        # Validate resulting structure again; never remove a signature to satisfy this.
        checked = _reader(output)
        if len(checked.pages) != len(source.pages):
            raise ReviewBlocked('scan_review_page_count_changed')
        copied = pdfium.PdfDocument(output)
        measurements = []
        try:
            for i, expected in enumerate(images):
                page = copied[i]
                try:
                    bitmap = page.render(scale=DPI / 72)
                    try:
                        actual = bitmap.to_pil().convert('RGB')
                        if actual.size != expected.size:
                            raise ReviewBlocked('scan_review_render_geometry_changed')
                        difference = ImageChops.difference(expected, actual)
                        try:
                            rms = max(ImageStat.Stat(difference).rms)
                        finally:
                            difference.close()
                        if rms > 12:
                            raise ReviewBlocked('scan_review_pixel_difference_too_large')
                        measurements.append({'page': i + 1, 'pixel_size': list(expected.size), 'max_channel_rms': round(rms, 5)})
                    finally:
                        actual.close(); bitmap.close()
                finally:
                    page.close()
        finally:
            copied.close()
        manifest = {'contract_version': 1, 'profile_id': PROFILE, 'source_sha256': source_sha256,
                    'output_sha256': hashlib.sha256(output).hexdigest(), 'source_size': len(data), 'output_size': len(output),
                    'page_map': [{'source_page': p, 'output_page': p} for p in range(1, len(images) + 1)],
                    'parameters': {'dpi': DPI, 'jpeg_quality': 80, 'color': 'RGB', 'chroma_subsampling':'4:4:4',
                                   'optimize':True, 'page_splitting': False},
                    'quality': {'metrics_pass': True, 'exact_pixels_match': False, 'geometry_preserved': True,
                                'max_channel_rms_limit': 12, 'pages': measurements,
                                'scope': 'technical_metrics_NOT_legibility_or_business_approval'},
                    'visual_review_required': True, 'approved': False, 'antivirus_status': 'pending',
                    'can_send': False, 'source_modified': False}
        return {'state': 'candidate', 'data': base64.b64encode(output).decode('ascii'), 'manifest': manifest}
    finally:
        for image in images: image.close()
        original.close()


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from app.domain.drafts.pdf_text_worker import _limit_memory
    job = _limit_memory(512 * 1024 * 1024)
    if sys.platform != 'win32':
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (40, 40))
    raw = sys.stdin.buffer.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON: raise ReviewBlocked('request_size_limit')
    request = json.loads(raw)
    if type(request) is not dict or set(request) != {'data', 'source_sha256', 'profile_id'} or request['profile_id'] != PROFILE:
        raise ReviewBlocked('scan_review_request_invalid')
    return prepare(base64.b64decode(request['data'], validate=True), request['source_sha256'])


if __name__ == '__main__':
    try:
        result = main()
    except ReviewBlocked as exc:
        result = {'state': 'blocked', 'reason': str(exc), 'can_send': False}
    except Exception:
        result = {'state': 'blocked', 'reason': 'scan_review_processing_failed', 'can_send': False}
    encoded = json.dumps(result, separators=(',', ':')).encode('ascii')
    if len(encoded) > MAX_JSON:
        encoded = b'{"state":"blocked","reason":"output_json_limit","can_send":false}'
    sys.stdout.buffer.write(encoded)
