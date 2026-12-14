"""Contract tests for the data-layer repositories (parametrized over implementations)."""

from __future__ import annotations

import pytest

from backend.data.repository import (
    MatchDataRepository,
    RosterRepository,
    UserRepository,
)
from backend.data.synthetic import SyntheticJsonRepository
from backend.models import PlayingXIStatus

USER_ID = "usr_901"


def _synthetic() -> SyntheticJsonRepository:
    return SyntheticJsonRepository()


# Add further implementations here; every test below runs against each.
IMPLEMENTATIONS = [pytest.param(_synthetic, id="synthetic")]


@pytest.fixture(params=IMPLEMENTATIONS)
def repo(request):
    return request.param()


def test_implements_protocols(repo) -> None:
    assert isinstance(repo, MatchDataRepository)
    assert isinstance(repo, UserRepository)
    assert isinstance(repo, RosterRepository)


def test_get_players_and_match(repo) -> None:
    players = repo.get_players()
    assert len(players) == 22
    assert repo.get_match().match_id
    assert repo.get_player(players[0].id).id == players[0].id


def test_update_player_status_persists(repo) -> None:
    pid = repo.get_players()[0].id
    updated = repo.update_player_status(pid, PlayingXIStatus.INJURED, "hamstring")
    assert updated.playing_xi_status == PlayingXIStatus.INJURED
    again = repo.get_player(pid)
    assert again.playing_xi_status == PlayingXIStatus.INJURED
    assert again.injury_note == "hamstring"


def test_unknown_ids_return_none(repo) -> None:
    assert repo.get_player("nope") is None
    assert repo.get_user("nope") is None
    with pytest.raises(KeyError):
        repo.update_player_status("nope", PlayingXIStatus.INJURED)


def test_save_and_get_user(repo) -> None:
    user = repo.get_user(USER_ID)
    user.wallet_balance = 12.34
    repo.save_user(user)
    assert repo.get_user(USER_ID).wallet_balance == 12.34


def test_roster_round_trip(repo) -> None:
    ids = repo.get_saved_roster_ids(USER_ID)
    assert len(ids) == 11
    new = list(reversed(ids))
    repo.set_saved_roster_ids(USER_ID, new)
    assert repo.get_saved_roster_ids(USER_ID) == new


def test_captain_round_trip(repo) -> None:
    ids = repo.get_saved_roster_ids(USER_ID)
    repo.set_captain(USER_ID, ids[1], ids[2])
    assert repo.get_captain(USER_ID) == (ids[1], ids[2])
    # captain choices are per user and never leak onto the shared player pool
    assert not any(p.is_captain or p.is_vice_captain for p in repo.get_players())
    assert repo.get_captain("usr_902") != (ids[1], ids[2])


def test_returned_objects_are_copies(repo) -> None:
    p = repo.get_players()[0]
    p.credits = 99.0
    assert repo.get_player(p.id).credits != 99.0
    ids = repo.get_saved_roster_ids(USER_ID)
    ids.append("x")
    assert "x" not in repo.get_saved_roster_ids(USER_ID)


def test_reset_restores(repo) -> None:
    pid = repo.get_players()[0].id
    original_roster = repo.get_saved_roster_ids(USER_ID)
    original_captain = repo.get_captain(USER_ID)
    original_status = repo.get_player(pid).playing_xi_status
    user = repo.get_user(USER_ID)
    original_wallet = user.wallet_balance
    repo.update_player_status(pid, PlayingXIStatus.INJURED)
    repo.set_saved_roster_ids(USER_ID, [])
    repo.set_captain(USER_ID, None, None)
    user.wallet_balance = 0.0
    repo.save_user(user)
    match = repo.get_match()
    match.toss_status = "changed"
    repo.save_match(match)
    repo.reset()
    assert repo.get_player(pid).playing_xi_status == original_status
    assert repo.get_saved_roster_ids(USER_ID) == original_roster
    assert repo.get_captain(USER_ID) == original_captain
    assert repo.get_user(USER_ID).wallet_balance == original_wallet
    assert repo.get_match().toss_status != "changed"
