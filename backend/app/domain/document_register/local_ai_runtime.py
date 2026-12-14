"""Optional owned ephemeral llama.cpp lifecycle inside an existing worker batch.

No service installation, model download, cloud fallback, remote URL or package
manager. Missing/disabled operator configuration yields None. An enabled Windows
spawn is deliberately unsupported. The caller should keep one context open for
the bounded batch, not reload the model for each document. Runtime identity/SHA
pinning proves local bytes, not correctness of model answers or legal decisions.
"""
from contextlib import contextmanager
from dataclasses import dataclass, fields
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from threading import BoundedSemaphore

_SLOTS = BoundedSemaphore(1)
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_ROLES = {
    "document_assessment": ("attachment_decisions_v1", "D2_LOCAL_MODEL_CONFIG", 3 * 1024**3, 7 * 1024**3),
    "goods_description": ("goods_description_lt_v1", "GOODS_DESCRIPTION_LOCAL_MODEL_CONFIG", 6 * 1024**3, 9 * 1024**3),
}


def _protocol_role(protocol):
    for role, policy in _ROLES.items():
        if protocol == policy[0]:
            return role
    raise LocalRuntimeError("local_model_protocol_unknown")


class LocalRuntimeError(ValueError):
    pass


class LocalRuntimeBusyError(LocalRuntimeError):
    """Retryable contention; the caller must preserve its queued work."""


class LocalRuntimeRoleConfigError(LocalRuntimeError):
    """Safe role-scoped operator configuration failure, without file details."""


@dataclass(frozen=True)
class RuntimeConfig:
    enabled: bool = False
    binary_path: str = ""
    model_path: str = ""
    private_workroot: str = ""
    binary_sha256: str = ""
    model_sha256: str = ""
    runtime_version: str = ""
    model_alias: str = ""
    model_profile: str = "standard"


