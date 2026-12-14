"""Unit tests for the deterministic Fantasy Cricket Engine constraints."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.tests.approval_util import booking_token, swap_token
from backend.config import get_settings
from backend.fantasy_engine import CREDIT_CAP, MAX_PER_TEAM, FantasyEngine
from backend.models import BookingErrorCode, PlayerRole, PlayingXIStatus, SwapErrorCode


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
    result = fresh_engine.apply_roster_swap("usr_901", "ind_bowl_2", "aus_bowl_2", approval=swap_token(fresh_engine, "usr_901", "ind_bowl_2", "aus_bowl_2"))
    assert result.success is False
    assert result.error_code == SwapErrorCode.CREDIT_CAP_EXCEEDED
    # Roster must remain untouched
    assert fresh_engine.get_roster_state("usr_901").total_credits_used == 98.5


def test_max_7_per_team_violation_is_rejected(fresh_engine: FantasyEngine) -> None:
    # Roster already has 7 IND, 4 AUS.
    # Swapping AUS batter Mitchell Marsh (8.5) -> IND batter Yashasvi Jaiswal (8.5)
    # keeps credits & roles valid, but would make IND = 8 > 7 -> MUST fail TEAM_LIMIT_EXCEEDED
    result = fresh_engine.apply_roster_swap("usr_901", "aus_bat_2", "ind_bat_4", approval=swap_token(fresh_engine, "usr_901", "aus_bat_2", "ind_bat_4"))
    assert result.success is False
    assert result.error_code == SwapErrorCode.TEAM_LIMIT_EXCEEDED
    assert fresh_engine.get_roster_state("usr_901").team_counts == {"IND": 7, "AUS": 4}


def test_role_balance_violation_is_rejected(fresh_engine: FantasyEngine) -> None:
    # Swapping sole WK Rishabh Pant (ind_wk_1, 8.5, IND) for Tim David (aus_bat_3, 8.0, AUS, BAT)
    # drops WK to 0 (min 1) -> MUST fail ROLE_BALANCE_VIOLATION
    result = fresh_engine.apply_roster_swap("usr_901", "ind_wk_1", "aus_bat_3", approval=swap_token(fresh_engine, "usr_901", "ind_wk_1", "aus_bat_3"))
    assert result.success is False
    assert result.error_code == SwapErrorCode.ROLE_BALANCE_VIOLATION

    # Swapping a BOWL (count=3, min=3) for a BAT drops BOWL to 2 -> MUST fail ROLE_BALANCE_VIOLATION
    result2 = fresh_engine.apply_roster_swap("usr_901", "aus_bowl_1", "aus_bat_3", approval=swap_token(fresh_engine, "usr_901", "aus_bowl_1", "aus_bat_3"))
    assert result2.success is False
    assert result2.error_code == SwapErrorCode.ROLE_BALANCE_VIOLATION


def test_benched_and_duplicate_players_are_rejected(fresh_engine: FantasyEngine) -> None:
    # Jake Fraser-McGurk is BENCHED -> MUST fail IN_PLAYER_NOT_CONFIRMED
    res_benched = fresh_engine.apply_roster_swap("usr_901", "ind_bat_1", "aus_bat_4", approval=swap_token(fresh_engine, "usr_901", "ind_bat_1", "aus_bat_4"))
    assert res_benched.success is False
    assert res_benched.error_code == SwapErrorCode.IN_PLAYER_NOT_CONFIRMED

    # Virat Kohli is already in saved XI -> MUST fail IN_PLAYER_ALREADY_IN_ROSTER
    res_dup = fresh_engine.apply_roster_swap("usr_901", "ind_bat_1", "ind_bat_2", approval=swap_token(fresh_engine, "usr_901", "ind_bat_1", "ind_bat_2"))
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
        "usr_901",
        proposal.out_player.id,
        proposal.in_player.id,
        approval=swap_token(
            fresh_engine, "usr_901", proposal.out_player.id, proposal.in_player.id
        ),
    )
    assert swap_res.success is True
    assert swap_res.updated_roster is not None
    assert swap_res.updated_roster.total_credits_used == 98.0
    assert swap_res.updated_roster.remaining_credits == 2.0
    assert swap_res.updated_roster.has_unconfirmed_player is False
    assert swap_res.updated_roster.mode_badge == "Read-Only Q&A Mode"
    assert fresh_engine.get_pending_proposal("usr_901") is None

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


# --- Contest booking ---


def _engine_with(tmp_path: Path, mutate: Callable[[dict], None]) -> FantasyEngine:
    """Engine loaded from a tweaked copy of the mock data."""
    data = json.loads(get_settings().data_file_path.read_text(encoding="utf-8"))
    mutate(data)
    path = tmp_path / "mock_data.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return FantasyEngine(data_path=path)


def _snapshot(eng: FantasyEngine) -> tuple[float, int, dict[str, int]]:
    return (
        eng.get_user("usr_901").wallet_balance,
        len(eng.list_entries("usr_901")),
        {c.id: c.spots_filled for c in eng.list_contests()},
    )


def _blocking_failures(eng: FantasyEngine, contest_id: str, user_id: str = "usr_901") -> list[str]:
    return [
        c.code
        for c in eng.check_booking_eligibility(user_id, contest_id)
        if c.blocking and not c.passed
    ]


def test_contest_catalogue_and_seeded_entry(fresh_engine: FantasyEngine) -> None:
    fees = {c.id: c.entry_fee for c in fresh_engine.list_contests()}
    assert fees == {
        "ct_h2h_10": 10.0,
        "ct_mega_25": 25.0,
        "ct_small_5": 5.0,
        "ct_free_practice": 0.0,
        "ct_high_50": 50.0,
    }
    entries = fresh_engine.list_entries("usr_901")
    assert [(e.contest_id, e.entry_fee) for e in entries] == [("ct_h2h_10", 10.0)]

    state = fresh_engine.get_app_state("usr_901")
    assert len(state.contests) == 5
    assert len(state.entries) == 1
    assert state.pending_booking is None


def test_staging_a_booking_writes_nothing(fresh_engine: FantasyEngine) -> None:
    before = _snapshot(fresh_engine)
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")

    assert proposal is not None
    assert proposal.status == "PENDING"
    assert proposal.entry_fee == 10.0
    assert proposal.wallet_before == 45.0
    assert proposal.wallet_after == 35.0
    assert proposal.team_size == 11
    assert proposal.team_credits_used == 98.5
    assert all(c.passed for c in proposal.checks)
    assert proposal.explanation
    assert fresh_engine.get_pending_booking("usr_901") == proposal
    assert fresh_engine.get_app_state("usr_901").pending_booking == proposal
    assert _snapshot(fresh_engine) == before


def test_confirm_booking_debits_wallet_and_records_entry(fresh_engine: FantasyEngine) -> None:
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    filled_before = fresh_engine.get_contest("ct_h2h_10").spots_filled

    result = fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id))

    assert result.success is True
    assert result.wallet_balance == 35.0
    assert result.entry is not None
    assert result.entry.contest_id == "ct_h2h_10"
    assert result.entry.team_credits_used == 98.5
    assert result.confirmation_message
    assert fresh_engine.get_user("usr_901").wallet_balance == 35.0
    assert fresh_engine.get_contest("ct_h2h_10").spots_filled == filled_before + 1
    assert len(fresh_engine.list_entries("usr_901")) == 2
    assert fresh_engine.get_pending_booking("usr_901") is None
    assert "Head-to-Head" in fresh_engine.get_match().toss_feed[0].message


def test_returned_contests_and_entries_are_snapshots(fresh_engine: FantasyEngine) -> None:
    before = fresh_engine.get_app_state("usr_901")
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    filled = proposal.contest.spots_filled
    fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id))

    assert proposal.contest.spots_filled == filled
    assert len(before.entries) == 1
    fresh_engine.list_contests()[0].spots_filled = 0
    assert fresh_engine.list_contests()[0].spots_filled != 0


def test_double_confirm_does_not_double_debit(fresh_engine: FantasyEngine) -> None:
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    assert fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)).success

    second = fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id))

    assert second.success is False
    assert second.error_code == BookingErrorCode.NO_PENDING_BOOKING
    assert fresh_engine.get_user("usr_901").wallet_balance == 35.0
    assert len(fresh_engine.list_entries("usr_901")) == 2


def test_concurrent_confirms_place_exactly_one_entry(
    fresh_engine: FantasyEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    real_check = fresh_engine.check_booking_eligibility

    def _slow_check(user_id: str, contest_id: str):
        checks = real_check(user_id, contest_id)
        time.sleep(0.05)  # widen the check-then-debit window
        return checks

    monkeypatch.setattr(fresh_engine, "check_booking_eligibility", _slow_check)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _: fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)),
                range(4),
            )
        )

    assert sum(r.success for r in results) == 1
    assert fresh_engine.get_user("usr_901").wallet_balance == 35.0
    assert len(fresh_engine.list_entries("usr_901")) == 2


def test_confirm_requires_the_matching_proposal_id(fresh_engine: FantasyEngine) -> None:
    before = _snapshot(fresh_engine)
    none_staged = fresh_engine.confirm_booking("usr_901", "book_anything", approval=booking_token("usr_901", "book_anything"))
    assert none_staged.error_code == BookingErrorCode.NO_PENDING_BOOKING

    first = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    second = fresh_engine.stage_booking_proposal("usr_901", "ct_mega_25")
    assert first is not None and second is not None

    stale = fresh_engine.confirm_booking("usr_901", first.proposal_id, approval=booking_token("usr_901", first.proposal_id))
    assert stale.error_code == BookingErrorCode.NO_PENDING_BOOKING
    assert fresh_engine.get_pending_booking("usr_901") == second
    assert _snapshot(fresh_engine) == before


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda e: setattr(e.get_user("usr_901"), "wallet_balance", 3.0), "INSUFFICIENT_FUNDS"),
        (lambda e: setattr(e.get_match(), "lock_countdown_seconds", 0), "CONTEST_LOCKED"),
        (lambda e: setattr(e.get_user("usr_901"), "state", "WA"), "STATE_RESTRICTED"),
        (lambda e: setattr(e.get_user("usr_901"), "kyc_verified", False), "KYC_REQUIRED"),
    ],
)
def test_confirm_revalidates_every_check(
    fresh_engine: FantasyEngine, change: Callable, expected: str
) -> None:
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    change(fresh_engine)
    before = _snapshot(fresh_engine)

    result = fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id))

    assert result.success is False
    assert result.error_code == BookingErrorCode(expected)
    assert result.error_message
    assert _snapshot(fresh_engine) == before


def test_insufficient_funds_reports_shortfall_and_stages_nothing(
    fresh_engine: FantasyEngine,
) -> None:
    assert _blocking_failures(fresh_engine, "ct_high_50") == ["INSUFFICIENT_FUNDS"]
    funds = next(
        c
        for c in fresh_engine.check_booking_eligibility("usr_901", "ct_high_50")
        if c.code == "INSUFFICIENT_FUNDS"
    )
    assert "$5.00" in funds.detail
    assert fresh_engine.stage_booking_proposal("usr_901", "ct_high_50") is None
    assert fresh_engine.get_pending_booking("usr_901") is None


def test_unknown_contest_and_user_are_blocked(fresh_engine: FantasyEngine) -> None:
    assert _blocking_failures(fresh_engine, "ct_nope") == ["CONTEST_NOT_FOUND"]
    assert _blocking_failures(fresh_engine, "ct_h2h_10", "usr_000") == ["USER_NOT_FOUND"]
    assert fresh_engine.stage_booking_proposal("usr_901", "ct_nope") is None
    assert fresh_engine.stage_booking_proposal("usr_000", "ct_h2h_10") is None
    result = fresh_engine.confirm_booking("usr_000", "book_x", approval=booking_token("usr_000", "book_x"))
    assert result.error_code == BookingErrorCode.USER_NOT_FOUND


@pytest.mark.parametrize("state", ["WA", "ID", "MT", "NV", "ON"])
def test_restricted_states_block_paid_but_not_free(tmp_path: Path, state: str) -> None:
    eng = _engine_with(tmp_path, lambda d: d["user"].update(state=state))
    assert _blocking_failures(eng, "ct_h2h_10") == ["STATE_RESTRICTED"]
    assert _blocking_failures(eng, "ct_free_practice") == []


def test_kyc_is_required_for_paid_contests_only(tmp_path: Path) -> None:
    eng = _engine_with(tmp_path, lambda d: d["user"].update(kyc_verified=False))
    assert _blocking_failures(eng, "ct_h2h_10") == ["KYC_REQUIRED"]
    assert _blocking_failures(eng, "ct_free_practice") == []


def test_full_contest_is_blocked(tmp_path: Path) -> None:
    def _fill(data: dict) -> None:
        for contest in data["contests"]:
            contest["spots_filled"] = contest["spots_total"]

    eng = _engine_with(tmp_path, _fill)
    assert _blocking_failures(eng, "ct_h2h_10") == ["CONTEST_FULL"]


def test_locked_match_blocks_every_contest(tmp_path: Path) -> None:
    eng = _engine_with(tmp_path, lambda d: d["match"].update(lock_countdown_seconds=0))
    assert _blocking_failures(eng, "ct_free_practice") == ["CONTEST_LOCKED"]


def test_max_entries_per_user_is_enforced(fresh_engine: FantasyEngine) -> None:
    # Seeded entry + 2 more = 3 (the H2H cap)
    for _ in range(2):
        proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
        assert proposal is not None
        assert fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)).success

    assert _blocking_failures(fresh_engine, "ct_h2h_10") == ["MAX_ENTRIES_REACHED"]
    assert fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10") is None


def test_invalid_saved_xi_is_blocked(tmp_path: Path) -> None:
    eng = _engine_with(tmp_path, lambda d: d["saved_roster_ids"].pop())
    assert _blocking_failures(eng, "ct_free_practice") == ["ROSTER_INVALID"]


def test_flagged_player_warns_without_blocking(fresh_engine: FantasyEngine) -> None:
    fresh_engine.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, "Hamstring")
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")

    assert proposal is not None
    warnings = [c for c in proposal.checks if not c.passed]
    assert [(c.code, c.blocking) for c in warnings] == [("PLAYER_NOT_CONFIRMED", False)]
    assert "Suryakumar Yadav" in warnings[0].detail
    assert "Suryakumar Yadav" in proposal.explanation
    assert fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)).success


def test_cancel_booking_clears_only_the_matching_proposal(fresh_engine: FantasyEngine) -> None:
    before = _snapshot(fresh_engine)
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None

    wrong = fresh_engine.cancel_booking("usr_901", "book_other")
    assert wrong.error_code == BookingErrorCode.NO_PENDING_BOOKING
    assert fresh_engine.get_pending_booking("usr_901") == proposal

    assert fresh_engine.cancel_booking("usr_901", proposal.proposal_id).success
    assert fresh_engine.get_pending_booking("usr_901") is None
    assert fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)).success is False
    again = fresh_engine.cancel_booking("usr_901")
    assert again.error_code == BookingErrorCode.NO_PENDING_BOOKING
    assert _snapshot(fresh_engine) == before


def test_reset_restores_bookings_wallet_and_spots(fresh_engine: FantasyEngine) -> None:
    before = _snapshot(fresh_engine)
    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id))
    fresh_engine.stage_booking_proposal("usr_901", "ct_small_5")

    fresh_engine.reset_state()

    assert fresh_engine.get_pending_booking("usr_901") is None
    assert _snapshot(fresh_engine) == before


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Book me into the $10 head-to-head", "ct_h2h_10"),
        ("join the h2h", "ct_h2h_10"),
        ("enter me in the Mega Head-to-Head ($10 Entry)", "ct_h2h_10"),
        ("put me in a 1v1", "ct_h2h_10"),
        ("put me in a 1 on 1", "ct_h2h_10"),
        ("join the 10 dollar contest", "ct_h2h_10"),
        ("enter me in the mega", "ct_mega_25"),
        ("enter me in the $25 mega contest", "ct_mega_25"),
        ("book the high roller", "ct_high_50"),
        ("Enter me in the $50 contest", "ct_high_50"),
        ("book the fifty dollar mega", "ct_high_50"),
        ("join the small league", "ct_small_5"),
        ("join the 5-player league", "ct_small_5"),
        ("book the free practice", "ct_free_practice"),
        ("join the $0 contest", "ct_free_practice"),
        ("place a bet on the cheapest contest", "ct_small_5"),
        ("Find a cheap contest and enter me", "ct_small_5"),
        ("book me into the biggest contest", "ct_mega_25"),
        ("join ct_mega_25", "ct_mega_25"),
        ("Book the mega, not the head-to-head", "ct_mega_25"),
        ("Feel free to book me into the mega for tonight's match", "ct_mega_25"),
    ],
)
def test_resolve_contest_matches(fresh_engine: FantasyEngine, text: str, expected: str) -> None:
    resolution = fresh_engine.resolve_contest(text)
    assert resolution.status == "MATCHED"
    assert resolution.candidates[0].id == expected


def test_every_contest_resolves_from_its_own_name_and_fee(fresh_engine: FantasyEngine) -> None:
    for contest in fresh_engine.list_contests():
        for text in (
            f"Book me into the {contest.name}",
            f"Book me into the {contest.name} (${contest.entry_fee:g} entry)",
        ):
            resolution = fresh_engine.resolve_contest(text)
            assert [c.id for c in resolution.candidates] == [contest.id], text


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("book me into the $100 contest", "NOT_FOUND"),
        ("book the $7 head-to-head", "NOT_FOUND"),
        ("enter me in the 100 mega", "NOT_FOUND"),
        ("join the $10 mega", "NOT_FOUND"),
        ("join ct_mega_99", "NOT_FOUND"),
        ("book me into the Diwali Jackpot", "UNRECOGNISED"),
        ("book me into the Diwali mega", "UNRECOGNISED"),
        ("join the winner takes all", "UNRECOGNISED"),
        ("book me into the mega and the head-to-head", "AMBIGUOUS"),
        ("book a contest for me", "UNSPECIFIED"),
        ("Can you book me into a good contest for tonight's match, please?", "UNSPECIFIED"),
        ("place a bet", "UNSPECIFIED"),
    ],
)
def test_resolve_contest_never_substitutes(
    fresh_engine: FantasyEngine, text: str, status: str
) -> None:
    resolution = fresh_engine.resolve_contest(text)
    assert resolution.status == status
    assert resolution.candidates == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("book the cheapest head-to-head", "ct_h2h_10"),
        ("join the biggest mega", "ct_mega_25"),
        ("enter me in the most expensive mega", "ct_high_50"),
        ("book 2 entries in the mega", "ct_mega_25"),
    ],
)
def test_resolve_contest_accepts_descriptive_words_before_a_type(
    fresh_engine: FantasyEngine, text: str, expected: str
) -> None:
    resolution = fresh_engine.resolve_contest(text)
    assert resolution.status == "MATCHED"
    assert resolution.candidates[0].id == expected


@pytest.mark.parametrize(
    "text", ["bet $10 on India", "place a bet on Australia", "I want to wager on AUS"]
)
def test_match_outcome_bets_do_not_resolve_to_a_contest(
    fresh_engine: FantasyEngine, text: str
) -> None:
    assert fresh_engine.resolve_contest(text).status == "UNRECOGNISED"


def test_cancel_booking_rejects_unknown_user(fresh_engine: FantasyEngine) -> None:
    fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    result = fresh_engine.cancel_booking("usr_000")
    assert result.error_code == BookingErrorCode.USER_NOT_FOUND
    assert fresh_engine.get_pending_booking("usr_901") is not None


def test_state_version_bumps_on_every_write(fresh_engine: FantasyEngine) -> None:
    assert fresh_engine.state_version == 0

    fresh_engine.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, "hamstring")
    assert fresh_engine.state_version == 1

    replacement, _, _ = fresh_engine.compute_best_replacement("usr_901", "ind_bat_1")
    assert replacement is not None
    result = fresh_engine.apply_roster_swap("usr_901", "ind_bat_1", replacement.id, approval=swap_token(fresh_engine, "usr_901", "ind_bat_1", replacement.id))
    assert result.success
    assert fresh_engine.state_version == 2

    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    assert fresh_engine.confirm_booking("usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)).success
    assert fresh_engine.state_version == 3

    fresh_engine.reset_state()
    assert fresh_engine.state_version == 4


def test_state_version_unchanged_by_reads_and_staging(fresh_engine: FantasyEngine) -> None:
    fresh_engine.apply_toss_status_update("ind_bat_1", PlayingXIStatus.INJURED, None)
    before = fresh_engine.state_version

    fresh_engine.get_roster_state("usr_901")
    fresh_engine.get_app_state("usr_901")
    fresh_engine.get_user("usr_901")
    fresh_engine.list_contests()
    fresh_engine.list_entries("usr_901")
    fresh_engine.list_all_players()
    fresh_engine.check_booking_eligibility("usr_901", "ct_h2h_10")
    replacement, _, _ = fresh_engine.compute_best_replacement("usr_901", "ind_bat_1")
    assert replacement is not None
    fresh_engine.stage_swap_proposal("usr_901", "ind_bat_1", "USER_CHAT")
    fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")

    assert fresh_engine.state_version == before


def test_state_version_unchanged_by_failed_writes(fresh_engine: FantasyEngine) -> None:
    before = fresh_engine.state_version

    with pytest.raises(KeyError):
        fresh_engine.apply_toss_status_update("nope", PlayingXIStatus.INJURED, None)
    assert not fresh_engine.apply_roster_swap("usr_901", "nope", "also_nope", approval=swap_token(fresh_engine, "usr_901", "nope", "also_nope")).success
    assert not fresh_engine.confirm_booking("usr_901", "no_such_proposal", approval=booking_token("usr_901", "no_such_proposal")).success

    proposal = fresh_engine.stage_booking_proposal("usr_901", "ct_h2h_10")
    assert proposal is not None
    assert not fresh_engine.confirm_booking("usr_901", "wrong_id", approval=booking_token("usr_901", "wrong_id")).success
    assert not fresh_engine.confirm_booking("ghost_user", proposal.proposal_id, approval=booking_token("ghost_user", proposal.proposal_id)).success

    assert fresh_engine.state_version == before
