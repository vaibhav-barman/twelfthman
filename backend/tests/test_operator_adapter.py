"""Operator adapter and approval tokens: no write without valid, single-use human approval."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend import approvals
from backend.approvals import ApprovalError, mint_approval, verify_approval
from backend.config import reload_settings
from backend.fantasy_engine import FantasyEngine
from backend.operator import MockOperator, OperatorAdapter

U = "usr_901"


@pytest.fixture()
def op() -> MockOperator:
    return MockOperator()


@pytest.fixture(autouse=True)
def _real_clock():
    yield
    approvals.set_clock(None)


def test_mock_operator_satisfies_protocol(op: MockOperator) -> None:
    assert isinstance(op, OperatorAdapter)


def test_reads_are_deep_copies(op: MockOperator) -> None:
    contests = op.list_contests()
    contests[0].spots_filled = 99999
    assert op.list_contests()[0].spots_filled != 99999
    assert op.get_wallet(U) == 45.0


def test_write_without_token_raises(op: MockOperator) -> None:
    with pytest.raises(ApprovalError):
        op.place_entry(U, "c_free", approval=None, proposal_id="p")  # type: ignore[arg-type]
    with pytest.raises(ApprovalError):
        op.submit_lineup_change(U, "a", "b", approval=None, proposal_id="p")  # type: ignore[arg-type]
    with pytest.raises(ApprovalError):
        op.set_captain(U, "a", "b", approval=None, proposal_id="p")  # type: ignore[arg-type]
    assert op.receipts == []


def test_valid_writes_return_receipts_and_apply(op: MockOperator) -> None:
    free = next(c for c in op.list_contests() if c.entry_fee == 0)
    before = len(op.list_entries(U))
    r = op.place_entry(
        U, free.id, approval=mint_approval("booking", U, "p1"), proposal_id="p1"
    )
    assert r.status == "accepted" and r.action == "booking" and r.operator == "mock"
    assert len(op.list_entries(U)) == before + 1
    r2 = op.submit_lineup_change(
        U, "ind_bat_1", "ind_bat_3", approval=mint_approval("swap", U, "p2"), proposal_id="p2"
    )
    assert r2.action == "swap" and "ind_bat_3" in op.get_lineup(U)
    r3 = op.set_captain(
        U, "ind_bat_2", None, approval=mint_approval("captain", U, "p3"), proposal_id="p3"
    )
    assert r3.action == "captain" and op.get_captain(U) == ("ind_bat_2", None)


def test_reset_restores(op: MockOperator) -> None:
    paid = next(c for c in op.list_contests() if c.entry_fee > 0)
    entries, wallet = len(op.list_entries(U)), op.get_wallet(U)
    lineup = op.get_lineup(U)
    op.place_entry(U, paid.id, approval=mint_approval("booking", U, "p"), proposal_id="p")
    op.submit_lineup_change(
        U, lineup[0], "zzz", approval=mint_approval("swap", U, "q"), proposal_id="q"
    )
    assert op.get_wallet(U) < wallet
    op.reset()
    assert len(op.list_entries(U)) == entries
    assert op.get_wallet(U) == wallet
    assert op.get_lineup(U) == lineup
    assert op.receipts == []


def test_tampered_token_rejected() -> None:
    t = mint_approval("swap", U, "p")
    nonce, _, sig = t.token.partition(".")
    bad_sig = t.model_copy(update={"token": f"{nonce}.{'0' * len(sig)}"})
    with pytest.raises(ApprovalError):
        verify_approval(bad_sig, "swap", U, "p")
    # changing a signed field (expiry) without re-signing is detected
    bad_exp = t.model_copy(update={"expires_at": t.expires_at + timedelta(days=1)})
    with pytest.raises(ApprovalError):
        verify_approval(bad_exp, "swap", U, "p")
    # swapping the action inside the token is detected
    bad_act = t.model_copy(update={"action": "booking"})
    with pytest.raises(ApprovalError):
        verify_approval(bad_act, "booking", U, "p")
    garbage = t.model_copy(update={"token": "nonsense"})
    with pytest.raises(ApprovalError):
        verify_approval(garbage, "swap", U, "p")


def test_expired_token_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPROVAL_TOKEN_TTL_SECONDS", "5")
    reload_settings()
    try:
        now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        approvals.set_clock(lambda: now)
        t = mint_approval("swap", U, "p")
        assert t.expires_at == now + timedelta(seconds=5)
        approvals.set_clock(lambda: now + timedelta(seconds=6))
        with pytest.raises(ApprovalError, match="expired"):
            verify_approval(t, "swap", U, "p")
    finally:
        monkeypatch.delenv("APPROVAL_TOKEN_TTL_SECONDS")
        reload_settings()


def test_token_is_single_use() -> None:
    t = mint_approval("swap", U, "p")
    verify_approval(t, "swap", U, "p")
    with pytest.raises(ApprovalError, match="already used"):
        verify_approval(t, "swap", U, "p")


@pytest.mark.parametrize(
    "action,user,proposal",
    [("booking", U, "p"), ("swap", "usr_other", "p"), ("swap", U, "other")],
)
def test_wrong_action_user_or_proposal_rejected(action: str, user: str, proposal: str) -> None:
    t = mint_approval("swap", U, "p")
    with pytest.raises(ApprovalError):
        verify_approval(t, action, user, proposal)
    # a mismatch does not burn the token
    verify_approval(t, "swap", U, "p")


def test_token_for_other_proposal_cannot_place_entry(op: MockOperator) -> None:
    free = next(c for c in op.list_contests() if c.entry_fee == 0)
    t = mint_approval("booking", U, "real")
    with pytest.raises(ApprovalError):
        op.place_entry(U, free.id, approval=t, proposal_id="other")


def test_engine_write_without_valid_token_changes_nothing() -> None:
    eng = FantasyEngine()
    proposal = eng.stage_booking_proposal(
        U, next(c.id for c in eng.list_contests() if c.entry_fee == 0)
    )
    assert proposal is not None
    version, wallet = eng.state_version, eng.get_user(U).wallet_balance
    wrong = mint_approval("booking", U, "someone_elses_proposal")
    with pytest.raises(ApprovalError):
        eng.confirm_booking(U, proposal.proposal_id, approval=wrong)
    assert eng.state_version == version
    assert eng.get_user(U).wallet_balance == wallet
    assert eng.get_pending_booking("usr_901") is not None

    with pytest.raises(TypeError):
        eng.confirm_booking(U, proposal.proposal_id)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        eng.apply_roster_swap(U, "ind_bat_1", "ind_bat_3")  # type: ignore[call-arg]


def test_engine_swap_with_wrong_token_leaves_roster_untouched() -> None:
    eng = FantasyEngine()
    before = list(eng.get_roster_state(U).players)
    wrong = mint_approval("swap", U, "swap:x:y")
    with pytest.raises(ApprovalError):
        eng.apply_roster_swap(U, "ind_bat_1", "ind_bat_3", approval=wrong)
    assert [p.id for p in eng.get_roster_state(U).players] == [p.id for p in before]


def test_engine_reset_resets_operator() -> None:
    eng = FantasyEngine()
    c = next(c for c in eng.list_contests() if c.entry_fee == 0)
    p = eng.stage_booking_proposal(U, c.id)
    assert p is not None
    res = eng.confirm_booking(U, p.proposal_id, approval=mint_approval("booking", U, p.proposal_id))
    assert res.success and "operator (mock)" in (res.confirmation_message or "")
    eng.reset_state()
    fresh = FantasyEngine()
    assert [e.entry_id for e in eng.list_entries(U)] == [e.entry_id for e in fresh.list_entries(U)]
    assert [c.spots_filled for c in eng.list_contests()] == [
        c.spots_filled for c in fresh.list_contests()
    ]
