"""Demo JWT auth: sign and verify HS256 bearer tokens, plus the FastAPI dependencies.

No passwords, registration or user database: `POST /auth/demo-login` hands out a token for one
of the seeded demo users. The user id used everywhere else comes from the verified token only.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.config import get_settings
from backend.models import AuthUser, TokenClaims, TokenResponse

ISSUER = "twelfthman"

_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def create_access_token(user_id: str, role: str = "user") -> TokenResponse:
    settings = get_settings()
    issued = datetime.now(timezone.utc)
    expires = issued + timedelta(minutes=settings.jwt_ttl_minutes)
    payload = {
        "sub": user_id,
        "role": role,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "iss": ISSUER,
    }
    token = jwt.encode(payload, settings.resolved_jwt_secret(), algorithm=settings.jwt_algorithm)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_at=expires,
        user_id=user_id,
        role=role,  # type: ignore[arg-type]
    )


def decode_token(token: str) -> TokenClaims:
    """Verify signature, expiry and issuer. Raises jwt.InvalidTokenError on any failure."""
    settings = get_settings()
    payload = jwt.decode(
        token,
        settings.resolved_jwt_secret(),
        algorithms=[settings.jwt_algorithm],
        issuer=ISSUER,
        options={"require": ["exp", "iat", "sub", "iss"]},
    )
    try:
        return TokenClaims.model_validate(payload)
    except ValueError as exc:  # e.g. an unknown role
        raise jwt.InvalidTokenError("Malformed token claims") from exc


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> AuthUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Not authenticated")
    try:
        claims = decode_token(credentials.credentials)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token has expired") from None
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid token") from None
    return AuthUser(user_id=claims.sub, role=claims.role)


def require_admin(user: AuthUser = Depends(current_user)) -> AuthUser:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return user
