"""General document byte bound; shared trusted CLI scan implementation."""
from app.services.em_archive_scanner import ClamscanScanner


MAX_DOCUMENT_BYTES = 25 * 1024 * 1024


class DocumentClamscanScanner(ClamscanScanner):
    def _valid_input(self, data: bytes) -> bool:
        # Antivirus receives bytes before any Office/image/PDF parser. This
        # does not certify their format or bypass the upload extension policy.
        return isinstance(data, bytes) and 0 < len(data) <= MAX_DOCUMENT_BYTES
