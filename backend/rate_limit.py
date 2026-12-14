"""Per-user rate limits (SlowAPI, in-memory storage) for the API.

Each app gets its own `Limiter` (built from the settings passed to `create_app`), so counts never
leak between apps or tests. Limits are read lazily from settings via callables.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from backend.auth import decode_token
from backend.config import Settings
from backend.models import ErrorResponse

logger = logging.getLogger("twelfthman.rate_limit")


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return None


def rate_limit_key(request: Request) -> str:
    """`user:<sub>` for a valid bearer token, else `ip:<remote address>`. Never raises."""
    try:
        token = _bearer_token(request)
        if token is not None:
            return f"user:{decode_token(token).sub}"
    except Exception:  # bad, expired or forged token: key by IP, auth rejects it separately
        pass
    return f"ip:{get_remote_address(request)}"


def ip_key(request: Request) -> str:
    return f"ip:{get_remote_address(request)}"


def build_limiter(settings: Settings) -> Limiter:
    return Limiter(
        key_func=rate_limit_key,
        headers_enabled=True,
        enabled=settings.rate_limit_enabled,
    )


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> Response:
    body = ErrorResponse(detail=f"Rate limit exceeded: {exc.detail}", code="RATE_LIMITED")
    response = JSONResponse(body.model_dump(), status_code=429)
    view_limit = getattr(request.state, "view_rate_limit", None)
    if view_limit is not None:
        response = request.app.state.limiter._inject_headers(response, view_limit)
    if "Retry-After" not in response.headers:  # pragma: no cover - safety net
        response.headers["Retry-After"] = "60"
    return response


def install_rate_limit(app: FastAPI, limiter: Limiter) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)  # type: ignore[arg-type]


def limit_gate(limiter: Limiter, limit_value, scope: str, *, skip_paths: frozenset[str] = frozenset()):
    """Build a FastAPI dependency that applies one SlowAPI limit (all routes share `scope`).

    Used instead of `SlowAPIMiddleware` (which cannot resolve handlers behind
    `include_router` in this FastAPI) for the default limit, and instead of the decorator for
    the SSE endpoint (an async generator, which SlowAPI's wrapper would turn into a plain
    function).
    """

    @limiter.shared_limit(limit_value, scope=scope)
    def _gate(request: Request, response: Response) -> None:
        return None

    async def dependency(request: Request, response: Response) -> None:
        if request.url.path in skip_paths:
            return
        _gate(request=request, response=response)

    return dependency
