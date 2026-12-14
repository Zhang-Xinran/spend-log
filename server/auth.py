"""Password sign-in for Spend Log.

One owner, one password (APP_PASSWORD). Signing in sets a session cookie that
lasts SESSION_DAYS. The cookie is an HMAC over its expiry, keyed with
SESSION_SECRET and the password, so changing either signs every device out.

Wrong passwords are rate limited per client and overall, which keeps guessing
impractical even from many addresses. Limits are in memory: this app runs as a
single server process.
"""

import hashlib
import hmac
import os
import secrets
import threading
import time

COOKIE = "spendlog_session"
SESSION_DAYS = 90

PER_CLIENT = (5, 15 * 60)  # at most 5 wrong passwords per client per 15 minutes
OVERALL = (20, 60 * 60)  # and 20 in total per hour, from anywhere

_lock = threading.Lock()
_failures: dict[str, list[float]] = {}


def password() -> str:
    # APP_PASSCODE is the older name for the same setting.
    return os.getenv("APP_PASSWORD") or os.getenv("APP_PASSCODE") or ""


def enabled() -> bool:
    return bool(password())


def _key() -> bytes:
    secret = os.getenv("SESSION_SECRET")
    if not secret:
        # Without a fixed secret, sessions last until the server restarts.
        secret = os.environ.setdefault("SESSION_SECRET", secrets.token_hex(32))
    return hashlib.sha256(f"{secret}\0{password()}".encode()).digest()


def _sign(expires: int) -> str:
    return hmac.new(_key(), f"v1.{expires}".encode(), hashlib.sha256).hexdigest()


def new_session() -> tuple[str, int]:
    """Return a cookie value and its lifetime in seconds."""
    max_age = SESSION_DAYS * 86400
    expires = int(time.time()) + max_age
    return f"{expires}.{_sign(expires)}", max_age


def valid_session(value: str | None) -> bool:
    if not value or "." not in value:
        return False
    expires, sig = value.split(".", 1)
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(sig, _sign(int(expires)))


def _recent(key: str, window: int, now: float) -> list[float]:
    times = [t for t in _failures.get(key, []) if now - t < window]
    _failures[key] = times
    return times


def retry_after(client: str) -> int:
    """Seconds this client must wait before trying again, or 0."""
    now = time.time()
    with _lock:
        waits = []
        for key, (limit, window) in ((client, PER_CLIENT), ("*", OVERALL)):
            times = _recent(key, window, now)
            if len(times) >= limit:
                waits.append(int(times[0] + window - now) + 1)
        return max(waits, default=0)


def check_password(client: str, given: str) -> bool:
    ok = hmac.compare_digest(given.encode(), password().encode())
    if not ok:
        now = time.time()
        with _lock:
            for key in (client, "*"):
                _failures.setdefault(key, []).append(now)
    return ok
