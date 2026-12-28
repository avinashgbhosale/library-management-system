"""Slow down password guessing: repeated failures for one email lock sign-in for a while."""

import threading
import time

MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
_MAX_TRACKED = 10_000

_lock = threading.Lock()
_failures: dict[str, tuple[int, float]] = {}


def seconds_locked(email: str) -> int:
    with _lock:
        count, last = _failures.get(email, (0, 0.0))
        left = last + LOCK_SECONDS - time.monotonic()
        if left <= 0:
            _failures.pop(email, None)
            return 0
        return int(left) + 1 if count >= MAX_FAILURES else 0


def record_failure(email: str) -> None:
    with _lock:
        if email not in _failures and len(_failures) >= _MAX_TRACKED:
            _failures.pop(next(iter(_failures)))
        count, _ = _failures.get(email, (0, 0.0))
        _failures[email] = (count + 1, time.monotonic())


def clear(email: str | None = None) -> None:
    with _lock:
        _failures.clear() if email is None else _failures.pop(email, None)
