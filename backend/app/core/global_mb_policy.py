"""Read only the fixed PUBLIC deployment designation, never .env or secrets.

The immutable release generation must manifest the exact policy bytes and place
this file, its parent chain and the policy under root ownership with no group or
other writes. Policy leaf must be read-only. Runtime checks below preserve that
trust boundary on every read; this is not user-controlled application input.
Missing/unsupported/invalid policy means NO global authority, including Windows.
"""
import json
import hashlib
import os
from pathlib import Path
import stat

POLICY_NAME = 'global_mb_principals.json'
BINDING_NAME = 'global_mb_principals.manifest.json'
MAX_POLICY_BYTES = 8192


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_uid, st.st_gid, st.st_mode,
            st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _root_directory(st):
    return stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022


def _leaf(st):
    return (stat.S_ISREG(st.st_mode) and st.st_uid == 0 and st.st_nlink == 1
            and not st.st_mode & 0o222 and 0 < st.st_size <= MAX_POLICY_BYTES)


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate_policy_key')
        result[key] = value
    return result


def _parse_policy(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_POLICY_BYTES:
        raise ValueError('policy_size')
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=_no_duplicate_keys)
    if (not isinstance(value, dict) or set(value) != {'schema', 'principals'}
            or value['schema'] != 'VM120_GLOBAL_MB_ADMIN_PRINCIPALS_V1'
            or not isinstance(value['principals'], list) or len(value['principals']) > 16):
        raise ValueError('policy_shape')
    ids, emails = set(), set()
    for p in value['principals']:
        if (not isinstance(p, dict) or set(p) != {'user_id', 'expected_role',
                'expected_normalized_email', 'expected_organization_client_id'}
                or type(p['user_id']) is not int or p['user_id'] < 1
                or type(p['expected_organization_client_id']) is not int
                or p['expected_organization_client_id'] < 1 or p['expected_role'] != 'admin'):
            raise ValueError('principal_shape')
        email = p['expected_normalized_email']
        if (not isinstance(email, str) or not 3 <= len(email) <= 255
                or email != email.strip().lower() or email.count('@') != 1
                or any(c.isspace() or ord(c) < 32 for c in email)
                or p['user_id'] in ids or email in emails):
            raise ValueError('principal_identity')
        ids.add(p['user_id']); emails.add(email)
    return value['principals']


def _read_fixed_policy():
    if os.name != 'posix' or not hasattr(os, 'O_NOFOLLOW'):
        return None
    # abspath preserves path components: resolving symlinks here would bypass
    # the NOFOLLOW directory walk. No caller-supplied path or fallback exists.
    folder = Path(os.path.abspath(__file__)).parent
    parts = folder.parts
    if not folder.is_absolute() or parts[0] != '/':
        return None
    directory_fds = []
    directory_records = []
    leaf_fds = []
    leaf_records = []
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open('/', flags); directory_fds.append(fd)
        root_stat = os.fstat(fd)
        if not _root_directory(root_stat):
            return None
        for component in parts[1:]:
            named = os.stat(component, dir_fd=fd, follow_symlinks=False)
            if not _root_directory(named):
                return None
            next_fd = os.open(component, flags, dir_fd=fd); directory_fds.append(next_fd)
            if _identity(named) != _identity(os.fstat(next_fd)):
                return None
            directory_records.append((fd, component, next_fd, named))
            fd = next_fd
        def read_leaf(name):
            # Called only for the two fixed constants below, never a request path.
            named = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not _leaf(named):
                raise ValueError('public_policy_leaf_untrusted')
            leaf_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            leaf_fds.append(leaf_fd)
            opened = os.fstat(leaf_fd)
            if not _leaf(opened) or _identity(named) != _identity(opened):
                raise ValueError('public_policy_leaf_cas')
            raw = bytearray()
            while len(raw) <= opened.st_size:
                chunk = os.read(leaf_fd, min(4096, opened.st_size + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
            if len(raw) != opened.st_size:
                raise ValueError('public_policy_leaf_size')
            leaf_records.append((name, leaf_fd, opened))
            return bytes(raw)
        binding_raw = read_leaf(BINDING_NAME)
        binding = json.loads(binding_raw.decode('utf-8'), object_pairs_hook=_no_duplicate_keys)
        if (not isinstance(binding, dict) or set(binding) != {'schema', 'policy_file', 'policy_sha256'}
                or binding['schema'] != 'VM120_GLOBAL_MB_POLICY_BINDING_V1'
                or binding['policy_file'] != POLICY_NAME
                or not isinstance(binding['policy_sha256'], str)
                or len(binding['policy_sha256']) != 64
                or any(c not in '0123456789abcdef' for c in binding['policy_sha256'])):
            return None
        raw = read_leaf(POLICY_NAME)
        if hashlib.sha256(raw).hexdigest() != binding['policy_sha256']:
            return None
        for name, leaf_fd, before in leaf_records:
            if (_identity(os.fstat(leaf_fd)) != _identity(before)
                    or _identity(os.stat(name, dir_fd=fd, follow_symlinks=False)) != _identity(before)):
                return None
        if _identity(os.fstat(directory_fds[0])) != _identity(root_stat):
            return None
        for parent_fd, component, child_fd, before in directory_records:
            if (_identity(os.fstat(child_fd)) != _identity(before)
                    or _identity(os.stat(component, dir_fd=parent_fd, follow_symlinks=False)) != _identity(before)):
                return None
        return raw
    finally:
        close_failed = False
        for fd in list(reversed(leaf_fds)) + list(reversed(directory_fds)):
            try:
                os.close(fd)
            except OSError:
                close_failed = True
        if close_failed:
            raise OSError('public_policy_fd_close_unknown')


def is_designated_global_mb_admin(actor):
    if (not actor or actor.is_active is not True
            or getattr(getattr(actor, 'role', None), 'name', None) != 'admin'
            or type(actor.id) is not int or type(actor.client_id) is not int
            or not isinstance(getattr(actor, 'email', None), str)):
        return False
    try:
        raw = _read_fixed_policy()
        if raw is None:
            return False
        principals = _parse_policy(raw)
        email = actor.email.strip().lower()
        return any(p['user_id'] == actor.id
                   and p['expected_organization_client_id'] == actor.client_id
                   and p['expected_normalized_email'] == email for p in principals)
    except (OSError, ValueError, UnicodeError, TypeError, KeyError):
        return False
