"""Unit tests for the deterministic Fantasy Cricket Engine constraints."""

from __future__ import annotations

import pytest

from backend.fantasy_engine import CREDIT_CAP, MAX_PER_TEAM, FantasyEngine
from backend.models import PlayerRole, PlayingXIStatus, SwapErrorCode


@pytest.fixture()
def fresh_engine() -> FantasyEngine:
    return FantasyEngine()


def test_pristine_roster_meets_all_spec_invariants(fresh_engine: FantasyEngine) -> None:
    roster = fresh_engine.get_roster_state("usr_901")
    user = fresh_engine.get_user("usr_901")

    assert user.name == "Aarav"
    assert user.state == "TX"
    assert user.kyc_verified is True
    assert user.wallet_balance == 45.0
    assert "Mega Head-to-Head" in user.active_contest

    assert len(roster.players) == 11
    assert roster.total_credits_used == 98.5
    assert roster.remaining_credits == 1.5
    assert roster.credit_cap == CREDIT_CAP
    assert roster.role_counts == {"WK": 1, "BAT": 4, "AR": 3, "BOWL": 3}
    assert all(cnt <= MAX_PER_TEAM for cnt in roster.team_counts.values())
    assert roster.team_counts == {"IND": 7, "AUS": 4}
    assert roster.has_unconfirmed_player is False
    assert roster.flagged_players == []
    assert roster.mode_badge == "Read-Only Q&A Mode"
    assert len(fresh_engine.list_all_players()) == 22


def test_compute_best_replacement_ranks_by_venue_plus_form(
    fresh_engine: FantasyEngine,
) -> None:
    # Mark Suryakumar Yadav (ind_bat_1, 10.0 Cr, IND, BAT) as INJURED
    fresh_engine.apply_toss_status_update(
        "ind_bat_1", PlayingXIStatus.INJURED, "Late hamstring tightness during warm-ups"
    )
    roster = fresh_engine.get_roster_state("usr_901")
    assert roster.has_unconfirmed_player is True
    assert roster.mode_badge == "Human-in-the-Loop Action Mode"
    assert len(roster.flagged_players) == 1
    assert roster.flagged_players[0].id == "ind_bat_1"

    best, alts, summary = fresh_engine.compute_best_replacement("usr_901", "ind_bat_1")
    assert best is not None
    assert summary is not None
    # Rohit Sharma (ind_bat_3, IND, BAT, 9.5 Cr, venue 63.0 + form 55.5 = 118.5)
    assert best.id == "ind_bat_3"
    assert best.role == PlayerRole.BAT
    assert best.playing_xi_status == PlayingXIStatus.CONFIRMED
    assert summary.credit_cap_ok is True
    assert summary.resulting_credits_used == 98.0
    assert summary.resulting_credits_left == 2.0
    assert summary.max_per_team_ok is True
    assert summary.role_balance_ok is True
    # Benched batter Jake Fraser-McGurk must NEVER be suggested
    all_suggested_ids = {best.id} | {p.id for p in alts}
    assert "aus_bat_4" not in all_suggested_ids


def test_credit_cap_violation_is_rejected(fresh_engine: FantasyEngine) -> None:
    # Arshdeep Singh (7.5 Cr, IND, BOWL) -> Mitchell Starc (9.5 Cr, AUS, BOWL)
    # 98.5 - 7.5 + 9.5 = 100.5 > 100.0 -> MUST fail CREDIT_CAP_EXCEEDED
    result = fresh_engine.apply_roster_swap("usr_901", "ind_bowl_2", "aus_bowl_2")
    assert result.success is False
    assert result.error_code == SwapErrorCode.CREDIT_CAP_EXCEEDED
    # Roster must remain untouched
    assert fresh_engine.get_roster_state("usr_901").total_credits_used == 98.5


def test_max_7_per_team_violation_is_rejected(fresh_engine: FantasyEngine) -> None:
    # Roster already has 7 IND, 4 AUS.
    # Swapping AUS batter Mitchell Marsh (8.5) -> IND batter Yashasvi Jaiswal (8.5)
    # keeps credits & roles valid, but would make IND = 8 > 7 -> MUST fail TEAM_LIMIT_EXCEEDED
    result = fresh_engine.apply_roster_swap("usr_901", "aus_bat_2", "ind_bat_4")
    assert result.success is False
    assert result.error_code == SwapErrorCode.TEAM_LIMIT_EXCEEDED
    assert fresh_engine.get_roster_state("usr_901").team_counts == {"IND": 7, "AUS": 4}


