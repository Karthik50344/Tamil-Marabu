"""Password hashing (Argon2id) and JWT helpers. Tokens/secrets are never logged."""
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError

_hasher = PasswordHasher(type=Type.ID, time_cost=3, memory_cost=64 * 1024, parallelism=2)
# Verified against when the account does not exist, so login timing doesn't reveal account existence.
_DUMMY_HASH = _hasher.hash("timing-equalisation-placeholder")

ACCESS = "access"
REFRESH = "refresh"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def validate_password_strength(password: str) -> list[str]:
    problems = []
    if len(password) < 10:
        problems.append("Password must be at least 10 characters long")
    if len(password) > 128:
        problems.append("Password must be at most 128 characters long")
    if password.lower() == password or password.upper() == password:
        problems.append("Password must mix upper and lower case letters")
    if not any(c.isdigit() for c in password):
        problems.append("Password must contain a digit")
    return problems


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def random_token() -> str:
    return secrets.token_urlsafe(48)


@dataclass(frozen=True)
class TokenClaims:
    sub: uuid.UUID
    type: str
    jti: str
    exp: datetime
    family: uuid.UUID | None = None
    token_version: int = 0


def _encode(payload: dict[str, Any]) -> str:
    s = get_settings()
    return jwt.encode(payload, s.jwt_secret_key, algorithm=s.jwt_algorithm)


def create_access_token(user_id: uuid.UUID, token_version: int = 0) -> tuple[str, datetime]:
    s = get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=s.jwt_access_token_expire_minutes)
    token = _encode({"sub": str(user_id), "type": ACCESS, "jti": uuid.uuid4().hex, "tv": token_version, "iat": now, "exp": exp})
    return token, exp


def create_refresh_token(user_id: uuid.UUID, family: uuid.UUID, jti: str | None = None) -> tuple[str, str, datetime]:
    s = get_settings()
    now = datetime.now(UTC)
    exp = now + timedelta(days=s.jwt_refresh_token_expire_days)
    jti = jti or uuid.uuid4().hex
    token = _encode({"sub": str(user_id), "type": REFRESH, "jti": jti, "fam": str(family), "iat": now, "exp": exp})
    return token, jti, exp


def decode_token(token: str, expected_type: str) -> TokenClaims:
    s = get_settings()
    try:
        data = jwt.decode(
            token, s.jwt_secret_key, algorithms=[s.jwt_algorithm],
            options={"require": ["exp", "sub", "type", "jti"]},
        )
        if data["type"] != expected_type:
            raise UnauthorizedError("Invalid token type", code="INVALID_TOKEN")
        return TokenClaims(
            sub=uuid.UUID(data["sub"]), type=data["type"], jti=data["jti"],
            exp=datetime.fromtimestamp(data["exp"], UTC),
            family=uuid.UUID(data["fam"]) if data.get("fam") else None,
            token_version=int(data.get("tv", 0)),
        )
    except jwt.ExpiredSignatureError as e:
        raise UnauthorizedError("Token has expired", code="TOKEN_EXPIRED") from e
    except (jwt.InvalidTokenError, ValueError, KeyError) as e:
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN") from e
