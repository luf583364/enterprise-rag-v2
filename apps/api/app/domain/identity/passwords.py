"""Versioned password hashing with no plaintext or reversible secrets.

Scrypt is available in Python's standard library and is deliberately used here
so the private-deployment baseline does not depend on an optional native wheel.
The encoded value carries all work parameters, allowing a future Argon2id
migration without changing the user table.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

_SCHEME = "scrypt"
_N = 2**14
_R = 8
_P = 5
_DKLEN = 32
_SALT_BYTES = 16
_MIN_PASSWORD_LENGTH = 8
_MAX_PASSWORD_LENGTH = 128


class PasswordPolicyError(ValueError):
    """Raised when a password cannot be accepted by the local policy."""


def hash_password(password: str) -> str:
    normalized = _validate_password(password)
    salt = os.urandom(_SALT_BYTES)
    derived = hashlib.scrypt(
        normalized.encode("utf-8"),
        salt=salt,
        n=_N,
        r=_R,
        p=_P,
        dklen=_DKLEN,
    )
    return "$".join(
        (
            _SCHEME,
            str(_N),
            str(_R),
            str(_P),
            _b64encode(salt),
            _b64encode(derived),
        )
    )


def verify_password(password: str, encoded: str) -> bool:
    if (
        not isinstance(password, str)
        or len(password) > _MAX_PASSWORD_LENGTH
        or not isinstance(encoded, str)
    ):
        return False
    try:
        scheme, n_raw, r_raw, p_raw, salt_raw, expected_raw = encoded.split("$", 5)
        if scheme != _SCHEME:
            return False
        n, r, p = int(n_raw), int(r_raw), int(p_raw)
        if not _valid_work_factors(n=n, r=r, p=p):
            return False
        salt = _b64decode(salt_raw)
        expected = _b64decode(expected_raw)
        if len(salt) < 16 or len(expected) != _DKLEN:
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
    except (TypeError, ValueError, UnicodeError):
        return False
    return hmac.compare_digest(actual, expected)


def password_needs_rehash(encoded: str) -> bool:
    """Upgrade the observed legacy profile without downgrading higher-memory hashes."""
    try:
        scheme, n, r, p, *_ = encoded.split("$")
        return scheme == _SCHEME and (int(n), int(r)) == (_N, _R) and int(p) < _P
    except (ValueError, TypeError):
        return False


def _validate_password(password: str) -> str:
    if not isinstance(password, str):
        raise PasswordPolicyError("password must be text")
    if len(password) < _MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(
            f"password must contain at least {_MIN_PASSWORD_LENGTH} characters"
        )
    if len(password) > _MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(
            f"password must contain at most {_MAX_PASSWORD_LENGTH} characters"
        )
    if not password.strip():
        raise PasswordPolicyError("password cannot contain only whitespace")
    return password


def _valid_work_factors(*, n: int, r: int, p: int) -> bool:
    return n >= 2**14 and n <= 2**20 and n & (n - 1) == 0 and 1 <= r <= 32 and 1 <= p <= 16


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.b64decode(value + padding, altchars=b"-_", validate=True)