def _kernel_memory_bytes(field):
    """Read bounded kernel memory metadata at one fixed path; never run a shell."""
    try:
        fd = os.open("/proc/meminfo", os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise LocalRuntimeError("host_memory_unverified")
            data = os.read(fd, 8193)
        finally:
            os.close(fd)
        if len(data) > 8192:
            raise LocalRuntimeError("host_memory_unverified")
        if field not in ('MemTotal', 'MemAvailable'):
            raise LocalRuntimeError('host_memory_field_unknown')
        matches = re.findall(rb'^' + field.encode('ascii') + rb':[ \t]+([0-9]+)[ \t]+kB[ \t]*$', data, re.MULTILINE)
        if len(matches) != 1 or not 0 < int(matches[0]) < 2**50:
            raise LocalRuntimeError("host_memory_unverified")
        return int(matches[0]) * 1024
    except (OSError, AttributeError, ValueError) as exc:
        raise LocalRuntimeError("host_memory_unverified") from exc


def _host_memory_bytes():
    return _kernel_memory_bytes('MemTotal')


def _guard_available_memory(config):
    # Measured 8B peak is below 10 GiB. Keep at least 2 GiB beyond that bound
    # for the running application/DB; memory pressure is queued, not retried.
    if config is not None and config.model_profile == 'description_8b' and _kernel_memory_bytes('MemAvailable') < 12 * 1024**3:
        raise LocalRuntimeBusyError('local_runtime_memory_busy')


def _profile_budget(role, profile, *, check_host=True):
    if type(profile) is not str or profile not in {"standard", "description_8b", "description_14b"}:
        raise LocalRuntimeError("local_model_profile_unknown")
    if profile == "standard":
        return _ROLES[role][2:]
    if role != "goods_description":
        raise LocalRuntimeError("local_model_profile_role_mismatch")
    if profile == 'description_8b':
        if check_host and _host_memory_bytes() < 14 * 1024**3:
            raise LocalRuntimeError('local_model_profile_host_memory_insufficient')
        # mmap / KV / native allocators need more address space than physical
        # RSS. This is NOT a promise to reserve 14 GiB of physical server RAM.
        return 6 * 1024**3, 14 * 1024**3
    if check_host and _host_memory_bytes() < 24 * 1024**3:
        raise LocalRuntimeError("local_model_profile_host_memory_insufficient")
    return 10 * 1024**3, 24 * 1024**3


def _trusted_path(value, *, directory=False):
    if type(value) is not str or not value or "\x00" in value:
        raise LocalRuntimeError("trusted_path_required")
    path = Path(value)
    if not path.is_absolute() or str(path) != value or any(p in (".", "..") for p in path.parts):
        raise LocalRuntimeError("noncanonical_path")
    for part in [*reversed(path.parents), path]:
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise LocalRuntimeError("symlink_or_reparse_path")
        if os.name == "posix" and (info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o022):
            raise LocalRuntimeError("untrusted_path_permissions")
    if path.resolve(strict=True) != path or (not path.is_dir() if directory else not path.is_file()):
        raise LocalRuntimeError("trusted_path_type")
    return path


def _snapshot(info):
    return tuple(getattr(info, name) for name in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns"))


def _open_pinned(path, expected, *, model=False, model_maximum=3 * 1024**3):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        maximum = model_maximum if model else 512 * 1024**2
        if (not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= maximum or
                (not model and not before.st_mode & 0o111) or
                before.st_uid not in (0, os.geteuid()) or before.st_mode & 0o022):
            raise LocalRuntimeError("pinned_file_type_or_size")
        digest, first, read_bytes = hashlib.sha256(), b"", 0
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            read_bytes += len(chunk)
            if read_bytes > before.st_size or read_bytes > maximum:
                raise LocalRuntimeError("pinned_file_grew_during_hash")
            if not first:
                first = chunk[:4]
            digest.update(chunk)
        after = os.fstat(fd)
        if digest.hexdigest() != expected or _snapshot(before) != _snapshot(after) or (model and first != b"GGUF"):
            raise LocalRuntimeError("pinned_file_changed_or_sha_mismatch")
        os.lseek(fd, 0, os.SEEK_SET)
        return fd, _snapshot(after)
    except BaseException:
        os.close(fd)
        raise


def _read_runtime_config(value):
    """Read one trusted operator JSON, never a request-supplied configuration.

    This path is server/operator configuration, never a request/user parameter.
    No model path, URL or credential is accepted from HTTP payloads.
    """
    if os.name != "posix":
        raise LocalRuntimeError("configuration_platform_unsupported")
    path = _trusted_path(value)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_size > 16 * 1024 or
                info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o022):
            raise LocalRuntimeError("configuration_file_untrusted")
        before = _snapshot(info)
        data = os.read(fd, 16 * 1024 + 1)
        if len(data) > 16 * 1024 or _snapshot(os.fstat(fd)) != before:
            raise LocalRuntimeError("configuration_size_or_change")
    finally:
        os.close(fd)
    def pairs(items):
        answer = {}
        for key, item in items:
            if key in answer:
                raise LocalRuntimeError("configuration_duplicate_key")
            answer[key] = item
        return answer
    try:
        config = json.loads(data, object_pairs_hook=pairs)
        allowed = {f.name for f in fields(RuntimeConfig)}
        if type(config) is not dict or set(config) - allowed:
            raise LocalRuntimeError("configuration_schema")
        return RuntimeConfig(**config)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise LocalRuntimeError("configuration_invalid") from exc


def _configuration_identity(config, role="document_assessment"):
    if type(config) is not RuntimeConfig or type(config.enabled) is not bool:
        raise LocalRuntimeError("configuration_type")
    _profile_budget(role, config.model_profile, check_host=False)
    if not config.enabled:
        return
    if (any(type(v) is not str or not _SHA.fullmatch(v) for v in (config.binary_sha256, config.model_sha256))
            or type(config.model_alias) is not str or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", config.model_alias) is None
            or type(config.runtime_version) is not str or not 1 <= len(config.runtime_version) <= 32
            or config.runtime_version != config.runtime_version.strip()
            or not config.runtime_version.isascii() or not config.runtime_version.isprintable()):
        raise LocalRuntimeError("configuration_pins_or_identity")


def runtime_from_environment(role="document_assessment"):
    """Fixed role -> operator config. Missing description config never uses D2.

    Enabled roles must have distinct model SHA and aliases. The binary may be
    shared. Invalid peer configuration fails closed, without exposing its path.
    This validates configuration, not actual model quality or installed bytes.
    """
    if role not in _ROLES:
        raise LocalRuntimeRoleConfigError("local_model_role_unknown")
    value = os.environ.get(_ROLES[role][1])
    if not value:
        return None
    try:
        config = _read_runtime_config(value)
        _configuration_identity(config, role)
    except (OSError, ValueError) as exc:
        raise LocalRuntimeRoleConfigError("local_model_configuration_invalid:" + role) from exc
    if not config.enabled:
        return config
    for peer_role, policy in _ROLES.items():
        peer_value = os.environ.get(policy[1]) if peer_role != role else None
        if not peer_value:
            continue
        try:
            peer = _read_runtime_config(peer_value)
            _configuration_identity(peer, peer_role)
        except (OSError, ValueError) as exc:
            raise LocalRuntimeRoleConfigError("local_model_peer_configuration_invalid:" + peer_role) from exc
        if peer.enabled and (peer.model_sha256 == config.model_sha256 or peer.model_alias == config.model_alias):
            raise LocalRuntimeRoleConfigError("local_model_roles_not_distinct:" + role)
    return config


def model_role_status(role):
    """Nonsecret config preflight only; ready is not real-model acceptance.

    No operator paths, config bytes, key material, or exception detail is returned.
    The owned Linux runtime revalidates paths and SHA pins before execution.
    """
    if role not in _ROLES:
        raise LocalRuntimeRoleConfigError("local_model_role_unknown")
    status = {"role": role, "protocol": _ROLES[role][0],
              "configured": bool(os.environ.get(_ROLES[role][1])),
              "enabled": False, "ready": False, "error_code": None,
              "model_profile": "standard", "memory_limit_bytes": _ROLES[role][3],
              "address_space_limit_bytes": _ROLES[role][3], "minimum_host_memory_bytes": 0}
    try:
        config = runtime_from_environment(role)
    except LocalRuntimeRoleConfigError as exc:
        status["error_code"] = str(exc)
        return status
    if config is not None:
        status["enabled"] = config.enabled
        status["ready"] = config.enabled
        status["model_profile"] = config.model_profile
        status["memory_limit_bytes"] = _profile_budget(role, config.model_profile, check_host=False)[1]
        status["address_space_limit_bytes"] = status["memory_limit_bytes"]
        status["minimum_host_memory_bytes"] = (24 if config.model_profile == 'description_14b' else 14 if config.model_profile == 'description_8b' else 0) * 1024**3
        if config.enabled:
            status.update(model_alias=config.model_alias, model_sha256=config.model_sha256,
                          runtime_version=config.runtime_version)
            try:
                _profile_budget(role, config.model_profile)
            except LocalRuntimeError as exc:
                status["ready"] = False
                status["error_code"] = str(exc)
    return status


def _identity(process):
    if process.poll() is not None:
        return None
    status = Path(f"/proc/{process.pid}/stat").read_text()
    # comm can contain spaces/parentheses. Field22 is offset19 after final ')'.
    start = status[status.rfind(")") + 2:].split()[19]
    info = Path(f"/proc/{process.pid}").stat()
    return {"pid": process.pid, "pgid": os.getpgid(process.pid), "start": start,
            "uid": info.st_uid, "exe": str(Path(f"/proc/{process.pid}/exe").resolve())}


def _owned(process, identity):
    current = _identity(process)
    return (current is not None and current == identity and current["pgid"] == process.pid
            and current["uid"] == os.geteuid())


def _assert_runtime(process, identity, binary_fd, binary_snapshot, model_fd, model_snapshot):
    """Per-call provenance gate, including checks after model response parsing."""
    if (not _owned(process, identity) or
            _snapshot(os.fstat(binary_fd)) != binary_snapshot or
            _snapshot(os.fstat(model_fd)) != model_snapshot):
        raise LocalRuntimeError("local_model_runtime_or_pins_changed")
    image = Path(f"/proc/{process.pid}/exe").stat()
    if (image.st_dev, image.st_ino) != binary_snapshot[:2]:
        raise LocalRuntimeError("local_model_executable_inode_changed")
    return True


def _connection_owned(raw, process, identity, *, verify, timeout=2):
    """Before any HTTP bytes, bind the actual accepted socket to the owned PID.

    A listening-port check alone is insufficient. Match both endpoints of the
    established SERVER socket, then require its inode in this process's fd set.
    Loopback is numeric IPv4 only. Proc scans and accept waits are bounded.
    """
    client, server = raw.getsockname(), raw.getpeername()
    if client[0] != "127.0.0.1" or server[0] != "127.0.0.1":
        raise LocalRuntimeError("local_model_socket_not_loopback")
    wanted_local = f"0100007F:{server[1]:04X}"
    wanted_remote = f"0100007F:{client[1]:04X}"
    deadline = time.monotonic() + min(2, timeout)
    while True:
        if verify() is not True:
            raise LocalRuntimeError("local_model_process_owner_unverified")
        inode = None
        with Path("/proc/net/tcp").open() as table:
            for index, line in enumerate(table):
                if index > 65536 or time.monotonic() >= deadline:
                    raise LocalRuntimeError("local_model_socket_scan_limit")
                parts = line.split()
                if len(parts) >= 10 and parts[1:4] == [wanted_local, wanted_remote, "01"]:
                    if parts[9] != "0":
                        inode = parts[9]
                    break
        if inode:
            with os.scandir(f"/proc/{process.pid}/fd") as descriptors:
                for index, descriptor in enumerate(descriptors):
                    if index > 4096 or time.monotonic() >= deadline:
                        raise LocalRuntimeError("local_model_socket_scan_limit")
                    try:
                        target = os.readlink(descriptor.path)
                    except FileNotFoundError:
                        continue
                    if target == "socket:[" + inode + "]":
                        if verify() is not True:
                            raise LocalRuntimeError("local_model_process_owner_unverified")
                        return True
        if time.monotonic() >= deadline:
            raise LocalRuntimeError("local_model_socket_owner_unverified")
        time.sleep(min(0.01, max(0, deadline - time.monotonic())))


def _stop(process, identity):
    if process is None or process.poll() is not None:
        return
    if identity is None or not _owned(process, identity):
        raise LocalRuntimeError("owned_process_identity_lost_no_kill")
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        if not _owned(process, identity):
            raise LocalRuntimeError("owned_process_identity_lost_no_kill")
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=3)


