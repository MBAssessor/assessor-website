"""Updater publication/failure tests use synthetic files and mocked native tools."""
import os
import errno
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.services import em_archive_update as service


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=os.getenv(
            "EM_ARCHIVE_TEST_ROOT", str(Path(__file__).resolve().parents[2] / ".local")))
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.db, self.state = self.root / "database", self.root / "state"
        self.db.mkdir()
        self.state.mkdir()
        for name in service.DATABASES:
            (self.db / name).write_bytes(("before-" + name).encode())
        self.updater = service.DatabaseUpdater(self.db, self.state)
        self.updater.deadline = time.monotonic() + 300
        self.trusted = patch.object(service, "_trusted").start()
        patch.object(service, "_sync_dir").start()
        if os.name == "nt":
            # Windows forbids fsync on read-only handles; runtime is Linux.
            patch.object(service.os, "fsync").start()
            patch.object(service.os, "link", side_effect=lambda source, target, **_: shutil.copyfile(source, target)).start()
        patch.dict(sys.modules, {"pwd": SimpleNamespace(getpwuid=lambda _: SimpleNamespace(pw_name="Administrator"))}).start()
        patch.object(service.os, "geteuid", create=True, return_value=1000).start()
        self.versions = patch.object(self.updater, "_versions", return_value={name: 100 for name in service.DATABASES}).start()
        self.scanner = patch.object(service, "ClamscanScanner").start()
        self.scanner.return_value.scan.return_value = SimpleNamespace(status="CLEAN", version="ClamAV synthetic")
        self.run = patch.object(self.updater, "_run", side_effect=self.download).start()
        self.addCleanup(patch.stopall)
        self.download_fails = False
        self.identical = False
        self.cooldown_before = None

    def download(self, executable, arguments, data=b""):
        self.assertEqual(executable, "/usr/bin/freshclam")
        self.assertEqual(arguments[1:], ["--stdout"])
        config = Path(arguments[0].split("=", 1)[1])
        body = config.read_text(encoding="ascii")
        self.assertIn("DatabaseMirror database.clamav.net\n", body)
        self.assertIn("ScriptedUpdates no\n", body)
        self.assertNotIn("NotifyClamd", body)
        self.assertNotIn("OnUpdateExecute", body)
        stage = config.parent / "candidate"
        if (stage / "freshclam.dat").exists():
            self.cooldown_before = (stage / "freshclam.dat").read_bytes()
        (stage / "freshclam.dat").write_bytes(b"retained CDN cooldown")
        if not self.identical:
            for name in service.DATABASES:
                (stage / name).write_bytes(("after-" + name).encode())
        return SimpleNamespace(returncode=1 if self.download_fails else 0, stdout=b"", stderr=b"")

    def database_bytes(self):
        return {name: (self.db / name).read_bytes() for name in service.DATABASES}

    def test_publish_all_three_signed_files_and_retain_previous_bytes(self):
        before = self.database_bytes()
        result = self.updater._update()
        self.assertEqual(result["status"], "UPDATED")
        self.assertEqual(set(path.name for path in self.db.iterdir()), set(service.DATABASES))
        self.assertEqual({name: (Path(result["previous"]) / name).read_bytes() for name in service.DATABASES}, before)
        self.assertEqual(self.database_bytes(), {name: ("after-" + name).encode() for name in service.DATABASES})
        self.assertEqual((self.state / "freshclam.dat").read_bytes(), b"retained CDN cooldown")

    def test_current_update_is_idempotent_and_never_replaces_database_files(self):
        self.identical = True
        before = {name: (self.db / name).stat().st_mtime_ns for name in service.DATABASES}
        result = self.updater._update()
        self.assertEqual(result["status"], "CURRENT")
        self.assertEqual(before, {name: (self.db / name).stat().st_mtime_ns for name in service.DATABASES})

    @unittest.skipUnless(os.name == "posix", "Linux SELinux publication")
    def test_publication_preserves_exact_labels_before_each_rename(self):
        original = {str(self.db / name): b"system_u:object_r:antivirus_db_t:s0" for name in service.DATABASES}
        labels = dict(original)
        replace = service.os.replace
        seen = []
        def renamed(source, target):
            if Path(target).parent == self.db:
                self.assertEqual(labels[str(source)], original[str(target)])
                self.assertEqual(Path(source).stat().st_mode & 0o777, Path(target).stat().st_mode & 0o777)
                seen.append(Path(target).name)
            return replace(source, target)
        with patch.object(service.os, "getxattr", side_effect=lambda path, *_args, **_kwargs: labels.get(str(path), b"system_u:object_r:var_t:s0")), \
             patch.object(service.os, "setxattr", side_effect=lambda path, _key, label, **_kwargs: labels.__setitem__(str(path), label)), \
             patch.object(service.os, "replace", side_effect=renamed):
            self.assertEqual(self.updater._update()["status"], "UPDATED")
        self.assertEqual(seen, list(service.DATABASES))

    @unittest.skipUnless(os.name == "posix", "Linux SELinux publication")
    def test_label_write_failure_publishes_no_files(self):
        before = self.database_bytes()
        with patch.object(service.os, "getxattr", return_value=b"expected-label"), \
             patch.object(service.os, "setxattr", side_effect=PermissionError(errno.EPERM, "denied")):
            with self.assertRaisesRegex(service.UpdateError, "publication_metadata_failed"):
                self.updater._update()
        self.assertEqual(self.database_bytes(), before)

    @unittest.skipUnless(os.name == "posix", "Linux SELinux publication")
    def test_label_read_permission_error_is_not_treated_as_no_selinux(self):
        before = self.database_bytes()
        with patch.object(service.os, "getxattr", side_effect=PermissionError(errno.EACCES, "denied")):
            with self.assertRaisesRegex(service.UpdateError, "security_label_read_failed"):
                self.updater._update()
        self.assertEqual(self.database_bytes(), before)
        self.run.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "Linux SELinux publication")
    def test_label_readback_mismatch_publishes_no_files(self):
        before = self.database_bytes()
        def label(path, *_args, **_kwargs):
            return b"expected-label" if Path(path).parent == self.db else b"wrong-label"
        with patch.object(service.os, "getxattr", side_effect=label), \
             patch.object(service.os, "setxattr"):
            with self.assertRaisesRegex(service.UpdateError, "security_label_verify_failed"):
                self.updater._update()
        self.assertEqual(self.database_bytes(), before)

    @unittest.skipUnless(os.name == "posix", "Linux SELinux publication")
    def test_absent_labels_allow_non_selinux_filesystems(self):
        for error in (errno.ENODATA, errno.ENOTSUP):
            with patch.object(service.os, "getxattr", side_effect=OSError(error, "no label")), \
                 patch.object(service.os, "setxattr") as write:
                metadata = service._publication_metadata(self.db / "daily.cvd")
                self.assertIsNone(metadata[3])
                service._prepare_publication(self.db / "daily.cvd", metadata)
                write.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "Linux SELinux publication")
    def test_rollback_restores_label_before_restoring_previous_bytes(self):
        before = self.database_bytes()
        labels = {str(self.db / name): b"expected-label" for name in service.DATABASES}
        replace = service.os.replace
        restored = []
        def renamed(source, target):
            if Path(target).parent == self.db:
                self.assertEqual(labels.get(str(source)), b"expected-label")
                if Path(target).name == "daily.cvd":
                    raise OSError("synthetic publication failure")
                if Path(source).name.startswith("restore-"):
                    restored.append(Path(target).name)
            return replace(source, target)
        with patch.object(service.os, "getxattr", side_effect=lambda path, *_args, **_kwargs: labels.get(str(path), b"wrong-label")), \
             patch.object(service.os, "setxattr", side_effect=lambda path, _key, label, **_kwargs: labels.__setitem__(str(path), label)), \
             patch.object(service.os, "replace", side_effect=renamed):
            with self.assertRaisesRegex(OSError, "synthetic publication failure"):
                self.updater._update()
        self.assertEqual(self.database_bytes(), before)
        self.assertEqual(restored, ["main.cvd"])

    def test_failed_download_preserves_database_and_cdn_cooldown(self):
        before = self.database_bytes()
        (self.state / "freshclam.dat").write_bytes(b"existing cooldown")
        self.download_fails = True
        with self.assertRaisesRegex(service.UpdateError, "download_failed"):
            self.updater._update()
        self.assertEqual(self.database_bytes(), before)
        self.assertEqual(self.cooldown_before, b"existing cooldown")
        self.assertEqual((self.state / "freshclam.dat").read_bytes(), b"retained CDN cooldown")

    def test_timeout_still_retains_cdn_state_and_preserves_database(self):
        def timeout(*args, **kwargs):
            self.download(*args, **kwargs)
            raise service.UpdateError("update_timeout")
        self.run.side_effect = timeout
        before = self.database_bytes()
        with self.assertRaisesRegex(service.UpdateError, "timeout"):
            self.updater._update()
        self.assertEqual(before, self.database_bytes())
        self.assertTrue((self.state / "freshclam.dat").exists())

    def test_downgrade_is_refused_before_publication(self):
        self.versions.side_effect = [{name: 100 for name in service.DATABASES}, {name: 99 for name in service.DATABASES}]
        before = self.database_bytes()
        with self.assertRaisesRegex(service.UpdateError, "downgrade"):
            self.updater._update()
        self.assertEqual(before, self.database_bytes())

    def test_nonclean_or_stale_candidate_never_replaces_files(self):
        self.scanner.return_value.scan.return_value = SimpleNamespace(status="FAILED", error="scanner_database_stale")
        before = self.database_bytes()
        with self.assertRaisesRegex(service.UpdateError, "candidate_scan_failed"):
            self.updater._update()
        self.assertEqual(before, self.database_bytes())

    def test_unknown_live_database_layout_is_refused(self):
        (self.db / "daily.cld").write_bytes(b"not a signed supported CVD")
        with self.assertRaisesRegex(service.UpdateError, "layout_unknown"):
            self.updater._update()
        self.run.assert_not_called()

    def test_source_change_during_download_is_not_overwritten(self):
        def changed(*args, **kwargs):
            result = self.download(*args, **kwargs)
            (self.db / "daily.cvd").write_bytes(b"foreign concurrent data")
            return result
        self.run.side_effect = changed
        with self.assertRaisesRegex(service.UpdateError, "source_changed"):
            self.updater._update()
        self.assertEqual((self.db / "daily.cvd").read_bytes(), b"foreign concurrent data")

    def test_mid_publication_failure_restores_only_our_replaced_files(self):
        replace = os.replace
        def interrupted(source, target):
            if Path(target) == self.db / "daily.cvd" and Path(source).parent.name == "probe":
                raise OSError("synthetic publication failure")
            return replace(source, target)
        before = self.database_bytes()
        with patch.object(service.os, "replace", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.updater._update()
        self.assertEqual(before, self.database_bytes())

    def test_rollback_does_not_overwrite_foreign_concurrent_file(self):
        replace = os.replace
        def interrupted(source, target):
            if Path(target) == self.db / "daily.cvd" and Path(source).parent.name == "probe":
                (self.db / "main.cvd").write_bytes(b"foreign main")
                raise OSError("synthetic failure")
            return replace(source, target)
        with patch.object(service.os, "replace", side_effect=interrupted):
            with self.assertRaisesRegex(service.UpdateError, "rollback_foreign_file"):
                self.updater._update()
        self.assertEqual((self.db / "main.cvd").read_bytes(), b"foreign main")

    def test_bad_signature_output_and_exit_pairs_fail_closed(self):
        original = service.DatabaseUpdater._versions
        for output, code, error in [(b"Version: 100\nVerification OK.\n", 1, b""),
                                    (b"Version: 100\n", 0, b""),
                                    (b"Version: 100\nVerification OK.\n", 0, b"warning")]:
            self.run.return_value = SimpleNamespace(stdout=output, stderr=error, returncode=code)
            self.run.side_effect = None
            with self.assertRaisesRegex(service.UpdateError, "signature_invalid"):
                original(self.updater, self.db)

    def test_exact_signature_output_extracts_versions(self):
        self.run.side_effect = None
        self.run.return_value = SimpleNamespace(stdout=b"File: fixture\nVersion: 100\nVerification OK.\n", stderr=b"", returncode=0)
        result = service.DatabaseUpdater._versions(self.updater, self.db)
        self.assertEqual(result, {name: 100 for name in service.DATABASES})

    def test_disabled_does_not_touch_files_or_spawn_process(self):
        with patch.dict(os.environ, {"EM_ARCHIVE_UPDATE_ENABLED": "false"}):
            self.assertEqual(self.updater.run(), {"status": "DISABLED"})
        self.trusted.assert_not_called()
        self.run.assert_not_called()

    def test_timeout_is_total_and_subprocess_environment_is_minimal(self):
        original = service.DatabaseUpdater._run
        with patch.object(service.subprocess, "run", return_value=SimpleNamespace(stdout=b"", stderr=b"", returncode=0)) as process:
            original(self.updater, "/usr/bin/freshclam", ["--stdout"])
            self.assertEqual(process.call_args.kwargs["env"], {"LC_ALL": "C", "LANG": "C", "TZ": "UTC"})
            self.assertFalse(process.call_args.kwargs["shell"])
            self.assertLessEqual(process.call_args.kwargs["timeout"], 300)
        self.updater.deadline = time.monotonic() - 1
        with self.assertRaisesRegex(service.UpdateError, "timeout"):
            original(self.updater, "/usr/bin/freshclam", [])

    def test_subprocess_timeout_becomes_sanitized_update_error(self):
        with patch.object(service.subprocess, "run", side_effect=subprocess.TimeoutExpired("sensitive command", 1)):
            with self.assertRaisesRegex(service.UpdateError, "^update_timeout$"):
                service.DatabaseUpdater._run(self.updater, "/usr/bin/freshclam", [])

    def test_nonfinite_timeout_refused(self):
        for value in (float("inf"), float("nan"), 0, -1):
            with self.assertRaises(service.UpdateError):
                service.DatabaseUpdater(self.db, self.state, timeout=value)

    @unittest.skipUnless(os.name == "posix", "native Linux flock and permissions")
    def test_run_cleans_only_candidate_directories_and_retains_backup_and_status(self):
        with patch.dict(os.environ, {"EM_ARCHIVE_UPDATE_ENABLED": "true"}):
            result = self.updater.run()
        generation = Path(result["previous"]).parent
        self.assertTrue((generation / "previous" / "daily.cvd").exists())
        self.assertFalse((generation / "candidate").exists())
        self.assertFalse((generation / "probe").exists())
        self.assertTrue((self.state / "last-status.json").exists())
        self.assertTrue((self.state / "freshclam.dat").exists())

    @unittest.skipUnless(os.name == "posix", "native Linux flock")
    def test_second_local_process_lock_refuses_update_before_download(self):
        import fcntl
        with (self.state / "update.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.dict(os.environ, {"EM_ARCHIVE_UPDATE_ENABLED": "true"}):
                with self.assertRaisesRegex(service.UpdateError, "update_lock_busy"):
                    self.updater.run()
        self.run.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "native Linux execution")
    def test_unknown_download_failure_is_sanitized_in_private_status(self):
        self.run.side_effect = RuntimeError("private information must not appear in status")
        with patch.dict(os.environ, {"EM_ARCHIVE_UPDATE_ENABLED": "true"}):
            with self.assertRaises(RuntimeError):
                self.updater.run()
        status = (self.state / "last-status.json").read_text()
        self.assertNotIn("private information", status)
        self.assertIn("update_failed", status)


@unittest.skipUnless(os.name == "posix", "native Linux ownership and symlinks")
class NativePathTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=os.getenv(
            "EM_ARCHIVE_TEST_ROOT", str(Path(__file__).resolve().parents[2] / ".local")))
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.root.chmod(0o700)

    def test_private_owned_directory_accepted_but_symlink_refused(self):
        service._trusted(self.root, directory=True, private=True)
        link = self.root / "link"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            service._trusted(link, directory=True, private=True)

    def test_world_writable_database_refused(self):
        self.root.chmod(0o777)
        with self.assertRaises(ValueError):
            service._trusted(self.root, directory=True, private=True)
        self.root.chmod(0o700)

    def test_configuration_injection_path_refused(self):
        for name in ('quote"', 'line\nbreak', 'line\rbreak'):
            with self.assertRaises(service.UpdateError):
                service._trusted(self.root / name)


class LockTests(unittest.TestCase):
    def test_database_lock_busy_performs_no_unlock(self):
        connection = Mock()
        connection.dialect.name = "postgresql"
        connection.execute.return_value.scalar.return_value = False
        with self.assertRaisesRegex(service.UpdateError, "lock_busy"):
            with service.database_lock(connection):
                self.fail("busy lock entered")
        self.assertEqual(connection.execute.call_count, 1)

    def test_session_lock_is_released_after_failure(self):
        connection = Mock()
        connection.dialect.name = "postgresql"
        connection.execute.return_value.scalar.return_value = True
        with self.assertRaisesRegex(RuntimeError, "synthetic"):
            with service.database_lock(connection):
                raise RuntimeError("synthetic")
        self.assertEqual(connection.execute.call_count, 2)
        self.assertIn("pg_advisory_unlock", str(connection.execute.call_args.args[0]))

    def test_nonpostgresql_database_is_refused(self):
        connection = Mock()
        connection.dialect.name = "sqlite"
        with self.assertRaisesRegex(service.UpdateError, "requires_postgresql"):
            with service.database_lock(connection):
                self.fail("nonPG lock entered")


if __name__ == "__main__":
    unittest.main()
