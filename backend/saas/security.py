from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from typing import Any

import jwt
from Crypto.Cipher import AES

from saas.config import (
    ACCESS_TOKEN_TTL_SECONDS,
    JWT_ALGORITHM,
    JWT_SECRET,
    REFRESH_TOKEN_TTL_SECONDS,
    SESSION_ENC_KEY,
)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n_s, r_s, p_s, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_access_token(
    user_id: str,
    tenant_id: str,
    role: str,
    email: str,
    *,
    extra_claims: dict[str, Any] | None = None,
    ttl_seconds: int | None = None,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": user_id,
        "tid": tenant_id,
        "role": role,
        "email": email,
        "type": "access",
        "iat": now,
        "exp": now + int(ttl_seconds or ACCESS_TOKEN_TTL_SECONDS),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def create_refresh_token(user_id: str, tenant_id: str) -> tuple[str, str, int]:
    jti = secrets.token_hex(16)
    now = int(time.time())
    exp = now + REFRESH_TOKEN_TTL_SECONDS
    payload: dict[str, Any] = {
        "sub": user_id,
        "tid": tenant_id,
        "jti": jti,
        "type": "refresh",
        "iat": now,
        "exp": exp,
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return token, jti, exp


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("Unexpected token type")
    return payload


def _aes_key() -> bytes:
    return hashlib.sha256(SESSION_ENC_KEY.encode("utf-8")).digest()


def encrypt_secret_bytes(raw: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    cipher = AES.new(_aes_key(), AES.MODE_GCM, nonce=nonce)
    ciphertext, tag = cipher.encrypt_and_digest(raw)
    return b"v1" + nonce + tag + ciphertext


def decrypt_secret_bytes(blob: bytes) -> bytes:
    if len(blob) < 30 or blob[:2] != b"v1":
        raise ValueError("Invalid encrypted payload")
    nonce = blob[2:14]
    tag = blob[14:30]
    ciphertext = blob[30:]
    cipher = AES.new(_aes_key(), AES.MODE_GCM, nonce=nonce)
    return cipher.decrypt_and_verify(ciphertext, tag)
