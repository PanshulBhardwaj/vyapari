"""Time-based one-time passwords (RFC 6238, as used by Google Authenticator, Microsoft
Authenticator, Authy) plus single-use recovery codes. Secrets are encrypted at rest."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings

PERIOD = 30
DIGITS = 6
WINDOW = 1  # accept the previous and next 30-second step for clock drift


def _fernet() -> Fernet:
    s = get_settings()
    key = s.mfa_encryption_key or base64.urlsafe_b64encode(hashlib.sha256(("mfa:" + s.jwt_secret).encode()).digest()).decode()
    return Fernet(key)


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF
    return str(value % 10 ** DIGITS).zfill(DIGITS)


def current_code(secret: str, at: float | None = None) -> str:
    return _code(secret, int((at or time.time()) // PERIOD))


def verify(secret: str, code: str, last_counter: int | None, at: float | None = None) -> int | None:
    """Return the matched time-step counter, or None. A counter at or before last_counter is
    rejected, so an intercepted code cannot be replayed within its 30-second window."""
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != DIGITS:
        return None
    now = int((at or time.time()) // PERIOD)
    for c in range(now - WINDOW, now + WINDOW + 1):
        if last_counter is not None and c <= last_counter:
            continue
        if hmac.compare_digest(_code(secret, c), code):
            return c
    return None


def otpauth_uri(secret: str, account: str) -> str:
    issuer = get_settings().mfa_issuer
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"


def new_recovery_codes(n: int = 10) -> list[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alike characters
    return ["".join(secrets.choice(alphabet) for _ in range(4)) + "-" + "".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(n)]


def hash_recovery(code: str) -> str:
    return hashlib.sha256(code.strip().lower().replace(" ", "").encode()).hexdigest()
