"""ClamD INSTREAM over a private local socket; every uncertain result blocks."""
from dataclasses import dataclass
from datetime import datetime, timezone
import os
import socket
import struct
import time


@dataclass(frozen=True)
class ScanVerdict:
    status: str
    version: str = ""
    error: str | None = None


class UnavailableScanner:
    def scan(self, data: bytes) -> ScanVerdict:
        return ScanVerdict("FAILED", error="scanner_unavailable")


class ClamdScanner:
    def __init__(self, *, unix_socket: str | None = None, port: int = 3310, timeout: float = 20, max_age_days: int = 7):
        self.unix_socket = unix_socket
        self.port = port
        self.timeout = min(max(timeout, 1), 30)
        self.max_age_days = min(max(max_age_days, 1), 7)

    def _connect(self):
        if self.unix_socket:
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.settimeout(self.timeout)
            connection.connect(self.unix_socket)
            return connection
        # Never send client bytes to a configurable external address.
        return socket.create_connection(("127.0.0.1", self.port), self.timeout)

    @staticmethod
    def _response(connection, deadline):
        result = bytearray()
        while len(result) < 4096:
            connection.settimeout(max(0.001, deadline - time.monotonic()))
            chunk = connection.recv(4096 - len(result))
            if not chunk:
                break
            result.extend(chunk)
            if b"\0" in result:
                return bytes(result).split(b"\0", 1)[0].decode("ascii", errors="strict")
        raise ValueError("scanner_protocol_error")

    def scan(self, data: bytes) -> ScanVerdict:
        deadline = time.monotonic() + self.timeout
        try:
            with self._connect() as connection:
                connection.sendall(b"zVERSION\0")
                version = self._response(connection, deadline)
            parts = version.split("/", 2)
            if len(parts) != 3 or not parts[0].startswith("ClamAV ") or not parts[1].isdigit():
                return ScanVerdict("FAILED", error="scanner_database_unknown")
            signature_date = datetime.strptime(parts[2], "%a %b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - signature_date).total_seconds()
            if not -86400 < age < self.max_age_days * 86400:
                return ScanVerdict("FAILED", error="scanner_database_stale")
            with self._connect() as connection:
                connection.sendall(b"zINSTREAM\0")
                for offset in range(0, len(data), 64 * 1024):
                    connection.settimeout(max(0.001, deadline - time.monotonic()))
                    chunk = data[offset:offset + 64 * 1024]
                    connection.sendall(struct.pack("!I", len(chunk)) + chunk)
                connection.sendall(struct.pack("!I", 0))
                result = self._response(connection, deadline)
            if result == "stream: OK":
                return ScanVerdict("CLEAN", version=version[:255])
            if result.startswith("stream: ") and result.endswith(" FOUND"):
                return ScanVerdict("INFECTED", version=version[:255], error="malware_detected")
            return ScanVerdict("FAILED", version=version[:255], error="scanner_incomplete")
        except (OSError, ValueError, UnicodeError):
            return ScanVerdict("FAILED", error="scanner_unavailable")


def configured_clamd_scanner():
    return ClamdScanner(unix_socket=os.getenv("DOCUMENT_CLAMD_SOCKET") or None,
                        port=int(os.getenv("DOCUMENT_CLAMD_PORT", "3310")))


def configured_scanner():
    """Retain ClamD by default; CLI scanning requires explicit configuration."""
    selected = os.getenv("DOCUMENT_SCANNER", "clamd")
    if selected == "clamd":
        return configured_clamd_scanner()
    database = os.getenv("DOCUMENT_CLAM_DATABASE", "")
    if selected != "clamscan" or not database:
        return UnavailableScanner()
    # Lazy loading avoids the archive adapter's ScanVerdict import cycle.
    from app.services.document_clamscan import DocumentClamscanScanner
    try:
        return DocumentClamscanScanner(executable="/usr/bin/clamscan", database_dir=database)
    except (TypeError, ValueError):
        return UnavailableScanner()
