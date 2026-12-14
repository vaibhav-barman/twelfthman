"""Synthetic repository backed by mock_data.json, held in memory."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from backend.config import get_settings
from backend.models import MatchInfo, Player, PlayingXIStatus, UserProfile


class SyntheticJsonRepository:
    """Implements match, user and roster repositories; reset() restores the file state."""

    def __init__(self, data_path: Path | None = None) -> None:
        self._data_path = data_path or get_settings().data_file_path
        with self._data_path.open("r", encoding="utf-8") as fh:
            self._pristine_raw: dict[str, Any] = json.load(fh)
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        import copy

        snap = copy.deepcopy(self._pristine_raw)
        self._users: dict[str, UserProfile] = {}
        self._rosters: dict[str, list[str]] = {}
        self._captains: dict[str, tuple[str | None, str | None]] = {}
        self._match = MatchInfo.model_validate(snap["match"])
        # Captain flags in the file belong to the primary user; they are per user, not per player.
        primary_cap = next((p["id"] for p in snap["players"] if p.get("is_captain")), None)
        primary_vc = next((p["id"] for p in snap["players"] if p.get("is_vice_captain")), None)
        for p in snap["players"]:
            p["is_captain"] = False
            p["is_vice_captain"] = False
        self._players: dict[str, Player] = {
            p["id"]: Player.model_validate(p) for p in snap["players"]
        }
        user = UserProfile.model_validate(snap["user"])
        self._users[user.id] = user
        self._rosters[user.id] = list(snap["saved_roster_ids"])
        self._captains[user.id] = (primary_cap, primary_vc)
        for extra in snap.get("additional_users", []):
            u = UserProfile.model_validate(extra["user"])
            self._users[u.id] = u
            self._rosters[u.id] = list(extra["saved_roster_ids"])
            self._captains[u.id] = (extra.get("captain_id"), extra.get("vice_captain_id"))

    def reset(self) -> None:
        with self._lock:
            self._load()

    @property
    def raw_snapshot(self) -> dict[str, Any]:
        """Deep copy of the file contents (contests and entries still live here until 4.2)."""
        import copy

        return copy.deepcopy(self._pristine_raw)

    # MatchDataRepository
    def get_match(self) -> MatchInfo:
        with self._lock:
            return self._match.model_copy(deep=True)

    def save_match(self, match: MatchInfo) -> None:
        with self._lock:
            self._match = match.model_copy(deep=True)

    def get_players(self) -> list[Player]:
        with self._lock:
            return [p.model_copy(deep=True) for p in self._players.values()]

    def get_player(self, player_id: str) -> Player | None:
        with self._lock:
            p = self._players.get(player_id)
            return p.model_copy(deep=True) if p else None

    def update_player_status(
        self,
        player_id: str,
        status: PlayingXIStatus,
        injury_note: str | None = None,
    ) -> Player:
        with self._lock:
            p = self._players.get(player_id)
            if p is None:
                raise KeyError(f"Unknown player_id: {player_id}")
            p.playing_xi_status = status
            p.injury_note = injury_note
            return p.model_copy(deep=True)

    # UserRepository
    def get_user(self, user_id: str) -> UserProfile | None:
        with self._lock:
            u = self._users.get(user_id)
            return u.model_copy(deep=True) if u else None

    def list_user_ids(self) -> list[str]:
        with self._lock:
            return list(self._users)

    def save_user(self, user: UserProfile) -> None:
        with self._lock:
            self._users[user.id] = user.model_copy(deep=True)

    # RosterRepository
    def get_saved_roster_ids(self, user_id: str) -> list[str]:
        with self._lock:
            return list(self._rosters.get(user_id, []))

    def set_saved_roster_ids(self, user_id: str, ids: list[str]) -> None:
        with self._lock:
            self._rosters[user_id] = list(ids)

    def get_captain(self, user_id: str) -> tuple[str | None, str | None]:
        with self._lock:
            return self._captains.get(user_id, (None, None))

    def set_captain(
        self, user_id: str, captain_id: str | None, vice_captain_id: str | None
    ) -> None:
        with self._lock:
            self._captains[user_id] = (captain_id, vice_captain_id)
