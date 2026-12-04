"""Password hashing (Argon2id) and JWT access tokens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

_hasher = PasswordHasher()  # Argon2id with library defaults (RFC 9106 low-memory profile)

ROLE_RANK = {"viewer": 0, "analyst": 1, "admin": 2}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# A real hash of a random string, verified against when the user does not
# exist, so login timing does not reveal which e-mail addresses are registered.
DUMMY_HASH = _hasher.hash("geoheat-timing-equaliser")


def create_access_token(user_id: int, role: str) -> tuple[str, int]:
    s = get_settings()
    expires_in = s.access_token_expire_minutes * 60
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
        "iss": "geoheat",
    }
    return jwt.encode(payload, s.secret_key, algorithm=s.jwt_algorithm), expires_in


def decode_access_token(token: str) -> dict:
    s = get_settings()
    return jwt.decode(
        token, s.secret_key, algorithms=[s.jwt_algorithm], issuer="geoheat",
        options={"require": ["exp", "sub", "iss"]},
    )
