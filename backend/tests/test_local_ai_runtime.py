"""Runtime ownership/lifecycle only; no real model, downloads or server installs."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from app.domain.document_register import local_ai_runtime as runtime


@contextmanager
def fixture():
    # Native private home path, not /tmp or a world-writable mounted workspace.
    with tempfile.TemporaryDirectory(prefix="d2-runtime-test-", dir=Path.home()) as folder:
        root = Path(folder).resolve()
        root.chmod(0o700)
        work = root / "jobs"
        work.mkdir(mode=0o700)
        model = root / "fixture.gguf"
        model.write_bytes(b"GGUFsynthetic-not-a-model")
        model.chmod(0o600)
        binary = Path(shutil.which("sleep")).resolve()
        config = runtime.RuntimeConfig(enabled=True, binary_path=str(binary), model_path=str(model),
            private_workroot=str(work), binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
            model_sha256=hashlib.sha256(model.read_bytes()).hexdigest(), runtime_version="test-helper",
            model_alias="test-helper")
        yield config, work, model


class RuntimeConfigurationTests(unittest.TestCase):
    def test_default_disabled_and_missing_operator_config_never_spawn(self):
        with patch.object(runtime.subprocess, "Popen") as spawn:
            with runtime.local_model(runtime.RuntimeConfig()) as adapter:
                self.assertIsNone(adapter)
            with patch.dict(os.environ, {}, clear=True), runtime.configured_local_model() as adapter:
                self.assertIsNone(adapter)
            spawn.assert_not_called()

    def test_enabled_windows_is_explicitly_unsupported_without_spawn(self):
        with patch.object(runtime.sys, "platform", "win32"), patch.object(runtime.subprocess, "Popen") as spawn:
            with self.assertRaisesRegex(runtime.LocalRuntimeError, "unsupported"):
                with runtime.local_model(runtime.RuntimeConfig(enabled=True)):
                    pass
            spawn.assert_not_called()

    def test_unknown_configuration_and_truthy_enabled_rejected(self):
        for config in ({"enabled": True, "url": "http://remote.invalid"}, {"enabled": 1}, True):
            with self.assertRaises(runtime.LocalRuntimeError):
                with runtime.local_model(config):
                    pass

    def test_owned_stop_never_signals_unrelated_identity(self):
        process = Mock(pid=1234)
        process.poll.return_value = None
        with patch.object(runtime, "_owned", return_value=False), patch.object(runtime.os, "killpg", create=True) as kill:
            with self.assertRaisesRegex(runtime.LocalRuntimeError, "identity_lost"):
                runtime._stop(process, {"pid": 1234})
            kill.assert_not_called()

    def test_verified_stop_waits_then_bounded_kill(self):
        process = Mock(pid=1234)
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("fixture", 8), 0]
        with patch.object(runtime, "_owned", return_value=True), patch.object(runtime.os, "killpg", create=True) as kill, patch.object(runtime.signal, "SIGKILL", 9, create=True):
            runtime._stop(process, {"pid": 1234})
            self.assertEqual(kill.call_args_list[0].args, (1234, signal.SIGTERM))
            self.assertEqual(kill.call_count, 2)
            self.assertEqual(process.wait.call_args_list[0].kwargs, {"timeout": 8})
            self.assertEqual(process.wait.call_args_list[1].kwargs, {"timeout": 3})


@unittest.skipUnless(sys.platform == "linux", "Automatic owned spawn is Linux-only by contract")
class LinuxRuntimeTests(unittest.TestCase):
    def test_trusted_config_schema_duplicates_and_disabled_operator_file(self):
        with fixture() as (config, work, model):
            path = work.parent / "operator.json"
            path.write_text('{"enabled":false}')
            path.chmod(0o600)
            with patch.dict(os.environ, {"D2_LOCAL_MODEL_CONFIG": str(path)}):
                self.assertEqual(runtime.runtime_from_environment(), runtime.RuntimeConfig())
            path.write_text('{"enabled":false,"enabled":true}')
            with patch.dict(os.environ, {"D2_LOCAL_MODEL_CONFIG": str(path)}), self.assertRaises(runtime.LocalRuntimeError):
                runtime.runtime_from_environment()
            path.write_text('{"enabled":false,"url":"https://remote.invalid"}')
            with patch.dict(os.environ, {"D2_LOCAL_MODEL_CONFIG": str(path)}), self.assertRaises(runtime.LocalRuntimeError):
                runtime.runtime_from_environment()

    def test_untrusted_permissions_symlink_and_wrong_pin_block_before_spawn(self):
        with fixture() as (config, work, model), patch.object(runtime.subprocess, "Popen") as spawn:
            bad = dict(config.__dict__)
            bad["model_sha256"] = "0" * 64
            with self.assertRaises(runtime.LocalRuntimeError):
                with runtime.local_model(bad):
                    pass
            model.chmod(0o666)
            with self.assertRaises(runtime.LocalRuntimeError):
                with runtime.local_model(config):
                    pass
            model.chmod(0o600)
            link = model.parent / "link.gguf"
            link.symlink_to(model)
            bad["model_path"], bad["model_sha256"] = str(link), config.model_sha256
            with self.assertRaises(runtime.LocalRuntimeError):
                with runtime.local_model(bad):
                    pass
            spawn.assert_not_called()

    def test_actual_owned_linux_helper_cleanup_preserves_model_and_evidence(self):
        with fixture() as (config, work, model):
            before = model.read_bytes()
            with patch.object(runtime, "_server_args", return_value=[config.binary_path, "30"]), patch.object(runtime, "_health", return_value=True):
                with runtime.local_model(config) as adapter:
                    folder = next(work.iterdir())
                    self.assertEqual(adapter.timeout_seconds, 90)
                    key = folder / "api-key"
                    self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
                    self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
                    secret = key.read_text().strip()
                    self.assertEqual(len(secret), 64)
                    process = adapter.runtime_evidence["process"]
                    self.assertEqual(process["pid"], process["pgid"])
                    self.assertNotIn(secret, json.dumps(adapter.runtime_evidence))
                    self.assertNotIn(secret, json.dumps(adapter.identity))
                    limits = Path(f"/proc/{process['pid']}/limits").read_text()
                    self.assertIn("7516192768", limits)  # 7 GiB address-space limit
                    cpu = next(line for line in limits.splitlines() if line.startswith("Max cpu time"))
                    self.assertIn("600", cpu)
                self.assertFalse(key.exists())
                self.assertEqual(model.read_bytes(), before)
                evidence = json.loads((folder / "lifecycle.json").read_text())
                self.assertEqual(evidence["state"], "stopped")
                self.assertTrue(evidence["pinned_files_unchanged"])
                self.assertFalse(Path(f"/proc/{process['pid']}").exists())

    def test_caller_exception_stops_own_process_and_deletes_only_key(self):
        with fixture() as (config, work, model):
            with patch.object(runtime, "_server_args", return_value=[config.binary_path, "30"]), patch.object(runtime, "_health", return_value=True):
                with self.assertRaisesRegex(RuntimeError, "caller_failure"):
                    with runtime.local_model(config) as adapter:
                        pid = adapter.runtime_evidence["process"]["pid"]
                        raise RuntimeError("caller_failure")
            folder = next(work.iterdir())
            self.assertFalse((folder / "api-key").exists())
            self.assertTrue((folder / "lifecycle.json").is_file())
            self.assertTrue(model.is_file())
            self.assertFalse(Path(f"/proc/{pid}").exists())

    def test_spawn_failure_cleans_key_and_releases_slot(self):
        with fixture() as (config, work, model):
            with patch.object(runtime.subprocess, "Popen", side_effect=OSError("synthetic_spawn_failure")):
                with self.assertRaises(OSError):
                    with runtime.local_model(config):
                        pass
            self.assertFalse(any(work.rglob("api-key")))
            self.assertTrue(runtime._SLOTS.acquire(blocking=False))
            runtime._SLOTS.release()
            self.assertTrue(model.exists())

    def test_startup_deadline_stops_only_owned_process_and_removes_key(self):
        with fixture() as (config, work, model):
            process = Mock(pid=12345)
            process.poll.return_value = None
            identity = {"pid": 12345, "pgid": 12345, "start": "123", "uid": os.geteuid(), "exe": config.binary_path}
            def stopped(*_args):
                process.poll.return_value = 0
            with patch.object(runtime.subprocess, "Popen", return_value=process), \
                    patch.object(runtime, "_identity", return_value=identity), \
                    patch.object(runtime, "_health", return_value=False), \
                    patch.object(runtime.time, "monotonic", side_effect=[0, 91]), \
                    patch.object(runtime, "_stop", side_effect=stopped) as stop:
                with self.assertRaisesRegex(runtime.LocalRuntimeError, "start_timeout"):
                    with runtime.local_model(config):
                        pass
                stop.assert_called_once_with(process, identity)
            self.assertFalse(any(work.rglob("api-key")))
            self.assertEqual(json.loads(next(work.glob("*/lifecycle.json")).read_text())["state"], "stopped")

    def test_changed_model_fstat_rejects_batch_and_stops_helper(self):
        with fixture() as (config, work, model):
            with patch.object(runtime, "_server_args", return_value=[config.binary_path, "30"]), patch.object(runtime, "_health", return_value=True):
                with self.assertRaisesRegex(runtime.LocalRuntimeError, "pinned_file_changed"):
                    with runtime.local_model(config) as adapter:
                        pid = adapter.runtime_evidence["process"]["pid"]
                        model.write_bytes(b"GGUFchanged-external-test-data")
            self.assertFalse(Path(f"/proc/{pid}").exists())
            self.assertFalse(any(work.rglob("api-key")))

    def test_each_call_rechecks_process_and_pins_before_and_after(self):
        from app.domain.document_register.local_ai import LocalLlamaAdapter
        with fixture() as (config, work, model):
            with patch.object(runtime, "_server_args", return_value=[config.binary_path, "30"]), patch.object(runtime, "_health", return_value=True):
                with self.assertRaisesRegex(runtime.LocalRuntimeError, "pinned_file_changed"), runtime.local_model(config) as adapter:
                    with patch.object(LocalLlamaAdapter, "__call__", return_value={"synthetic": True}) as call:
                        self.assertEqual(adapter({}), {"synthetic": True})
                        with patch.object(runtime, "_owned", return_value=False):
                            with self.assertRaisesRegex(runtime.LocalRuntimeError, "runtime_or_pins_changed"):
                                adapter({})
                        self.assertEqual(call.call_count, 1)
                        def changed(_context):
                            model.write_bytes(b"GGUFexternal-test-change")
                            return {"must_not_escape": True}
                        with patch.object(LocalLlamaAdapter, "__call__", side_effect=changed):
                            with self.assertRaisesRegex(runtime.LocalRuntimeError, "runtime_or_pins_changed"):
                                adapter({})
                        # Restore is still an observed inode change, so context
                        # exit must fail below; no proposal was returned.
            # Changed-file exit is exercised separately by the preceding test.

    def test_connected_socket_inode_must_belong_to_actual_owned_pid(self):
        # Native Python helper accepts one raw TCP connection and sends no HTTP.
        # No actual model, prompt or key is involved in this proc-ownership proof.
        helper = ('import socket,time; s=socket.socket();s.bind(("127.0.0.1",0));'
                  's.listen(1);print(s.getsockname()[1],flush=True);'
                  'c,a=s.accept();time.sleep(5)')
        process = subprocess.Popen([sys.executable, "-I", "-B", "-c", helper],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        identity = None
        try:
            port = int(process.stdout.readline())
            identity = runtime._identity(process)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
                raw.connect(("127.0.0.1", port))
                self.assertTrue(runtime._connection_owned(raw, process, identity,
                    verify=lambda: runtime._owned(process, identity)))
                alien = dict(identity, pid=identity["pid"] + 1)
                with self.assertRaises(runtime.LocalRuntimeError):
                    runtime._connection_owned(raw, process, alien,
                        verify=lambda: (_ for _ in ()).throw(runtime.LocalRuntimeError("wrong_pid")))
        finally:
            runtime._stop(process, identity)
            if process.stdout:
                process.stdout.close()

    def test_foreign_listener_on_reused_port_receives_no_key_or_excerpt(self):
        from tests.test_document_register_local_ai import context
        from app.domain.document_register.local_ai import LocalAIError
        with fixture() as (config, work, model):
            with patch.object(runtime, "_server_args", return_value=[config.binary_path, "30"]), patch.object(runtime, "_health", return_value=True):
                with runtime.local_model(config) as adapter:
                    # Simulate a live owned model PID still loading while an
                    # unrelated local process wins the released reservation port.
                    captured = []
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as alien:
                        alien.bind(("127.0.0.1", adapter.port))
                        alien.listen(1)
                        alien.settimeout(4)
                        def accept():
                            conn, _address = alien.accept()
                            with conn:
                                conn.settimeout(4)
                                captured.append(conn.recv(8192))
                        thread = threading.Thread(target=accept, daemon=True)
                        thread.start()
                        with self.assertRaises(LocalAIError):
                            adapter(context())
                        thread.join(timeout=4)
                    self.assertEqual(captured, [b""])

    def test_benchmarked_flags_offline_resources_and_no_preexec(self):
        config = runtime.RuntimeConfig(binary_path="/trusted/llama-server", model_alias="test")
        args = runtime._server_args(config, 12345, Path("/private/api-key"), 10, 11)
        for flag in ("--offline", "--no-webui", "--no-ui-mcp-proxy", "--no-cache-prompt"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")
        self.assertEqual(args[args.index("--threads") + 1], "2")
        self.assertEqual(args[args.index("--model") + 1], "/proc/self/fd/11")
        self.assertNotIn("--no-mmap", args)


if __name__ == "__main__":
    unittest.main()
