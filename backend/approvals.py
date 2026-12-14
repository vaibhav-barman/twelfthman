"""Human-approval tokens: HMAC-signed, short-lived and single use.

Only the API handlers in backend/main.py mint tokens (after the human clicks approve/confirm).
The operator adapter verifies a token before every write, so nothing the agent does can write.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from backend.config import get_settings
from backend.models import ApprovalToken

ApprovalAction = str


class ApprovalError(Exception):
    """The approval token is missing, tampered, expired, reused or for another action."""


_SECRET = secrets.token_bytes(32)  # per process: tokens do not survive a restart
_lock = threading.Lock()
_consumed: dict[str, datetime] = {}  # nonce -> expiry, pruned lazily


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_clock: Callable[[], datetime] = _utcnow


def set_clock(clock: Callable[[], datetime] | None) -> None:
    """Inject a clock for tests; None restores the real one."""
    global _clock
    _clock = clock or _utcnow


def _sign(action: str, user_id: str, proposal_id: str, expires_at: datetime, nonce: str) -> str:
    msg = "|".join([action, user_id, proposal_id, expires_at.isoformat(), nonce]).encode()
    return hmac.new(_SECRET, msg, hashlib.sha256).hexdigest()


def mint_approval(action: str, user_id: str, proposal_id: str) -> ApprovalToken:
    now = _clock()
    expires_at = now + timedelta(seconds=get_settings().approval_token_ttl_seconds)
    nonce = secrets.token_hex(16)
    sig = _sign(action, user_id, proposal_id, expires_at, nonce)
    with _lock:
        for n in [n for n, exp in _consumed.items() if exp < now]:
            del _consumed[n]
    return ApprovalToken(
        token=f"{nonce}.{sig}",
        action=action,  # type: ignore[arg-type]
        user_id=user_id,
        proposal_id=proposal_id,
        expires_at=expires_at,
    )


def verify_approval(
    token: ApprovalToken | None, action: str, user_id: str, proposal_id: str
) -> None:
    """Raise ApprovalError unless the token is valid for exactly this write. Consumes it."""
    if token is None:
        raise ApprovalError("Human approval is required for this write.")
    nonce, _, sig = token.token.partition(".")
    expected = _sign(token.action, token.user_id, token.proposal_id, token.expires_at, nonce)
    if not nonce or not hmac.compare_digest(sig, expected):
        raise ApprovalError("Approval token is invalid.")
    if token.action != action or token.user_id != user_id or token.proposal_id != proposal_id:
        raise ApprovalError("Approval token does not match this action, user or proposal.")
    now = _clock()
    if now >= token.expires_at:
        raise ApprovalError("Approval token has expired.")
    with _lock:
        if nonce in _consumed:
            raise ApprovalError("Approval token was already used.")
        _consumed[nonce] = token.expires_at
