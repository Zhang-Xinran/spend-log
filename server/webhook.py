"""Plaid webhooks: Plaid tells the server when a bank has new transactions.

The webhook address has to be reachable without signing in, so every request
is checked before it is trusted (https://plaid.com/docs/api/webhooks/webhook-verification/):
the Plaid-Verification header is a JWT signed by Plaid with ES256, its key is
fetched from Plaid, it must be under 5 minutes old, and it must carry the
SHA-256 of the exact request body.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

import plaid_client

log = logging.getLogger("spend-log.webhook")

MAX_AGE = 5 * 60
_keys: dict[str, ec.EllipticCurvePublicKey] = {}
_lookups: list[float] = []  # times of key lookups, to cap them
_lock = threading.Lock()


def url() -> str | None:
    return os.getenv("PLAID_WEBHOOK_URL") or None


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _key(kid: str) -> ec.EllipticCurvePublicKey | None:
    with _lock:
        if kid in _keys:
            return _keys[kid]
        # Anyone can call the webhook address; don't let them make us call Plaid nonstop.
        now = time.time()
        _lookups[:] = [t for t in _lookups if now - t < 3600]
        if len(_lookups) >= 20:
            return None
        _lookups.append(now)
    try:
        jwk = plaid_client.webhook_verification_key(kid)
    except plaid_client.PlaidError as e:
        log.warning("Webhook key lookup failed: %s", e)
        return None
    if jwk.get("expired_at") or jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
        return None
    key = ec.EllipticCurvePublicNumbers(
        int.from_bytes(_b64(jwk["x"]), "big"), int.from_bytes(_b64(jwk["y"]), "big"), ec.SECP256R1()
    ).public_key()
    with _lock:
        _keys[kid] = key
    return key


def verify(token: str | None, body: bytes) -> bool:
    """True only if this request really came from Plaid."""
    if not token or token.count(".") != 2 or len(token) > 4000:
        return False
    try:
        h64, p64, s64 = token.split(".")
        header = json.loads(_b64(h64))
        if header.get("alg") != "ES256" or not isinstance(header.get("kid"), str) or len(header["kid"]) > 100:
            return False
        key = _key(header["kid"])
        if key is None:
            return False
        sig = _b64(s64)
        if len(sig) != 64:
            return False
        der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
        key.verify(der, f"{h64}.{p64}".encode(), ec.ECDSA(hashes.SHA256()))
        claims = json.loads(_b64(p64))
        if abs(time.time() - float(claims.get("iat", 0))) > MAX_AGE:
            return False
        return hmac.compare_digest(str(claims.get("request_body_sha256", "")),
                                   hashlib.sha256(body).hexdigest())
    except (ValueError, TypeError, KeyError, InvalidSignature):
        return False
