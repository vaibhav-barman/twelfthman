"""Protocol for the (mock) fantasy operator. Every write needs a human-approval token."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from backend.models import ApprovalToken, Contest, ContestEntry, OperatorReceipt


@runtime_checkable
class OperatorAdapter(Protocol):
    def list_contests(self) -> list[Contest]: ...

    def get_wallet(self, user_id: str) -> float: ...

    def list_entries(self, user_id: str) -> list[ContestEntry]: ...

    def place_entry(
        self,
        user_id: str,
        contest_id: str,
        *,
        approval: ApprovalToken,
        proposal_id: str,
        team_credits_used: float = 0.0,
    ) -> OperatorReceipt: ...

    def submit_lineup_change(
        self,
        user_id: str,
        out_id: str,
        in_id: str,
        *,
        approval: ApprovalToken,
        proposal_id: str,
    ) -> OperatorReceipt: ...

    def set_captain(
        self,
        user_id: str,
        captain_id: str | None,
        vice_captain_id: str | None,
        *,
        approval: ApprovalToken,
        proposal_id: str,
    ) -> OperatorReceipt: ...

    def reset(self) -> None: ...