def test_role_balance_violation_is_rejected(fresh_engine: FantasyEngine) -> None:
    # Swapping sole WK Rishabh Pant (ind_wk_1, 8.5, IND) for Tim David (aus_bat_3, 8.0, AUS, BAT)
    # drops WK to 0 (min 1) -> MUST fail ROLE_BALANCE_VIOLATION
    result = fresh_engine.apply_roster_swap("usr_901", "ind_wk_1", "aus_bat_3")
    assert result.success is False
    assert result.error_code == SwapErrorCode.ROLE_BALANCE_VIOLATION

    # Swapping a BOWL (count=3, min=3) for a BAT drops BOWL to 2 -> MUST fail ROLE_BALANCE_VIOLATION
    result2 = fresh_engine.apply_roster_swap("usr_901", "aus_bowl_1", "aus_bat_3")
    assert result2.success is False
    assert result2.error_code == SwapErrorCode.ROLE_BALANCE_VIOLATION


def test_benched_and_duplicate_players_are_rejected(fresh_engine: FantasyEngine) -> None:
    # Jake Fraser-McGurk is BENCHED -> MUST fail IN_PLAYER_NOT_CONFIRMED
    res_benched = fresh_engine.apply_roster_swap("usr_901", "ind_bat_1", "aus_bat_4")
    assert res_benched.success is False
    assert res_benched.error_code == SwapErrorCode.IN_PLAYER_NOT_CONFIRMED

    # Virat Kohli is already in saved XI -> MUST fail IN_PLAYER_ALREADY_IN_ROSTER
    res_dup = fresh_engine.apply_roster_swap("usr_901", "ind_bat_1", "ind_bat_2")
    assert res_dup.success is False
    assert res_dup.error_code == SwapErrorCode.IN_PLAYER_ALREADY_IN_ROSTER


def test_stage_proposal_does_not_mutate_roster_until_apply(
    fresh_engine: FantasyEngine,
) -> None:
    fresh_engine.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, "Hamstring")
    proposal = fresh_engine.stage_swap_proposal("usr_901", "ind_bat_1", trigger="TOSS_WEBHOOK")
    assert proposal is not None
    assert proposal.out_player.id == "ind_bat_1"
    assert proposal.in_player.id == "ind_bat_3"
    assert proposal.credit_impact == -0.5
    assert proposal.remaining_credits_after == 2.0

    # Roster is STILL unchanged before explicit approval
    pre_roster = fresh_engine.get_roster_state("usr_901")
    assert any(p.id == "ind_bat_1" for p in pre_roster.players)
    assert not any(p.id == "ind_bat_3" for p in pre_roster.players)

    # Now explicitly apply the swap
    swap_res = fresh_engine.apply_roster_swap(
        "usr_901", proposal.out_player.id, proposal.in_player.id
    )
    assert swap_res.success is True
    assert swap_res.updated_roster is not None
    assert swap_res.updated_roster.total_credits_used == 98.0
    assert swap_res.updated_roster.remaining_credits == 2.0
    assert swap_res.updated_roster.has_unconfirmed_player is False
    assert swap_res.updated_roster.mode_badge == "Read-Only Q&A Mode"
    assert fresh_engine.pending_proposal is None

    # Clean reset restores pristine state
    fresh_engine.reset_state()
    reset_roster = fresh_engine.get_roster_state("usr_901")
    assert reset_roster.total_credits_used == 98.5
    assert any(p.id == "ind_bat_1" for p in reset_roster.players)


def test_query_available_backup_batters_under_9_credits(
    fresh_engine: FantasyEngine,
) -> None:
    backups = fresh_engine.query_available_players(
        user_id="usr_901",
        role=PlayerRole.BAT,
        max_credits=8.99,
        only_confirmed=True,
        exclude_in_roster=True,
    )
    ids = [p.id for p in backups]
    # Yashasvi Jaiswal (8.5 Cr, 108.5) and Tim David (8.0 Cr, 100.0); benched JFM excluded
    assert ids == ["ind_bat_4", "aus_bat_3"]
