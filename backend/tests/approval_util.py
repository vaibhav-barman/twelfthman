"""Test helpers: mint approval tokens the way backend/main.py does."""

from __future__ import annotations

from backend.approvals import mint_approval
from backend.models import ApprovalToken


def booking_token(user_id: str, proposal_id: str) -> ApprovalToken:
    return mint_approval("booking", user_id, proposal_id)


def swap_token(engine, user_id: str, out_id: str, in_id: str) -> ApprovalToken:
    return mint_approval("swap", user_id, engine.swap_proposal_id(user_id, out_id, in_id))
