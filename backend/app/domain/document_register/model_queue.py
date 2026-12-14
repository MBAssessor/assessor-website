"""One native model per Unix account, shared across API/worker processes.

Nonblocking, reentrant in the owning thread. Busy callers keep their existing
queued work; this resource lock does not replace PostgreSQL scheduler locks.
The model child inherits the descriptor so a dying parent cannot release the
slot while its model still occupies memory. Never unlink the live lock inode.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import sys
import threading

_LOCAL = threading.local()


def _open_slot():
    import pwd
    from app.domain.document_register.local_ai_runtime import _trusted_path, LocalRuntimeError
    home = _trusted_path(pwd.getpwuid(os.geteuid()).pw_dir, directory=True)
    # A fixed account-owned path, independent of model, role, request and HOME.
    root = home / '.assessor-model-queue'
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    root = _trusted_path(str(root), directory=True)
    info = root.stat()
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise LocalRuntimeError('model_queue_directory_permissions')
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fd = os.open('slot.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=directory)
        try:
            info = os.fstat(fd)
            linked = os.stat('slot.lock', dir_fd=directory, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                    or (info.st_dev, info.st_ino) != (linked.st_dev, linked.st_ino)):
                raise LocalRuntimeError('model_queue_lock_identity')
            return fd
        except BaseException:
            os.close(fd)
            raise
    finally:
        os.close(directory)


@contextmanager
def shared_model_slot():
    from app.domain.document_register.local_ai_runtime import LocalRuntimeError, LocalRuntimeBusyError
    if sys.platform != 'linux':
        raise LocalRuntimeError('model_queue_linux_required')
    pid = os.getpid()
    if getattr(_LOCAL, 'pid', None) == pid and getattr(_LOCAL, 'depth', 0):
        _LOCAL.depth += 1
    else:
        import fcntl
        fd = _open_slot()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            os.close(fd)
            raise LocalRuntimeBusyError('local_runtime_busy') from error
        except BaseException:
            os.close(fd)
            raise
        _LOCAL.pid, _LOCAL.fd, _LOCAL.depth = pid, fd, 1
    try:
        yield _LOCAL.fd
    finally:
        _LOCAL.depth -= 1
        if not _LOCAL.depth:
            fd = _LOCAL.fd
            del _LOCAL.fd
            # Close, never LOCK_UN: an inherited child may still own this exact
            # open file description after parent failure / exceptional cleanup.
            os.close(fd)
