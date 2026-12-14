"""Isolated, optional PDF-to-PNG worker. Only verified PDF bytes enter stdin.

No app imports, storage paths, forms environment, document actions or JS calls.
The parent owns authorization, source verification, timeout and audit.
"""
import base64
import hashlib
import io
import json
import math
import sys

MAX_PDF = 8 * 1024 * 1024
MAX_PNG = 4 * 1024 * 1024
MAX_PAGES = 200
MAX_DIMENSION = 4096
MAX_PIXELS = 8_000_000


class Rejected(Exception):
    def __init__(self, status, detail):
        self.status, self.detail = status, detail


class BoundedPNG(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_PNG:
            raise Rejected(413, "pdf_page_image_size_limit")
        return super().write(data)


def limits():
    if sys.platform.startswith("linux"):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (384 * 1024 * 1024, 384 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def render(data, number):
    try:
        import pypdfium2 as pdfium
        from pypdfium2 import raw
        from pypdfium2.version import PYPDFIUM_INFO
        import PIL.Image  # noqa: F401 - bitmap.to_pil() requires this optional package.
    except (ImportError, OSError):
        raise Rejected(503, "pdf_renderer_unavailable") from None
    if str(PYPDFIUM_INFO) != "5.14.0":
        raise Rejected(503, "pdf_renderer_version_unavailable")
    if not 1 <= number <= MAX_PAGES or not data.startswith(b"%PDF-"):
        raise Rejected(415, "pdf_original_invalid")
    try:
        document = pdfium.PdfDocument(data)
    except Exception:
        raise Rejected(415, "pdf_original_invalid_or_encrypted") from None
    try:
        if raw.FPDF_GetSecurityHandlerRevision(document.raw) != -1:
            raise Rejected(415, "pdf_encrypted_unsupported")
        count = len(document)
        if count > MAX_PAGES:
            raise Rejected(413, "pdf_page_count_limit")
        if not count or number > count:
            raise Rejected(404, "pdf_page_not_found")
        page = document[number - 1]
        try:
            width, height = page.get_size()
            if not all(math.isfinite(d) and d > 0 for d in (width, height)):
                raise Rejected(415, "pdf_page_dimensions_invalid")
            scale = 1.5
            pixels = [math.ceil(d * scale) for d in (width, height)]
            if max(pixels) > MAX_DIMENSION or pixels[0] * pixels[1] > MAX_PIXELS:
                raise Rejected(413, "pdf_page_dimensions_limit")
            # Do not initialize forms or invoke document/page actions. Suppress
            # form widgets and annotations in this static normal-page bitmap.
            bitmap = page.render(scale=scale, may_draw_forms=False, draw_annots=False)
            try:
                image = bitmap.to_pil()
                try:
                    output = BoundedPNG()
                    image.save(output, format="PNG")
                    png = output.getvalue()
                finally:
                    image.close()
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        document.close()
    return dict(page_number=number, page_count=count, image_sha256=hashlib.sha256(png).hexdigest(), image_base64=base64.b64encode(png).decode("ascii"))


def main():
    try:
        limits()
        number = int(sys.argv[1])
        data = sys.stdin.buffer.read(MAX_PDF + 1)
        if len(data) > MAX_PDF:
            raise Rejected(413, "pdf_original_size_limit")
        result = render(data, number)
    except Rejected as error:
        result = dict(status=error.status, detail=error.detail)
    except MemoryError:
        result = dict(status=413, detail="pdf_render_memory_limit")
    except Exception:
        result = dict(status=415, detail="pdf_render_failed")
    sys.stdout.write(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