def _health(port, key, deadline, connection_guard):
    from app.domain.document_register.local_ai import _LoopbackConnection
    conn = _LoopbackConnection(port, min(deadline, time.monotonic() + 2), connection_guard)
    response = None
    try:
        conn.request("GET", "/health", headers={"Authorization": "Bearer " + key, "Connection": "close"})
        response = conn.getresponse()
        body = response.read(4097)
        return response.status == 200 and len(body) <= 4096 and response.length in (None, 0)
    except (OSError, ValueError):
        return False
    finally:
        if response is not None:
            response.close()
        conn.close()


def _write_evidence(folder, evidence):
    # Only this freshly-created 0700 job folder, never any existing operator file.
    path = folder / ("lifecycle-" + secrets.token_hex(8) + ".tmp")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as output:
        json.dump(evidence, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    # Replace the directory entry, never follow/truncate an old evidence inode.
    os.replace(path, folder / "lifecycle.json")


def _server_args(config, port, keyfile, binary_fd, model_fd):
    # This is the exact bounded CPU configuration proven by the laptop benchmark.
    return [config.binary_path, "--model", f"/proc/self/fd/{model_fd}", "--alias", config.model_alias,
            "--host", "127.0.0.1", "--port", str(port), "--threads", "2", "--threads-batch", "2",
            "--ctx-size", "4096", "--parallel", "1", "--cache-ram", "0", "--offline", "--no-webui",
            "--no-ui-mcp-proxy", "--no-cache-prompt", "--reasoning", "off", "--n-gpu-layers", "0",
            "--api-key-file", str(keyfile)]


@contextmanager
def local_model(config, *, protocol="attachment_decisions_v1"):
    """Yield one LocalLlamaAdapter for a bounded batch, then stop only its process.

    A 90s startup deadline excludes initial local SHA pin verification. Each
    document assessment inference remains <=90s (description <=120s);
    total child CPU<=600s, address space<=7GiB for
    document assessment or9GiB for standard descriptions. The explicit 8B
    description profile allows14GiB address space on>=14GiB hosts and starts
    only with>=12GiB MemAvailable after acquiring the account-wide model slot.
    Address space is not physical RSS. An operator-only
    description_14b profile allows24GiB of virtual address space only on a
    verified>=24GiB host; this is not a physical RAM usage guarantee. No model
    or original is removed; only the exact owned key inode is unlinked. The private
    job folder/lifecycle evidence is retained. There is no broad orphan scan/kill.
    Linux PDEATHSIG stops this owned server if its parent worker unexpectedly dies.
    Startup and every inference bind the actual established TCP socket inode to
    that exact owned PID before transmitting a key or evidence. Per-call guards
    recheck process identity and pinned-file fstat before and after inference.
    """
    role = _protocol_role(protocol)
    if config is None:
        yield None
        return
    if type(config) is dict:
        if set(config) - {f.name for f in fields(RuntimeConfig)}:
            raise LocalRuntimeError("configuration_schema")
        config = RuntimeConfig(**config)
    if type(config) is not RuntimeConfig or type(config.enabled) is not bool:
        raise LocalRuntimeError("configuration_type")
    _profile_budget(role, config.model_profile, check_host=False)
    if not config.enabled:
        yield None
        return
    if sys.platform != "linux":
        raise LocalRuntimeError("automatic_local_model_spawn_unsupported")
    _configuration_identity(config, role)
    model_maximum, memory_limit = _profile_budget(role, config.model_profile)
    binary = _trusted_path(config.binary_path)
    model = _trusted_path(config.model_path)
    workroot = _trusted_path(config.private_workroot, directory=True)
    if workroot.stat().st_uid != os.geteuid() or stat.S_IMODE(workroot.stat().st_mode) != 0o700:
        raise LocalRuntimeError("private_workroot_required")
    if not _SLOTS.acquire(blocking=False):
        raise LocalRuntimeBusyError("local_runtime_busy")
    process, owned, binary_fd, model_fd, folder, keyfile, key_inode = None, None, None, None, None, None, None
    binary_snapshot = model_snapshot = None
    shared_slot = None
    shared_slot_entered = False
    evidence = {"state": "starting", "runtime_version": config.runtime_version,
                "binary_sha256": config.binary_sha256, "model_sha256": config.model_sha256,
                "role": role, "protocol": protocol, "model_profile": config.model_profile,
                "address_space_limit_bytes": memory_limit,
                "minimum_host_memory_bytes": (24 if config.model_profile == 'description_14b' else 14 if config.model_profile == 'description_8b' else 0) * 1024**3,
                "external_ai_calls": 0, "can_send": False}
    try:
        from app.domain.document_register.model_queue import shared_model_slot
        shared_slot = shared_model_slot()
        slot_fd = shared_slot.__enter__()
        shared_slot_entered = True
        evidence['cross_process_serialized'] = True
        _guard_available_memory(config)
        binary_fd, binary_snapshot = _open_pinned(binary, config.binary_sha256)
        model_fd, model_snapshot = _open_pinned(model, config.model_sha256, model=True, model_maximum=model_maximum)
        folder = Path(tempfile.mkdtemp(prefix="d2-model-", dir=workroot))
        folder.chmod(0o700)
        key, keyfile = secrets.token_hex(32), folder / "api-key"
        fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as output:
            output.write(key + "\n")
            output.flush()
            os.fsync(output.fileno())
        key_inode = (keyfile.stat().st_dev, keyfile.stat().st_ino)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        args = _server_args(config, port, keyfile, binary_fd, model_fd)
        env = {"PATH": "/usr/bin:/bin", "HOME": str(folder), "LANG": "C.UTF-8",
               "LD_LIBRARY_PATH": str(binary.parent)}
        command = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--launch",
                   str(os.getpid()), str(binary_fd), json.dumps(args, separators=(",", ":")), protocol, config.model_profile, str(slot_fd)]
        process = subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True, close_fds=True, pass_fds=(binary_fd, model_fd, slot_fd))
        owned = _identity(process)
        deadline = time.monotonic() + 90
        while True:
            if process.poll() is not None:
                raise LocalRuntimeError("local_model_start_failed")
            current = _identity(process)
            if current and current["pgid"] == process.pid and current["uid"] == os.geteuid():
                # During the bootstrap this is Python; after exec require the
                # exact pinned executable path/inode before health is accepted.
                owned = current
                if current["exe"] == str(binary):
                    def verify_runtime():
                        queue_parent = os.fstat(slot_fd)
                        try:
                            queue_child = Path(f'/proc/{process.pid}/fd/{slot_fd}').stat()
                        except OSError as error:
                            raise LocalRuntimeError('local_model_queue_descriptor_lost') from error
                        if (queue_parent.st_dev, queue_parent.st_ino) != (queue_child.st_dev, queue_child.st_ino):
                            raise LocalRuntimeError('local_model_queue_descriptor_changed')
                        return _assert_runtime(process, owned, binary_fd, binary_snapshot, model_fd, model_snapshot)
                    def connection_guard(raw):
                        return _connection_owned(raw, process, owned, verify=verify_runtime)
                    if _health(port, key, deadline, connection_guard):
                        break
            if time.monotonic() >= deadline:
                raise LocalRuntimeError("local_model_start_timeout")
            time.sleep(0.1)
        if _snapshot(os.fstat(binary_fd)) != binary_snapshot or _snapshot(os.fstat(model_fd)) != model_snapshot:
            raise LocalRuntimeError("pinned_file_changed_during_start")
        from app.domain.document_register.local_ai import LocalLlamaAdapter
        adapter_class = LocalLlamaAdapter
        if protocol == "goods_description_lt_v1":
            from app.domain.document_register.description_ai import LocalDescriptionAdapter
            adapter_class = LocalDescriptionAdapter
        class OwnedAdapter(adapter_class):
            def __call__(self, context):
                verify_runtime()
                answer = super().__call__(context)
                verify_runtime()
                return answer
        adapter = OwnedAdapter(port=port, model_id=config.model_alias, model_sha256=config.model_sha256,
                                   runtime_version=config.runtime_version, enabled=True,
                                   timeout_seconds=90 if protocol == 'attachment_decisions_v1' else 120,
                                   max_tokens=512 if protocol == "goods_description_lt_v1" else 256, api_key=key, connection_guard=connection_guard)
        evidence.update(state="running", process=owned, loopback_only=True, cpu_threads=2,
                        memory_limit_bytes=memory_limit, cpu_seconds=600)
        _write_evidence(folder, evidence)
        adapter.runtime_evidence = json.loads(json.dumps(evidence))
        yield adapter
        if not _owned(process, owned):
            raise LocalRuntimeError("local_model_process_identity_changed")
        if _snapshot(os.fstat(binary_fd)) != binary_snapshot or _snapshot(os.fstat(model_fd)) != model_snapshot:
            raise LocalRuntimeError("pinned_file_changed_during_batch")
    finally:
        try:
            if process is not None and process.poll() is None:
                # Bootstrap may have exec'd between the last poll and cleanup;
                # accept that one expected exe transition only for the same start.
                current = _identity(process)
                if (owned and current and current["pid"] == owned["pid"] and current["start"] == owned["start"]
                        and current["uid"] == owned["uid"] and current["pgid"] == owned["pgid"]
                        and current["exe"] in (str(binary), str(Path(sys.executable).resolve()))):
                    owned = current
                _stop(process, owned)
            evidence["state"] = "stopped" if process is not None and process.poll() is not None else "not_started"
            unchanged = ((binary_snapshot is None or _snapshot(os.fstat(binary_fd)) == binary_snapshot)
                         and (model_snapshot is None or _snapshot(os.fstat(model_fd)) == model_snapshot))
            evidence["pinned_files_unchanged"] = unchanged
            if folder:
                _write_evidence(folder, evidence)
            if not unchanged:
                raise LocalRuntimeError("pinned_file_changed_during_batch")
        finally:
            try:
                if keyfile is not None and key_inode is not None:
                    info = keyfile.lstat()
                    if (info.st_dev, info.st_ino) != key_inode or not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                        raise LocalRuntimeError("owned_key_identity_changed_no_delete")
                    keyfile.unlink()
            finally:
                for fd in (binary_fd, model_fd):
                    if fd is not None:
                        os.close(fd)
                try:
                    if shared_slot_entered:
                        shared_slot.__exit__(None, None, None)
                finally:
                    _SLOTS.release()


