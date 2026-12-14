"""Role separation and finite budgets; no actual models or downloads."""
from contextlib import contextmanager
from dataclasses import replace
import json
import os
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.domain.document_register import local_ai_runtime as runtime
from app.domain.document_register import description_ai


def configured(alias="document-model", digest="a"):
    return runtime.RuntimeConfig(enabled=True, binary_sha256="b" * 64,
        model_sha256=digest * 64, model_alias=alias, runtime_version="pinned-test")


class ModelRoleTests(TestCase):
    def test_document_config_never_fills_missing_description_role(self):
        with patch.dict(os.environ, {"D2_LOCAL_MODEL_CONFIG": "operator-a"}, clear=True), \
                patch.object(runtime, "_read_runtime_config") as read, \
                patch.object(runtime.subprocess, "Popen") as spawn:
            self.assertIsNone(runtime.runtime_from_environment("goods_description"))
            self.assertFalse(description_ai.description_runtime_ready())
            with runtime.configured_local_model(protocol=description_ai.POLICY) as adapter:
                self.assertIsNone(adapter)
            read.assert_not_called()
            spawn.assert_not_called()

    def test_fixed_protocol_selects_separate_role_and_shared_binary_is_allowed(self):
        configs = {"operator-a": configured(), "operator-b": configured("description-model", "c")}
        with patch.dict(os.environ, {"D2_LOCAL_MODEL_CONFIG": "operator-a",
                "GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG": "operator-b"}, clear=True), \
                patch.object(runtime, "_read_runtime_config", side_effect=configs.__getitem__), \
                patch.object(runtime, "local_model") as factory:
            factory.return_value.__enter__.return_value = "synthetic"
            with runtime.configured_local_model(protocol=description_ai.POLICY) as adapter:
                self.assertEqual(adapter, "synthetic")
            factory.assert_called_once_with(configs["operator-b"], protocol=description_ai.POLICY)
            self.assertEqual(runtime.runtime_from_environment(), configs["operator-a"])
            self.assertTrue(description_ai.description_runtime_ready())

    def test_both_enabled_models_must_have_distinct_alias_and_sha(self):
        for second in (configured("other", "a"), configured("document-model", "c")):
            with self.subTest(second=second), patch.dict(os.environ,
                    {"D2_LOCAL_MODEL_CONFIG": "a", "GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG": "b"}, clear=True), \
                    patch.object(runtime, "_read_runtime_config", side_effect={"a": configured(), "b": second}.__getitem__):
                for role in ("document_assessment", "goods_description"):
                    with self.assertRaisesRegex(runtime.LocalRuntimeRoleConfigError, "roles_not_distinct:" + role):
                        runtime.runtime_from_environment(role)
                    self.assertFalse(runtime.model_role_status(role)["ready"])

    def test_disabled_peer_does_not_block_document_role(self):
        configs = {"a": configured(), "b": replace(configured(), enabled=False)}
        with patch.dict(os.environ, {"D2_LOCAL_MODEL_CONFIG": "a", "GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG": "b"}, clear=True), \
                patch.object(runtime, "_read_runtime_config", side_effect=configs.__getitem__):
            self.assertEqual(runtime.runtime_from_environment(), configs["a"])
            self.assertFalse(description_ai.description_runtime_ready())

    def test_invalid_identity_or_peer_is_scoped_and_redacted(self):
        for peer_failure in (False, True):
            def read(value):
                if value == "a":
                    return configured()
                if peer_failure:
                    raise OSError("secret-private-path")
                return replace(configured("other", "c"), model_sha256="bad")
            with patch.dict(os.environ, {"D2_LOCAL_MODEL_CONFIG": "a", "GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG": "b"}, clear=True), \
                    patch.object(runtime, "_read_runtime_config", side_effect=read):
                status = runtime.model_role_status("document_assessment")
                self.assertEqual(status["error_code"], "local_model_peer_configuration_invalid:goods_description")
                self.assertFalse(status["ready"])
                self.assertNotIn("secret", json.dumps(status))

    def test_safe_status_has_no_paths_config_bytes_or_binary_details(self):
        config = replace(configured("description-model", "c"), binary_path="private-binary",
            model_path="private-model", private_workroot="private-work")
        with patch.dict(os.environ, {"GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG": "secret-config-path"}, clear=True), \
                patch.object(runtime, "_read_runtime_config", return_value=config):
            status = runtime.model_role_status("goods_description")
            self.assertTrue(status["ready"])
            self.assertEqual(status["model_sha256"], "c" * 64)
            self.assertEqual(status["memory_limit_bytes"], 9 * 1024**3)
            for secret in ("private", "secret-config", "binary_sha256", "model_path"):
                self.assertNotIn(secret, json.dumps(status))

    def test_unknown_roles_protocols_never_read_operator_files(self):
        with patch.object(runtime, "_read_runtime_config") as read:
            for function in (runtime.runtime_from_environment, runtime.model_role_status):
                with self.assertRaises(runtime.LocalRuntimeRoleConfigError):
                    function("request-supplied-role")
            with self.assertRaisesRegex(runtime.LocalRuntimeError, "protocol_unknown"):
                with runtime.configured_local_model(protocol="request-supplied-protocol"):
                    pass
            read.assert_not_called()

    def test_typed_contention_is_preserved_and_runtime_failures_are_scoped(self):
        @contextmanager
        def failed(*args, **kwargs):
            raise runtime.LocalRuntimeBusyError("local_runtime_busy")
            yield
        with patch.object(runtime, "runtime_from_environment", return_value=None), \
                patch.object(runtime, "local_model", failed):
            with self.assertRaises(runtime.LocalRuntimeBusyError):
                with runtime.configured_local_model(protocol=description_ai.POLICY):
                    pass
        @contextmanager
        def unavailable(*args, **kwargs):
            raise OSError("secret-model-path")
            yield
        with patch.object(runtime, "runtime_from_environment", return_value=None), \
                patch.object(runtime, "local_model", unavailable):
            with self.assertRaisesRegex(runtime.LocalRuntimeRoleConfigError,
                    "^local_model_runtime_unavailable:goods_description$"):
                with runtime.configured_local_model(protocol=description_ai.POLICY):
                    pass

    def test_role_budgets_are_finite_and_document_limit_unchanged(self):
        self.assertEqual(runtime._ROLES["document_assessment"][2:], (3 * 1024**3, 7 * 1024**3))
        self.assertEqual(runtime._ROLES["goods_description"][2:], (6 * 1024**3, 9 * 1024**3))
        self.assertTrue(runtime._SLOTS.acquire(blocking=False))
        try:
            self.assertFalse(runtime._SLOTS.acquire(blocking=False))
        finally:
            runtime._SLOTS.release()

    def test_legacy_configs_default_to_standard_without_host_memory_read(self):
        self.assertEqual(runtime.RuntimeConfig(**{"enabled": False}).model_profile, "standard")
        with patch.object(runtime, "_host_memory_bytes") as memory:
            self.assertEqual(runtime._profile_budget("goods_description", "standard"), (6 * 1024**3, 9 * 1024**3))
            self.assertEqual(runtime._profile_budget("document_assessment", "standard"), (3 * 1024**3, 7 * 1024**3))
            memory.assert_not_called()

    def test_unknown_profile_and_document_14b_profile_reject_before_spawn(self):
        for role, profile in (("goods_description", "unknown"), ("goods_description", True),
                              ("document_assessment", "description_14b")):
            with self.subTest(role=role, profile=profile), patch.object(runtime.subprocess, "Popen") as spawn:
                with self.assertRaises(runtime.LocalRuntimeError):
                    with runtime.local_model(replace(configured(), model_profile=profile), protocol=runtime._ROLES[role][0]):
                        pass
                spawn.assert_not_called()

    def test_14b_profile_fails_closed_on_small_or_unverified_host(self):
        config = replace(configured("description-model", "c"), model_profile="description_14b")
        for memory in (16 * 1024**3, 24 * 1024**3 - 1):
            with self.subTest(memory=memory), patch.dict(os.environ, {"GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG": "b"}, clear=True), \
                    patch.object(runtime, "_read_runtime_config", return_value=config), \
                    patch.object(runtime, "_host_memory_bytes", return_value=memory), \
                    patch.object(runtime.sys, "platform", "linux"), \
                    patch.object(runtime, "_open_pinned") as pinned, \
                    patch.object(runtime.subprocess, "Popen") as spawn:
                status = runtime.model_role_status("goods_description")
                self.assertFalse(status["ready"])
                self.assertEqual(status["model_profile"], "description_14b")
                self.assertEqual(status["memory_limit_bytes"], 24 * 1024**3)
                self.assertEqual(status["address_space_limit_bytes"], 24 * 1024**3)
                self.assertEqual(status["minimum_host_memory_bytes"], 24 * 1024**3)
                self.assertEqual(status["error_code"], "local_model_profile_host_memory_insufficient")
                with self.assertRaises(runtime.LocalRuntimeRoleConfigError):
                    with runtime.configured_local_model(protocol=description_ai.POLICY):
                        pass
                pinned.assert_not_called()
                spawn.assert_not_called()
        with patch.object(runtime, "_host_memory_bytes", side_effect=runtime.LocalRuntimeError("host_memory_unverified")):
            with self.assertRaisesRegex(runtime.LocalRuntimeError, "host_memory_unverified"):
                runtime._profile_budget("goods_description", "description_14b")

    def test_14b_profile_requires_24gib_host_and_declares_bounded_budget(self):
        config = replace(configured("description-model", "c"), model_profile="description_14b")
        with patch.object(runtime, "_host_memory_bytes", return_value=24 * 1024**3), \
                patch.dict(os.environ, {"GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG": "b"}, clear=True), \
                patch.object(runtime, "_read_runtime_config", return_value=config):
            self.assertEqual(runtime._profile_budget("goods_description", "description_14b"), (10 * 1024**3, 24 * 1024**3))
            status = runtime.model_role_status("goods_description")
            self.assertTrue(status["ready"])
            self.assertEqual(status["memory_limit_bytes"], 24 * 1024**3)
            self.assertEqual(status["address_space_limit_bytes"], 24 * 1024**3)
            self.assertEqual(status["minimum_host_memory_bytes"], 24 * 1024**3)

    def test_fixed_meminfo_reader_is_bounded_and_fails_closed(self):
        for data, expected in ((b"MemTotal:       33554432 kB\nMemFree: 1 kB\n", 32 * 1024**3),
                               (b"MemTotal: 1 kB\nMemTotal: 2 kB\n", None),
                               (b"MemTotal: 0 kB\n", None), (b"x" * 8193, None)):
            with self.subTest(expected=expected), patch.object(runtime.os, "O_NOFOLLOW", 0, create=True), \
                    patch.object(runtime.os, "open", return_value=99) as opened, \
                    patch.object(runtime.os, "fstat", return_value=SimpleNamespace(st_mode=0o100444, st_uid=0)), \
                    patch.object(runtime.os, "read", return_value=data) as read, \
                    patch.object(runtime.os, "close") as close:
                if expected is None:
                    with self.assertRaisesRegex(runtime.LocalRuntimeError, "host_memory_unverified"):
                        runtime._host_memory_bytes()
                else:
                    self.assertEqual(runtime._host_memory_bytes(), expected)
                self.assertEqual(opened.call_args.args[0], "/proc/meminfo")
                read.assert_called_once_with(99, 8193)
                close.assert_called_once_with(99)

    def test_14b_bootstrap_applies_24gib_address_limit_after_its_own_host_check(self):
        class Executed(Exception):
            pass
        resource = SimpleNamespace(RLIMIT_AS=9, RLIMIT_CPU=0, setrlimit=Mock())
        with patch.dict(sys.modules, {"resource": resource}), patch.object(runtime.sys, "platform", "linux"), \
                patch.object(runtime.sys, "argv", ["runtime", "--launch", "123", "9", '["binary"]', description_ai.POLICY, "description_14b"]), \
                patch.object(runtime, "_host_memory_bytes", return_value=31 * 1024**3), \
                patch.object(runtime.os, "getppid", return_value=123), \
                patch.object(runtime.os, "nice", create=True), \
                patch.object(runtime.os, "execve", side_effect=Executed, create=True), \
                patch("ctypes.CDLL", return_value=SimpleNamespace(prctl=Mock(return_value=0))):
            with self.assertRaises(Executed):
                runtime._launch()
            self.assertEqual(resource.setrlimit.call_args_list[0].args, (9, (24 * 1024**3, 24 * 1024**3)))

    def test_bootstrap_applies_role_memory_and_common_cpu_limit(self):
        class Executed(Exception):
            pass
        resource = SimpleNamespace(RLIMIT_AS=9, RLIMIT_CPU=0, setrlimit=Mock())
        for role, policy in runtime._ROLES.items():
            resource.setrlimit.reset_mock()
            with self.subTest(role=role), patch.dict(sys.modules, {"resource": resource}), \
                    patch.object(runtime.sys, "platform", "linux"), \
                    patch.object(runtime.sys, "argv", ["runtime", "--launch", "123", "9", '["binary"]', policy[0]]), \
                    patch.object(runtime.os, "getppid", return_value=123), \
                    patch.object(runtime.os, "nice", create=True), \
                    patch.object(runtime.os, "execve", side_effect=Executed, create=True), \
                    patch("ctypes.CDLL", return_value=SimpleNamespace(prctl=Mock(return_value=0))):
                with self.assertRaises(Executed):
                    runtime._launch()
                self.assertEqual(resource.setrlimit.call_args_list[0].args, (9, (policy[3], policy[3])))
                self.assertEqual(resource.setrlimit.call_args_list[1].args, (0, (600, 600)))
