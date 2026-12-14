"""Opt-in, local clamscan adapter for archived XML/PDF bytes.

The configured executable and database are operator-trusted. Ownership checks
exclude other users, not a compromised root/service account. Metadata snapshots
detect concurrent database replacement; this adapter never updates signatures.
"""
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import re
import stat
import subprocess
from threading import BoundedSemaphore
import time

from app.services.document_scanner import ScanVerdict, configured_clamd_scanner as configured_clamd


MAX_BYTES = 8 * 1024 * 1024
# Shared across all adapter instances in this application process.
_SCAN_SLOTS = BoundedSemaphore(2)


class UnavailableScanner:
    def scan(self, data: bytes) -> ScanVerdict:
        return ScanVerdict("FAILED", error="scanner_unavailable")


class ClamscanScanner:
    def __init__(self, *, executable: str, database_dir: str, timeout: float = 45):
        self.executable = Path(executable)
        self.database_dir = Path(database_dir)
        if not self.executable.is_absolute() or not self.database_dir.is_absolute():
            raise ValueError("scanner_paths_must_be_absolute")
        if ".." in self.executable.parts or ".." in self.database_dir.parts:
            raise ValueError("scanner_paths_must_be_canonical")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("scanner_timeout_invalid")
        self.timeout = min(float(timeout), 45.0)

    @staticmethod
    def _inspect(path, *, directory=False, private=False, ancestor=False):
        metadata = path.lstat()
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        if not expected(metadata.st_mode) or metadata.st_uid not in (0, os.geteuid()):
            raise ValueError("scanner_path_untrusted")
        # A root-owned sticky ancestor (/tmp) cannot replace our private child.
        sticky_root = ancestor and metadata.st_uid == 0 and metadata.st_mode & stat.S_ISVTX
        if metadata.st_mode & 0o022 and not sticky_root:
            raise ValueError("scanner_path_writable")
        if private and metadata.st_mode & 0o077:
            raise ValueError("scanner_database_not_private")
        return (str(path), metadata.st_dev, metadata.st_ino, metadata.st_mode,
                metadata.st_uid, metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns)

    def _path_snapshot(self):
        if os.name != "posix":
            raise ValueError("scanner_platform_unavailable")
        result = []
        for path in (self.executable, self.database_dir):
            for parent in reversed(path.parents):
                result.append(self._inspect(parent, directory=True, ancestor=True))
        result.append(self._inspect(self.executable))
        if not os.access(self.executable, os.X_OK):
            raise ValueError("scanner_executable_unavailable")
        result.append(self._inspect(self.database_dir, directory=True, private=True))
        entries = sorted(self.database_dir.iterdir())
        if not entries:
            raise ValueError("scanner_database_unknown")
        # The private database directory contains regular files only. In
        # particular, signature files cannot redirect outside it through links.
        result.extend(self._inspect(entry) for entry in entries)
        return tuple(result)

    def _run(self, arguments, data, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired("clamscan", self.timeout)
        return subprocess.run(
            [str(self.executable), *arguments], input=data, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, shell=False, check=False, timeout=remaining,
            env={"LC_ALL": "C", "LANG": "C", "TZ": "UTC"},
        )

    def scan(self, data: bytes) -> ScanVerdict:
        if not _SCAN_SLOTS.acquire(blocking=False):
            return ScanVerdict("FAILED", error="scanner_busy")
        try:
            return self._scan(data)
        finally:
            _SCAN_SLOTS.release()

    def _valid_input(self, data: bytes) -> bool:
        if not isinstance(data, bytes) or not data or len(data) > MAX_BYTES:
            return False
        if not data.startswith(b"%PDF-"):
            try:
                if not data.decode("utf-8-sig", errors="strict").lstrip().startswith("<"):
                    return False
            except UnicodeError:
                return False
        return True

    def _scan(self, data: bytes) -> ScanVerdict:
        if not self._valid_input(data):
            return ScanVerdict("FAILED", error="scanner_input_invalid")
        deadline = time.monotonic() + self.timeout
        version = ""
        try:
            snapshot = self._path_snapshot()
            database = "--database=" + str(self.database_dir)
            probe = self._run(["--version", database], b"", deadline)
            if probe.returncode != 0 or probe.stderr or len(probe.stdout) > 512:
                return ScanVerdict("FAILED", error="scanner_database_unknown")
            version = probe.stdout.decode("ascii", errors="strict").rstrip("\r\n")
            if not re.fullmatch(r"ClamAV \d+(?:\.\d+){1,3}(?:-[A-Za-z0-9.]+)?/\d+/[^\r\n]+", version):
                return ScanVerdict("FAILED", error="scanner_database_unknown")
            signature_date = datetime.strptime(version.split("/", 2)[2], "%a %b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - signature_date).total_seconds()
            if not -86400 < age < 7 * 86400:
                return ScanVerdict("FAILED", error="scanner_database_stale")
            if self._path_snapshot() != snapshot:
                return ScanVerdict("FAILED", error="scanner_database_changed")
            result = self._run([
                database, "--stdout", "--no-summary", "--alert-encrypted=yes",
                "--alert-exceeds-max=yes", "--max-filesize=32M", "--max-scansize=64M",
                "--max-recursion=10", "--max-files=1000", "-",
            ], data, deadline)
            if self._path_snapshot() != snapshot:
                return ScanVerdict("FAILED", error="scanner_database_changed")
            if result.stderr or len(result.stdout) > 4096:
                return ScanVerdict("FAILED", version=version[:255], error="scanner_incomplete")
            output = result.stdout.decode("ascii", errors="strict")
            if output.endswith("\r\n"):
                output = output[:-2]
            elif output.endswith("\n"):
                output = output[:-1]
            if result.returncode == 0 and output == "stdin: OK":
                return ScanVerdict("CLEAN", version=version[:255])
            if result.returncode == 1 and re.fullmatch(r"stdin: [!-~][ -~]{0,255} FOUND", output):
                return ScanVerdict("INFECTED", version=version[:255], error="malware_detected")
            return ScanVerdict("FAILED", version=version[:255], error="scanner_incomplete")
        except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
            return ScanVerdict("FAILED", error="scanner_unavailable")


def configured_scanner():
    """Archive scanning is unavailable until an operator explicitly selects it."""
    selected = os.getenv("EM_ARCHIVE_SCANNER", "")
    if selected == "clamd":
        try:
            return configured_clamd()
        except (TypeError, ValueError):
            return UnavailableScanner()
    database = os.getenv("EM_ARCHIVE_CLAM_DATABASE", "")
    if selected != "clamscan" or not database:
        return UnavailableScanner()
    try:
        return ClamscanScanner(executable="/usr/bin/clamscan", database_dir=database)
    except (TypeError, ValueError):
        return UnavailableScanner()
