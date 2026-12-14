from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Deque


_lock = RLock()
_rate_windows: dict[str, Deque[datetime]] = defaultdict(deque)
_login_failures: dict[str, Deque[datetime]] = defaultdict(deque)


def _prune(queue: Deque[datetime], window_seconds: int, now: datetime) -> None:
    cutoff = now - timedelta(seconds=window_seconds)
    while queue and queue[0] < cutoff:
        queue.popleft()


def hit_rate_limit(*, bucket: str, limit: int, window_seconds: int, now: datetime | None = None) -> bool:
    ts = now or datetime.now(timezone.utc)
    with _lock:
        q = _rate_windows[bucket]
        _prune(q, window_seconds, ts)
        if len(q) >= limit:
            return True
        q.append(ts)
        return False


def register_login_failure(ip: str, *, window_seconds: int = 600, now: datetime | None = None) -> None:
    ts = now or datetime.now(timezone.utc)
    with _lock:
        q = _login_failures[ip]
        _prune(q, window_seconds, ts)
        q.append(ts)


def clear_login_failures(ip: str) -> None:
    with _lock:
        _login_failures.pop(ip, None)


def is_login_blocked(
    ip: str,
    *,
    limit: int = 5,
    window_seconds: int = 600,
    now: datetime | None = None,
) -> bool:
    ts = now or datetime.now(timezone.utc)
    with _lock:
        q = _login_failures[ip]
        _prune(q, window_seconds, ts)
        return len(q) >= limit
