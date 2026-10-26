"""Accounts: password hashing, sessions and the sign-in throttle.

Design choices (each one answers a specific attack):

- Passwords are hashed with Argon2id (argon2-cffi defaults, the OWASP
  recommendation): slow and memory-hard, so a stolen users table cannot be
  brute-forced cheaply. Each hash carries its own salt and parameters, and a
  hash made with older parameters is upgraded at the next sign-in.
- A session is a 256-bit random token in an HttpOnly cookie. JavaScript
  cannot read it, so a script injected into the page cannot steal it. Only
  its SHA-256 is stored: a leaked sessions table opens no account. A plain
  hash is enough here (unlike passwords), because the token is random and
  long, so there is nothing to guess.
- SameSite=Lax on the cookie: another site cannot make the browser send it
  with a POST, which blocks cross-site request forgery on every state-changing
  route without a separate CSRF token.
- Unknown email and wrong password give the same answer, after the same
  work (a dummy hash is verified for an unknown email), so sign-in does not
  reveal who has an account.
- Repeated failures on one address are throttled (5 per 15 minutes), so a
  password cannot be guessed online. The counter lives in memory: one API
  process, and a restart only resets a limit, it never opens an account.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

COOKIE_NAME = "km_session"
SESSION_DAYS = 30
PASSWORD_MIN = 8          # NIST SP 800-63B: at least 8, no composition rules
PASSWORD_MAX = 128        # bounds the hashing work an attacker can request
EMAIL_MAX = 254

MAX_FAILURES = 5
FAILURE_WINDOW_S = 15 * 60

_hasher = PasswordHasher()
# Verified when the email is unknown, so both cases take the same time.
_DUMMY_HASH = _hasher.hash("not a real password")

# Deliberately loose: one @, something before, a dot after. The real check of
# an address is a message sent to it, which is out of scope (no mail server).
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class User:
    id: int
    email: str
    role: str
    language: str | None
    created_at: datetime

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


USER_COLUMNS = "id, email, role, language, created_at"


# ---------------------------------------------------------------- input rules

def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_problem(email: str) -> str | None:
    """Why the address is refused, or None."""
    if len(email) > EMAIL_MAX or not _EMAIL.match(email):
        return "Enter a valid email address"
    return None


def password_problem(password: str, email: str) -> str | None:
    """Why the password is refused, or None."""
    if len(password) < PASSWORD_MIN:
        return f"Use at least {PASSWORD_MIN} characters"
    if len(password) > PASSWORD_MAX:
        return f"Use at most {PASSWORD_MAX} characters"
    if password.strip().lower() == email:
        return "Do not use your email address as the password"
    return None


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Check a password; stored None (unknown email) still costs one verification."""
    try:
        return _hasher.verify(stored or _DUMMY_HASH, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored: str) -> bool:
    return _hasher.check_needs_rehash(stored)


# ---------------------------------------------------------------- sessions

def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def create_session(conn, user_id: int) -> str:
    """Open a session for the user; return the token for the cookie."""
    token = new_token()
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    conn.execute("INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (%s, %s, %s)",
                 (user_id, token_hash(token), expires))
    # Expired sessions of this user are removed here, so the table stays small
    # without a cleanup job.
    conn.execute("DELETE FROM sessions WHERE user_id = %s AND expires_at < now()", (user_id,))
    conn.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user_id,))
    return token


def user_for_token(conn, token: str | None) -> User | None:
    """The user of a valid, unexpired session, or None."""
    if not token:
        return None
    row = conn.execute(
        f"UPDATE sessions s SET last_seen_at = now() FROM users u "
        f"WHERE s.token_hash = %s AND s.expires_at > now() AND u.id = s.user_id "
        f"RETURNING {', '.join('u.' + c for c in USER_COLUMNS.split(', '))}",
        (token_hash(token),)).fetchone()
    return User(*row) if row else None


def end_session(conn, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash(token),))


# ---------------------------------------------------------------- throttle

class Throttle:
    """Failed sign-ins per email over a sliding window."""

    def __init__(self, limit: int = MAX_FAILURES, window_s: float = FAILURE_WINDOW_S,
                 clock=time.monotonic):
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque[float]:
        q = self._failures[key]
        cutoff = self.clock() - self.window_s
        while q and q[0] <= cutoff:
            q.popleft()
        return q

    def retry_after(self, key: str) -> int:
        """Seconds to wait before trying again; 0 when allowed."""
        with self._lock:
            q = self._recent(key)
            if len(q) < self.limit:
                return 0
            return max(1, int(q[0] + self.window_s - self.clock()) + 1)

    def failed(self, key: str) -> None:
        with self._lock:
            self._recent(key).append(self.clock())

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


throttle = Throttle()
