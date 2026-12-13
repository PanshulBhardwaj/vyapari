"""Password hashing, tokens and rate limiting."""
import hashlib
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import get_settings

_ph = PasswordHasher()  # Argon2id with library defaults


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# Used to equalise timing when the email does not exist.
_DUMMY_HASH = _ph.hash("not-a-real-password-for-timing")


def dummy_verify() -> None:
    verify_password("x", _DUMMY_HASH)


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "typ": "access", "iat": now, "exp": now + timedelta(minutes=s.access_token_minutes), "jti": secrets.token_hex(8)}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def create_file_token(document_id: uuid.UUID, org_id: uuid.UUID, user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"doc": str(document_id), "org": str(org_id), "sub": str(user_id), "typ": "file", "iat": now, "exp": now + timedelta(seconds=s.file_link_seconds)}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_token(token: str, expected_type: str) -> dict:
    s = get_settings()
    data = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm], options={"require": ["exp", "sub", "typ"]})
    if data.get("typ") != expected_type:
        raise jwt.InvalidTokenError("wrong token type")
    return data


class RateLimiter:
    """Sliding-window limiter. Uses Redis when reachable so limits hold across workers;
    falls back to process memory (fine for a single dev process)."""

    def __init__(self):
        self._mem: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()
        self._redis = None
        url = get_settings().redis_url
        if url and get_settings().app_env != "test":
            try:
                import redis

                r = redis.Redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=0.5)
                r.ping()
                self._redis = r
            except Exception:
                self._redis = None

    def hit(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        """Record a hit. Returns True if allowed, False if over the limit."""
        now = time.time()
        if self._redis is not None:
            try:
                k = f"rl:{key}"
                pipe = self._redis.pipeline()
                pipe.zremrangebyscore(k, 0, now - window_seconds)
                pipe.zadd(k, {f"{now}:{secrets.token_hex(4)}": now})
                pipe.zcard(k)
                pipe.expire(k, window_seconds)
                count = pipe.execute()[2]
                return count <= limit
            except Exception:
                pass
        with self._lock:
            q = self._mem[key]
            while q and q[0] < now - window_seconds:
                q.popleft()
            q.append(now)
            return len(q) <= limit

    def reset(self):
        with self._lock:
            self._mem.clear()


rate_limiter = RateLimiter()
