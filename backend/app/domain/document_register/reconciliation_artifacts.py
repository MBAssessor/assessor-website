"""Private, inert OCR geometry receipts; never replace any original/review."""
import hashlib
import json
import os
from pathlib import Path
import stat
from uuid import uuid4
from contextlib import contextmanager

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register.contracts import _uuid

MAX_BYTES = 500_000


def _invalid():
    raise packages.DeclarationAttachmentConflictError('document_reconciliation_artifact_invalid') from None


def _path(job, *, create=False):
    _uuid(job['job_id'])
    if any(type(job[key]) is not int or job[key] <= 0 for key in ('client_id', 'draft_id')):
        _invalid()
    root = packages.get_imap_storage_dir().absolute()
    if root.resolve() != root:
        _invalid()
    for ancestor in (root, *root.parents):
        if ancestor.is_symlink() or getattr(ancestor, 'is_junction', lambda: False)():
            _invalid()
    path = root
    for component in ('document_reconciliation_layouts', str(job['client_id']), str(job['draft_id']), job['job_id']):
        path = path / component
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or path.is_symlink()
                or getattr(path, 'is_junction', lambda: False)()
                or info.st_uid != getattr(os, 'getuid', lambda: info.st_uid)()
                or (os.name != 'nt' and info.st_mode & 0o077)):
            _invalid()
    return path / 'layout.json'


def _info(path):
    value = path.lstat()
    if (not stat.S_ISREG(value.st_mode) or path.is_symlink() or value.st_nlink != 1
            or value.st_uid != getattr(os, 'getuid', lambda: value.st_uid)()
            or not 0 < value.st_size <= MAX_BYTES
            or (os.name != 'nt' and value.st_mode & 0o077)):
        _invalid()
    return value


@contextmanager
def _parent(job, *, create=False):
    """Pin the validated private directory across final file operations."""
    path = _path(job, create=create)
    fd = None
    before = path.parent.lstat()
    try:
        if os.open in os.supports_dir_fd:
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0))
            opened = os.fstat(fd)
            if opened.st_ino != before.st_ino or opened.st_dev != before.st_dev:
                _invalid()
        yield path, fd
        after = path.parent.lstat()
        if after.st_ino != before.st_ino or after.st_dev != before.st_dev or path.parent.is_symlink():
            _invalid()
    finally:
        if fd is not None:
            os.close(fd)


def encode(layout):
    raw = json.dumps(layout, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    if not 0 < len(raw) <= MAX_BYTES:
        _invalid()
    return raw


def write(job, layout):
    raw = encode(layout)
    with _parent(job, create=True) as (path, directory):
        temporary = path.with_name('pending-' + str(uuid4()) + '.json')
        kwargs = {'dir_fd': directory} if directory is not None else {}
        fd = os.open(temporary.name if directory is not None else temporary,
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600, **kwargs)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            _info(temporary)
            # Publish a new immutable filename only; no previous receipt can be
            # replaced. Relative operations stay inside the pinned directory.
            if directory is not None:
                os.link(temporary.name, path.name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
                os.fsync(directory)
            else:
                os.link(temporary, path, follow_symlinks=False)
        finally:
            try:
                os.unlink(temporary.name if directory is not None else temporary, **kwargs)
            except FileNotFoundError:
                pass
        _info(path)
    return {'sha256': hashlib.sha256(raw).hexdigest(), 'size_bytes': len(raw)}


def read(job, receipt):
    if (type(receipt) is not dict or set(receipt) != {'sha256', 'size_bytes'}
            or type(receipt['size_bytes']) is not int or not 0 < receipt['size_bytes'] <= MAX_BYTES):
        _invalid()
    with _parent(job) as (path, directory):
        before = _info(path)
        kwargs = {'dir_fd': directory} if directory is not None else {}
        fd = os.open(path.name if directory is not None else path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0), **kwargs)
        with os.fdopen(fd, 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if opened.st_ino != before.st_ino or opened.st_dev != before.st_dev or opened.st_nlink != 1:
                _invalid()
            raw = stream.read(MAX_BYTES + 1)
            after_fd = os.fstat(stream.fileno())
        after = _info(path)
    fields = ('st_ino', 'st_dev', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
    if (any(getattr(before, key) != getattr(after, key) or getattr(opened, key) != getattr(after_fd, key) for key in fields)
            or len(raw) != receipt['size_bytes'] or hashlib.sha256(raw).hexdigest() != receipt['sha256']):
        _invalid()
    return json.loads(raw)
