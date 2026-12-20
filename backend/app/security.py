"""Password hashing, signed access tokens, and bounded local login throttling."""
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

import jwt

# OWASP scrypt configuration: 32 MiB memory, r=8, p=3.
_N, _R, _P = 2**15, 8, 3
_PREFIX = f"scrypt${_N}${_R}${_P}"
_HASH_FORMAT = re.compile(r"scrypt\$32768\$8\$3\$([0-9a-f]{32})\$([0-9a-f]{64})")
_HASH_SLOTS = threading.BoundedSemaphore(2)
_DUMMY_SALT = bytes(16)
_DUMMY_DIGEST = bytes(32)
ISSUER = "stationery-billing"
AUDIENCE = "stationery-billing-api"
TOKEN_SECONDS = 1800


class SecurityConfigurationError(RuntimeError):
    pass


class SecurityBusyError(RuntimeError):
    pass


class InvalidAccessToken(Exception):
    pass


def signing_key() -> bytes:
    value = os.environ.get("STATIONERY_AUTH_SECRET", "")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise SecurityConfigurationError(
            "STATIONERY_AUTH_SECRET must contain 64 random hexadecimal characters"
        )
    return bytes.fromhex(value)


def validate_auth_configuration() -> None:
    signing_key()


def _derive(password: str, salt: bytes) -> bytes:
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise ValueError("Invalid password length")
    if not _HASH_SLOTS.acquire(blocking=False):
        raise SecurityBusyError("Authentication temporarily busy")
    try:
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P,
            maxmem=64 * 1024 * 1024, dklen=32,
        )
    finally:
        _HASH_SLOTS.release()


def hash_password(password: str) -> str:
    if not 15 <= len(password) <= 128:
        raise ValueError("Password must have 15 to 128 characters")
    salt = secrets.token_bytes(16)
    return f"{_PREFIX}${salt.hex()}${_derive(password, salt).hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    # Missing/malformed credentials do equivalent expensive work with a dummy
    # digest; never accept a dummy result. Fixed parameters prevent hash-based DoS.
    match = _HASH_FORMAT.fullmatch(stored_hash) if isinstance(stored_hash, str) else None
    salt, digest = (
        (bytes.fromhex(match[1]), bytes.fromhex(match[2]))
        if match else (_DUMMY_SALT, _DUMMY_DIGEST)
    )
    candidate = _derive(password, salt)
    valid = hmac.compare_digest(candidate, digest)
    return bool(match and valid)


def credential_version(password_hash: str, key: bytes) -> str:
    # Never expose the password hash itself in a readable JWT payload.
    return hmac.new(key, b"stationery-credential-v1\0" + password_hash.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def create_access_token(user: dict) -> str:
    key = signing_key()
    now = datetime.now(timezone.utc)
    return jwt.encode({
        "sub": str(user["id"]), "role": user["role"],
        "cv": credential_version(user["password_hash"], key),
        "iss": ISSUER, "aud": AUDIENCE, "iat": now, "nbf": now,
        "exp": now + timedelta(seconds=TOKEN_SECONDS),
        "jti": secrets.token_hex(16),
    }, key, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    key = signing_key()
    if not isinstance(token, str) or len(token) > 4096:
        raise InvalidAccessToken("Invalid access token")
    try:
        payload = jwt.decode(
            token, key, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
            options={"require": ["sub", "role", "cv", "iss", "aud", "iat", "nbf", "exp", "jti"],
                     "strict_aud": True},
        )
        sub = payload["sub"]
        if not isinstance(sub, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", sub):
            raise ValueError("Invalid subject")
        if int(sub) > 18446744073709551615 or payload["role"] not in ("admin", "cashier"):
            raise ValueError("Invalid subject or role")
        if not isinstance(payload["cv"], str) or not re.fullmatch(r"[0-9a-f]{64}", payload["cv"]):
            raise ValueError("Invalid credential version")
        return payload
    except (jwt.InvalidTokenError, TypeError, ValueError, OverflowError) as exc:
        raise InvalidAccessToken("Invalid access token") from exc


class LoginLimiter:
    """Bounded, per-process attempt limits (not a distributed rate limiter)."""
    def __init__(self, window=60.0, capacity=4096):
        self.window = window
        self.capacity = capacity
        self.entries = OrderedDict()
        self.lock = threading.Lock()

    def allow(self, username: str, ip: str) -> bool:
        now = time.monotonic()
        keys = (("all", 100), ("ip:" + ip, 20), ("user:" + username, 5))
        with self.lock:
            # Entries are insertion ordered, with fixed expiration windows.
            while self.entries:
                first = next(iter(self.entries))
                if self.entries[first][0] > now:
                    break
                self.entries.popitem(last=False)
            for key, limit in keys:
                if key in self.entries and self.entries[key][1] >= limit:
                    return False
            missing = sum(key not in self.entries for key, _ in keys)
            if len(self.entries) + missing > self.capacity:
                return False
            for key, _ in keys:
                expires, count = self.entries.get(key, (now + self.window, 0))
                self.entries[key] = (expires, count + 1)
            return True


login_limiter = LoginLimiter()
