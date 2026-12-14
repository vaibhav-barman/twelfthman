"""In-memory mock operator seeded from mock_data.json. Synthetic; moves no real money."""

from __future__ import annotations

import copy
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from backend.approvals import verify_approval
from backend.config import get_settings
from backend.models import ApprovalToken, Contest, ContestEntry, OperatorReceipt


class MockOperator:
    def __init__(self, snapshot: dict[str, Any] | None = None) -> None:
        if snapshot is None:
            with get_settings().data_file_path.open("r", encoding="utf-8") as fh:
                snapshot = json.load(fh)
        self._pristine = copy.deepcopy(snapshot)
        self._lock = threading.RLock()
        self.receipts: list[OperatorReceipt] = []
        self._load()

    def _load(self) -> None:
        snap = copy.deepcopy(self._pristine)
        primary = snap["user"]["id"]
        self._contests = {c["id"]: Contest.model_validate(c) for c in snap["contests"]}
        # Seed entries belong to the primary user; everything else is keyed by user id.
        self._entries: dict[str, list[ContestEntry]] = {
            primary: [ContestEntry.model_validate(e) for e in snap["entries"]]
        }
        self._wallets = {primary: float(snap["user"]["wallet_balance"])}
        self._lineups = {primary: list(snap["saved_roster_ids"])}
        self._captains: dict[str, tuple[str | None, str | None]] = {
            primary: (
                next((p["id"] for p in snap["players"] if p.get("is_captain")), None),
                next((p["id"] for p in snap["players"] if p.get("is_vice_captain")), None),
            )
        }
        for extra in snap.get("additional_users", []):
            uid = extra["user"]["id"]
            self._entries[uid] = [ContestEntry.model_validate(e) for e in extra.get("entries", [])]
            self._wallets[uid] = float(extra["user"]["wallet_balance"])
            self._lineups[uid] = list(extra["saved_roster_ids"])
            self._captains[uid] = (extra.get("captain_id"), extra.get("vice_captain_id"))
        self.receipts = []

    def reset(self) -> None:
        with self._lock:
            self._load()

    # reads (deep copies out)
    def list_contests(self) -> list[Contest]:
        with self._lock:
            return [c.model_copy(deep=True) for c in self._contests.values()]

    def get_wallet(self, user_id: str) -> float:
        with self._lock:
            return self._wallets.get(user_id, 0.0)

    def list_entries(self, user_id: str) -> list[ContestEntry]:
        with self._lock:
            return [e.model_copy(deep=True) for e in self._entries.get(user_id, [])]

    def _receipt(
        self, action: Literal["swap", "booking", "captain"], user_id: str, message: str
    ) -> OperatorReceipt:
        r = OperatorReceipt(
            receipt_id=f"rcpt_{uuid.uuid4().hex[:10]}",
            action=action,
            user_id=user_id,
            status="accepted",
            message=message,
            created_at=datetime.now(timezone.utc),
        )
        self.receipts.append(r)
        return r.model_copy(deep=True)

    # writes: verify the approval first, then act
    def place_entry(
        self,
        user_id: str,
        contest_id: str,
        *,
        approval: ApprovalToken,
        proposal_id: str,
        team_credits_used: float = 0.0,
    ) -> OperatorReceipt:
        verify_approval(approval, "booking", user_id, proposal_id)
        with self._lock:
            contest = self._contests[contest_id]
            self._wallets[user_id] = round(
                self._wallets.get(user_id, 0.0) - contest.entry_fee, 2
            )
            contest.spots_filled += 1
            entry = ContestEntry(
                entry_id=f"ent_{uuid.uuid4().hex[:8]}",
                contest_id=contest.id,
                contest_name=contest.name,
                entry_fee=contest.entry_fee,
                team_credits_used=team_credits_used,
            )
            self._entries.setdefault(user_id, []).append(entry)
            return self._receipt(
                "booking", user_id, f"entry recorded by operator (mock): {entry.entry_id}"
            )

    def submit_lineup_change(
        self,
        user_id: str,
        out_id: str,
        in_id: str,
        *,
        approval: ApprovalToken,
        proposal_id: str,
    ) -> OperatorReceipt:
        verify_approval(approval, "swap", user_id, proposal_id)
        with self._lock:
            lineup = self._lineups.setdefault(user_id, [])
            if out_id in lineup:
                lineup[lineup.index(out_id)] = in_id
            cap, vc = self._captains.get(user_id, (None, None))
            self._captains[user_id] = (
                in_id if cap == out_id else cap,
                in_id if vc == out_id else vc,
            )
            return self._receipt(
                "swap", user_id, f"lineup change {out_id} -> {in_id} recorded by operator (mock)"
            )

    def set_captain(
        self,
        user_id: str,
        captain_id: str | None,
        vice_captain_id: str | None,
        *,
        approval: ApprovalToken,
        proposal_id: str,
    ) -> OperatorReceipt:
        verify_approval(approval, "captain", user_id, proposal_id)
        with self._lock:
            self._captains[user_id] = (captain_id, vice_captain_id)
            return self._receipt("captain", user_id, "captain choice recorded by operator (mock)")

    # test/inspection helpers
    def get_lineup(self, user_id: str) -> list[str]:
        with self._lock:
            return list(self._lineups.get(user_id, []))

    def get_captain(self, user_id: str) -> tuple[str | None, str | None]:
        with self._lock:
            return self._captains.get(user_id, (None, None))
