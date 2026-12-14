"""usr_901 and usr_902 keep fully separate state (task 5.1)."""

from __future__ import annotations

import pytest

from backend.fantasy_engine import CREDIT_CAP, MAX_PER_TEAM, ROLE_BOUNDS, FantasyEngine
from backend.models import BookingErrorCode, PlayingXIStatus
from backend.tests.approval_util import booking_token, swap_token

A, B = "usr_901", "usr_902"


@pytest.fixture()
def eng() -> FantasyEngine:
    return FantasyEngine()


def test_usr_902_profile_is_a_20_year_old_massachusetts_resident(eng: FantasyEngine) -> None:
    user = eng.get_user(B)
    assert user.state == "MA"
    assert user.age == 20
    assert user.kyc_verified is True
    assert eng.get_user(A).state == "TX"


def test_usr_902_roster_is_legal_and_distinct(eng: FantasyEngine) -> None:
    ra, rb = eng.get_roster_state(A), eng.get_roster_state(B)
    assert {p.id for p in ra.players} != {p.id for p in rb.players}
    assert len(rb.players) == 11
    assert rb.total_credits_used <= CREDIT_CAP
    assert all(n <= MAX_PER_TEAM for n in rb.team_counts.values())
    for role, (lo, hi) in ROLE_BOUNDS.items():
        assert lo <= rb.role_counts[role.value] <= hi
    assert not rb.flagged_players


def test_unknown_user_still_raises(eng: FantasyEngine) -> None:
    with pytest.raises(KeyError):
        eng.get_roster_state("usr_999")


def test_swap_for_one_user_leaves_the_other_untouched(eng: FantasyEngine) -> None:
    before_b = [p.id for p in eng.get_roster_state(B).players]
    result = eng.apply_roster_swap(
        A, "ind_bat_2", "aus_bat_3",
        approval=swap_token(eng, A, "ind_bat_2", "aus_bat_3"),
    )
    assert result.success
    assert [p.id for p in eng.get_roster_state(B).players] == before_b
    assert "aus_bat_3" in [p.id for p in eng.get_roster_state(A).players]


def test_swap_for_b_leaves_a_untouched_and_captain_is_per_user(eng: FantasyEngine) -> None:
    before_a = eng.get_roster_state(A)
    cap_a = [p.id for p in before_a.players if p.is_captain]
    cap_b = [p.id for p in eng.get_roster_state(B).players if p.is_captain]
    assert cap_a and cap_b and cap_a != cap_b
    out = cap_b[0]
    inn = next(
        c.id for c in eng.query_available_players(B, role=eng.get_player(out).role)
        if c.id != out
    )
    res = eng.apply_roster_swap(B, out, inn, approval=swap_token(eng, B, out, inn))
    assert res.success, res.error_message
    after_a = eng.get_roster_state(A)
    assert [p.id for p in after_a.players] == [p.id for p in before_a.players]
    assert [p.id for p in after_a.players if p.is_captain] == cap_a
    assert [p.id for p in eng.get_roster_state(B).players if p.is_captain] == [inn]


def test_pending_proposals_and_bookings_are_per_user(eng: FantasyEngine) -> None:
    pa = eng.stage_swap_proposal(A, "ind_bat_1", "USER_CHAT")
    assert pa is not None
    assert eng.get_pending_proposal(A) == pa
    assert eng.get_pending_proposal(B) is None
    assert eng.get_app_state(B).pending_proposal is None
    pb = eng.stage_swap_proposal(B, "ind_bat_3", "USER_CHAT")
    assert pb is not None and pb.proposal_id != pa.proposal_id
    assert eng.get_pending_proposal(A) == pa

    ba = eng.stage_booking_proposal(A, "ct_h2h_10")
    assert ba is not None
    assert eng.get_pending_booking(B) is None
    bb = eng.stage_booking_proposal(B, "ct_free_practice")
    assert bb is not None
    assert eng.get_pending_booking(A) == ba and eng.get_pending_booking(B) == bb


def test_booking_wallet_and_entries_are_isolated(eng: FantasyEngine) -> None:
    ba = eng.stage_booking_proposal(A, "ct_h2h_10")
    wallet_b = eng.get_user(B).wallet_balance
    entries_b = len(eng.list_entries(B))
    res = eng.confirm_booking(A, ba.proposal_id, approval=booking_token(A, ba.proposal_id))
    assert res.success
    assert eng.get_user(A).wallet_balance == 35.0
    assert eng.get_user(B).wallet_balance == wallet_b
    assert len(eng.list_entries(B)) == entries_b
    assert len(eng.list_entries(A)) == 2


def test_user_cannot_confirm_a_booking_staged_by_another(eng: FantasyEngine) -> None:
    ba = eng.stage_booking_proposal(A, "ct_h2h_10")
    res = eng.confirm_booking(B, ba.proposal_id, approval=booking_token(B, ba.proposal_id))
    assert not res.success
    assert res.error_code == BookingErrorCode.NO_PENDING_BOOKING
    assert eng.get_pending_booking(A) == ba


def test_usr_902_is_underage_for_paid_contests_but_free_is_fine(eng: FantasyEngine) -> None:
    assert eng.stage_booking_proposal(B, "ct_h2h_10") is None
    failed = [
        c.code for c in eng.check_booking_eligibility(B, "ct_h2h_10") if c.blocking and not c.passed
    ]
    assert failed == [BookingErrorCode.UNDERAGE.value]
    assert eng.stage_booking_proposal(B, "ct_free_practice") is not None


def test_toss_event_status_is_shared_and_reports_affected_users(eng: FantasyEngine) -> None:
    assert eng.users_with_player("ind_bat_1") == [A]
    assert eng.users_with_player("ind_bat_3") == [B]
    eng.apply_toss_status_update("ind_bat_3", PlayingXIStatus.INJURED, "x")
    assert eng.get_roster_state(B).has_unconfirmed_player
    assert not eng.get_roster_state(A).has_unconfirmed_player
    assert eng.get_player("ind_bat_3").playing_xi_status == PlayingXIStatus.INJURED


def test_reset_restores_both_users(eng: FantasyEngine) -> None:
    eng.apply_roster_swap(A, "ind_bat_2", "aus_bat_3", approval=swap_token(eng, A, "ind_bat_2", "aus_bat_3"))
    eng.stage_booking_proposal(B, "ct_free_practice")
    eng.reset_state()
    assert "ind_bat_2" in [p.id for p in eng.get_roster_state(A).players]
    assert eng.get_pending_booking(B) is None
    assert eng.get_user(B).state == "MA"


def test_state_version_is_global_and_bumps_on_any_users_write(eng: FantasyEngine) -> None:
    v = eng.state_version
    eng.apply_roster_swap(A, "ind_bat_2", "aus_bat_3", approval=swap_token(eng, A, "ind_bat_2", "aus_bat_3"))
    assert eng.state_version == v + 1
