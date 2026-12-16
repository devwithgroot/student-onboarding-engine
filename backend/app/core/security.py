"""Small, dependency-free crypto helpers.

- Passwords: PBKDF2-HMAC-SHA256 with per-user salt.
- Session tokens: HMAC-signed JSON (same idea as a JWT, without the algorithm-confusion surface).
- Opaque link tokens: 256-bit random values; only their SHA-256 hash is persisted.
"""

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime

from app.core.errors import Unauthorized

_PBKDF2_ROUNDS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, rounds, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(rounds))
    return hmac.compare_digest(digest.hex(), digest_hex)


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_access_code() -> str:
    # Human-typeable student login code; unambiguous alphabet (no 0/O, 1/I).
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def sign_session(claims: dict, secret: str, expires_at: datetime) -> str:
    body = dict(claims, exp=int(expires_at.timestamp()))
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_session(token: str, secret: str, now: datetime) -> dict:
    try:
        payload, sig = token.split(".")
    except ValueError as exc:
        raise Unauthorized("Malformed token") from exc
    expected = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise Unauthorized("Invalid token signature")
    claims = json.loads(_unb64(payload))
    if claims.get("exp", 0) < int(now.timestamp()):
        raise Unauthorized("Session expired")
    return claims


def verify_webhook_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
    """Razorpay signs the raw request body with HMAC-SHA256 (hex) in X-Razorpay-Signature."""
    if not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def sign_webhook(raw_body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