@contextmanager
def configured_local_model(*, protocol="attachment_decisions_v1"):
    role = _protocol_role(protocol)
    try:
        with local_model(runtime_from_environment(role), protocol=protocol) as adapter:
            yield adapter
    except (LocalRuntimeBusyError, LocalRuntimeRoleConfigError):
        raise
    except (LocalRuntimeError, OSError) as exc:
        raise LocalRuntimeRoleConfigError("local_model_runtime_unavailable:" + role) from exc


def _launch():
    # Separate disposable bootstrap avoids Python preexec_fn in a threaded worker.
    import ctypes
    import resource
    if sys.platform != "linux" or len(sys.argv) not in (6, 7, 8) or sys.argv[1] != "--launch":
        os._exit(125)
    parent, binary_fd = int(sys.argv[2]), int(sys.argv[3])
    args = json.loads(sys.argv[4])
    role = _protocol_role(sys.argv[5])
    profile = sys.argv[6] if len(sys.argv) >= 7 else "standard"
    if len(sys.argv) == 8:
        slot_fd = int(sys.argv[7])
        info = os.fstat(slot_fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
            os._exit(125)
        os.set_inheritable(slot_fd, True)
    memory_limit = _profile_budget(role, profile)[1]
    resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
    resource.setrlimit(resource.RLIMIT_CPU, (600, 600))
    os.nice(10)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != parent:
        os._exit(125)
    os.execve(f"/proc/self/fd/{binary_fd}", args, dict(os.environ))


if __name__ == "__main__":
    _launch()
