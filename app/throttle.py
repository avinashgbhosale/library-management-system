"""Slow down password guessing: repeated failures for one account lock sign-in for a while.

Only existing accounts are tracked, so the table cannot outgrow the member list, and an attempt
is counted before the password is checked, so parallel requests cannot slip past the limit.
"""

import threading
import time

MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60

_lock = threading.Lock()
_attempts: dict[int, tuple[int, float]] = {}


def start_attempt(user_id: int) -> int:
    """Count one attempt. Returns 0 if it may go ahead, else the seconds left on the lock."""
    with _lock:
        now = time.monotonic()
        count, last = _attempts.get(user_id, (0, now))
        left = last + LOCK_SECONDS - now
        if left <= 0:
            count = 0
        elif count >= MAX_FAILURES:
            return int(left) + 1
        _attempts[user_id] = (count + 1, now)
        return 0


def clear(user_id: int | None = None) -> None:
    with _lock:
        _attempts.clear() if user_id is None else _attempts.pop(user_id, None)
