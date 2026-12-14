"""Repository protocols the fantasy engine reads and writes through.

Implementations must hand out copies so callers cannot mutate internal state by accident.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from backend.models import MatchInfo, Player, PlayingXIStatus, UserProfile


@runtime_checkable
class MatchDataRepository(Protocol):
    def get_match(self) -> MatchInfo: ...

    def save_match(self, match: MatchInfo) -> None: ...

    def get_players(self) -> list[Player]: ...

    def get_player(self, player_id: str) -> Player | None: ...

    def update_player_status(
        self,
        player_id: str,
        status: PlayingXIStatus,
        injury_note: str | None = None,
    ) -> Player:
        """Persist a status change; raises KeyError for an unknown player."""
        ...


@runtime_checkable
class UserRepository(Protocol):
    def list_user_ids(self) -> list[str]: ...

    def get_user(self, user_id: str) -> UserProfile | None: ...

    def save_user(self, user: UserProfile) -> None: ...


@runtime_checkable
class RosterRepository(Protocol):
    def get_saved_roster_ids(self, user_id: str) -> list[str]: ...

    def set_saved_roster_ids(self, user_id: str, ids: list[str]) -> None: ...

    def get_captain(self, user_id: str) -> tuple[str | None, str | None]: ...

    def set_captain(
        self, user_id: str, captain_id: str | None, vice_captain_id: str | None
    ) -> None: ...
