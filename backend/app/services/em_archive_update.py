"""Bounded, opt-in signature maintenance. No application rows are modified.

The existing scheduler invokes this once, never as a new daemon. Only official
signed CVD files are accepted; incremental CLD archives are intentionally disabled.
The scanner's before/after snapshots fail closed during file publication.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import errno
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
import uuid

from sqlalchemy import text

from app.services.em_archive_scanner import ClamscanScanner

DATABASES = ("main.cvd", "daily.cvd", "bytecode.cvd")
LOCK_ID = 726513029819954


class UpdateError(RuntimeError):
    pass


def _trusted(path, *, directory=False, private=False):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise UpdateError("update_path_not_absolute")
    if any(character in str(path) for character in ('"', '\n', '\r', '\\')):
        raise UpdateError("update_path_unsafe_configuration")
    for parent in reversed(path.parents):
        ClamscanScanner._inspect(parent, directory=True, ancestor=True)
    return ClamscanScanner._inspect(path, directory=directory, private=private)


def _digest(path):
    _trusted(path)
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _sync_dir(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _publication_metadata(path):
    """Keep the existing runtime access policy when replacing an inode."""
    details = path.stat(follow_symlinks=False)
    label = None
    if os.name == "posix":
        try:
            label = os.getxattr(path, "security.selinux", follow_symlinks=False)
        except OSError as exc:
            # Unlabelled/non-SELinux filesystems are supported, permission errors
            # are not evidence that the existing label may safely be discarded.
            if exc.errno not in (errno.ENODATA, errno.ENOTSUP):
                raise UpdateError("update_security_label_read_failed") from exc
    return (stat.S_IMODE(details.st_mode), details.st_uid, details.st_gid, label)


def _prepare_publication(path, metadata):
    mode, uid, gid, label = metadata
    details = path.stat(follow_symlinks=False)
    try:
        if os.name == "posix" and (details.st_uid, details.st_gid) != (uid, gid):
            os.chown(path, uid, gid, follow_symlinks=False)
        os.chmod(path, mode)
        if label is not None:
            os.setxattr(path, "security.selinux", label, follow_symlinks=False)
            if os.getxattr(path, "security.selinux", follow_symlinks=False) != label:
                raise UpdateError("update_security_label_verify_failed")
        actual = path.stat(follow_symlinks=False)
        if (stat.S_IMODE(actual.st_mode) != mode
                or (os.name == "posix" and (actual.st_uid, actual.st_gid) != (uid, gid))):
            raise UpdateError("update_publication_metadata_invalid")
    except OSError as exc:
        raise UpdateError("update_publication_metadata_failed") from exc


@contextmanager
def database_lock(connection):
    if connection.dialect.name != "postgresql":
        raise UpdateError("update_requires_postgresql")
    if not connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_ID}).scalar():
        raise UpdateError("update_lock_busy")
    try:
        yield
    finally:
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_ID})


class DatabaseUpdater:
    def __init__(self, database_dir, state_dir, *, timeout=300,
                 freshclam="/usr/bin/freshclam", sigtool="/usr/bin/sigtool",
                 clamscan="/usr/bin/clamscan"):
        self.database_dir = Path(database_dir)
        self.state_dir = Path(state_dir)
        if not math.isfinite(timeout) or timeout <= 0:
            raise UpdateError("update_timeout_invalid")
        self.timeout = min(float(timeout), 300)
        self.deadline = None
        self._generation = None
        self.freshclam, self.sigtool, self.clamscan = freshclam, sigtool, clamscan

    def _run(self, executable, arguments, data=b""):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise UpdateError("update_timeout")
        _trusted(Path(executable))
        try:
            result = subprocess.run([executable, *arguments], input=data,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=remaining, check=False, shell=False,
                                    env={"LC_ALL": "C", "LANG": "C", "TZ": "UTC"})
        except subprocess.TimeoutExpired as exc:
            raise UpdateError("update_timeout") from exc
        if len(result.stdout) > 65536 or len(result.stderr) > 65536:
            raise UpdateError("update_output_excessive")
        return result

    def _versions(self, directory):
        result = {}
        for name in DATABASES:
            path = directory / name
            _trusted(path)
            probe = self._run(self.sigtool, ["--info=" + str(path)])
            output = probe.stdout.decode("ascii", errors="strict")
            versions = re.findall(r"^Version: (\d+)$", output, flags=re.MULTILINE)
            if (probe.returncode != 0 or probe.stderr or len(versions) != 1
                    or output.splitlines().count("Verification OK.") != 1):
                raise UpdateError("update_signature_invalid")
            result[name] = int(versions[0])
        return result

    def _status(self, value):
        temporary = self.state_dir / ("status-" + uuid.uuid4().hex + ".json")
        with temporary.open("x", encoding="utf-8") as output:
            os.chmod(temporary, 0o600)
            json.dump(value, output, sort_keys=True)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, self.state_dir / "last-status.json")
        _sync_dir(self.state_dir)

    def run(self):
        if os.getenv("EM_ARCHIVE_UPDATE_ENABLED") != "true":
            return {"status": "DISABLED"}
        if os.name != "posix" or os.geteuid() == 0:
            raise UpdateError("update_requires_service_identity")
        self.deadline = time.monotonic() + self.timeout
        _trusted(self.database_dir, directory=True, private=True)
        _trusted(self.state_dir, directory=True, private=True)
        if (self.state_dir == self.database_dir or self.database_dir in self.state_dir.parents
                or self.state_dir in self.database_dir.parents
                or self.state_dir.stat().st_dev != self.database_dir.stat().st_dev):
            raise UpdateError("update_state_must_be_separate_same_filesystem")
        # Local flock also excludes another invocation after a dropped PG session.
        import fcntl
        lock_path = self.state_dir / "update.lock"
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            _trusted(lock_path, private=True)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise UpdateError("update_lock_busy") from exc
            try:
                result = self._update()
                self._status(result)
                return result
            except Exception as exc:
                # Never persist subprocess output, environment, or DB credentials.
                code = str(exc) if isinstance(exc, UpdateError) else "update_failed"
                self._status({"status": "FAILED", "error": code,
                              "checked_at": datetime.now(timezone.utc).isoformat()})
                raise
            finally:
                # Only our own expendable download/probe directories are removed.
                # Previous signature inodes and freshclam state remain retained.
                generation = self._generation
                if generation is not None:
                    if generation.parent != self.state_dir or not generation.name.startswith("generation-"):
                        raise UpdateError("update_cleanup_scope_invalid")
                    _trusted(generation, directory=True, private=True)
                    for name in ("candidate", "probe"):
                        child = generation / name
                        if child.exists() or child.is_symlink():
                            _trusted(child, directory=True, private=True)
                            shutil.rmtree(child)
        finally:
            os.close(descriptor)

    def _update(self):
        import pwd
        owner = pwd.getpwuid(os.geteuid()).pw_name
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*[$]?", owner):
            raise UpdateError("update_identity_invalid")
        if set(p.name for p in self.database_dir.iterdir()) != set(DATABASES):
            raise UpdateError("update_database_layout_unknown")
        before = {name: _digest(self.database_dir / name) for name in DATABASES}
        metadata = {name: _publication_metadata(self.database_dir / name) for name in DATABASES}
        previous_versions = self._versions(self.database_dir)
        generation = Path(tempfile.mkdtemp(prefix="generation-", dir=self.state_dir))
        self._generation = generation
        os.chmod(generation, 0o700)
        staging, backup = generation / "candidate", generation / "previous"
        staging.mkdir(mode=0o700)
        backup.mkdir(mode=0o700)
        for name in DATABASES:
            shutil.copyfile(self.database_dir / name, staging / name)
            os.chmod(staging / name, 0o600)
            # Retain previous immutable inode, without another full 3-file copy
            # every six hours. Atomic live replacement never alters this inode.
            os.link(self.database_dir / name, backup / name, follow_symlinks=False)
            with (backup / name).open("rb") as copied:
                os.fsync(copied.fileno())
        _sync_dir(backup)
        if {name: _digest(backup / name) for name in DATABASES} != before:
            raise UpdateError("update_source_changed")
        config = generation / "freshclam.conf"
        config.write_text(f'DatabaseDirectory "{staging}"\nDatabaseOwner {owner}\n'
                          'DatabaseMirror database.clamav.net\nChecks 4\n'
                          'ScriptedUpdates no\nBytecode yes\nTestDatabases yes\n'
                          'ConnectTimeout 15\nReceiveTimeout 60\nMaxAttempts 2\n', encoding="ascii")
        os.chmod(config, 0o600)
        # Freshclam persists CDN Retry-After/cooldown in this file. Carry it across
        # generations even after a failed download; never reset CDN throttling.
        cooldown = self.state_dir / "freshclam.dat"
        if cooldown.exists() or cooldown.is_symlink():
            _trusted(cooldown, private=True)
            shutil.copyfile(cooldown, staging / "freshclam.dat")
            os.chmod(staging / "freshclam.dat", 0o600)
        try:
            refresh = self._run(self.freshclam, ["--config-file=" + str(config), "--stdout"])
        finally:
            saved = staging / "freshclam.dat"
            if saved.exists() or saved.is_symlink():
                _trusted(saved)
                temporary = generation / "freshclam-state"
                shutil.copyfile(saved, temporary)
                os.chmod(temporary, 0o600)
                with temporary.open("rb") as output:
                    os.fsync(output.fileno())
                os.replace(temporary, cooldown)
                _sync_dir(self.state_dir)
        if refresh.returncode != 0:
            raise UpdateError("update_download_failed")
        current_versions = self._versions(staging)
        if any(current_versions[name] < previous_versions[name] for name in DATABASES):
            raise UpdateError("update_downgrade_refused")
        # Use exactly the runtime scanner's strict freshness and clean-result checks.
        scanner = ClamscanScanner(executable=self.clamscan, database_dir=str(staging),
                                  timeout=min(45, max(0.001, self.deadline - time.monotonic())))
        # Freshclam metadata must not enter the scanner directory.
        for entry in staging.iterdir():
            if entry.name not in DATABASES:
                _trusted(entry)
        probe_dir = generation / "probe"
        probe_dir.mkdir(mode=0o700)
        for name in DATABASES:
            os.link(staging / name, probe_dir / name, follow_symlinks=False)
        scanner.database_dir = probe_dir
        verdict = scanner.scan(b'<?xml version="1.0"?><SignatureUpdateProbe/>')
        if verdict.status != "CLEAN":
            raise UpdateError("update_candidate_scan_failed")
        candidate = {name: _digest(probe_dir / name) for name in DATABASES}
        if candidate != {name: _digest(staging / name) for name in DATABASES}:
            raise UpdateError("update_candidate_changed")
        if before != {name: _digest(self.database_dir / name) for name in DATABASES}:
            raise UpdateError("update_source_changed")
        if time.monotonic() >= self.deadline:
            raise UpdateError("update_timeout")
        changed = [name for name in DATABASES if candidate[name] != before[name]]
        # Stage every access-policy change before publishing any candidate.
        # In particular, rename keeps the staging inode's SELinux label.
        for name in changed:
            _prepare_publication(probe_dir / name, metadata[name])
        published = []
        try:
            for name in changed:
                if _digest(self.database_dir / name) != before[name]:
                    raise UpdateError("update_source_changed")
                if _publication_metadata(self.database_dir / name) != metadata[name]:
                    raise UpdateError("update_source_metadata_changed")
                with (probe_dir / name).open("rb") as copied:
                    os.fsync(copied.fileno())
                os.replace(probe_dir / name, self.database_dir / name)
                published.append(name)
            _sync_dir(self.database_dir)
        except Exception:
            for name in reversed(published):
                if _digest(self.database_dir / name) != candidate[name]:
                    raise UpdateError("update_rollback_foreign_file")
                restore = generation / ("restore-" + name)
                shutil.copyfile(backup / name, restore)
                _prepare_publication(restore, metadata[name])
                with restore.open("rb") as copied:
                    os.fsync(copied.fileno())
                os.replace(restore, self.database_dir / name)
            _sync_dir(self.database_dir)
            raise
        for name in DATABASES:
            if name not in changed:
                (backup / name).unlink()
        _sync_dir(backup)
        return {"status": "UPDATED" if changed else "CURRENT",
                "versions": current_versions, "sha256": candidate,
                "previous": str(backup), "scanner_version": verdict.version,
                "checked_at": datetime.now(timezone.utc).isoformat()}
