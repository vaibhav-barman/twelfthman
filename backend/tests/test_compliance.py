"""4.3 compliance gates: region and age rules come from config, not code."""

from __future__ import annotations

import copy
import json
from datetime import date

import pytest

from backend.compliance import (
    ComplianceChecker,
    check_age,
    check_region,
    compliance_config_response,
    reload_compliance,
)
from backend.config import get_settings
from backend.fantasy_engine import FantasyEngine
from backend.models import BookingErrorCode, IntentMode
from backend.tests.approval_util import booking_token
from backend.tests.test_api import _create_test_client
from backend.tests.test_router import _build_test_graph

RAW = json.loads(get_settings().compliance_config_file.read_text())


def _dob_for_age(age: int) -> date:
    t = date.today()
    return date(t.year - age, t.month, 1)  # birthday already passed this month


@pytest.mark.parametrize("code", ["WA", "ID", "MT", "NV", "ON"])
def test_denylist_blocks_paid_with_state_restricted(code: str) -> None:
    res = check_region(code, paid=True)
    assert not res.allowed and res.error_code == BookingErrorCode.STATE_RESTRICTED
    assert code in res.message


def test_free_contests_unaffected_by_region_rules() -> None:
    for code in ("WA", "ON", "TX", "ZZ"):
        assert check_region(code, paid=False).allowed
    assert check_region("TX", paid=True).allowed


def test_allowlist_mode_blocks_unlisted_region() -> None:
    cfg = copy.deepcopy(RAW)
    cfg["mode"] = "allowlist"
    checker = ComplianceChecker(cfg)
    res = checker.check_region("ZZ", paid=True)
    assert not res.allowed and res.error_code == BookingErrorCode.REGION_NOT_ALLOWED
    assert checker.check_region("TX", paid=True).allowed
    assert checker.check_region("ZZ", paid=False).allowed


def test_paid_contests_allowed_false_blocks_paid_only() -> None:
    cfg = copy.deepcopy(RAW)
    cfg["denylist"] = []
    cfg["regions"]["TX"]["paid_contests_allowed"] = False
    checker = ComplianceChecker(cfg)
    assert checker.check_region("TX", paid=True).error_code == BookingErrorCode.STATE_RESTRICTED
    assert checker.check_region("TX", paid=False).allowed


def test_age_gate_uses_region_minimum() -> None:
    assert check_age(20, "MA").error_code == BookingErrorCode.UNDERAGE
    assert check_age(20, "TX").allowed
    assert check_age(21, "MA").allowed
    assert check_age(18, "BC").error_code == BookingErrorCode.UNDERAGE
    assert check_age(18, "ZZ").allowed  # default_min_age 18
    assert check_age(17, "ZZ").error_code == BookingErrorCode.UNDERAGE


def test_unknown_age_is_blocked_for_paid_entries() -> None:
    # Fail closed (SEC-07): without a date of birth the age rule cannot pass.
    result = check_age(None, "MA")
    assert not result.allowed and result.error_code == BookingErrorCode.AGE_UNVERIFIED


def test_reload_picks_up_config_change(tmp_path, monkeypatch) -> None:
    cfg = copy.deepcopy(RAW)
    cfg["default_min_age"] = 25
    path = tmp_path / "c.json"
    path.write_text(json.dumps(cfg))
    assert ComplianceChecker.from_path(path).check_age(20, "ZZ").error_code == BookingErrorCode.UNDERAGE
    assert reload_compliance().default_min_age == RAW["default_min_age"]


# --- engine integration ---


def _eligibility(eng: FantasyEngine, contest_id: str) -> dict[str, bool]:
    return {c.code: c.passed for c in eng.check_booking_eligibility("usr_901", contest_id)}


def test_engine_blocks_restricted_state_for_paid_not_free() -> None:
    eng = FantasyEngine()
    eng.get_user("usr_901").state = "WA"
    assert _eligibility(eng, "ct_small_5")["STATE_RESTRICTED"] is False
    assert _eligibility(eng, "ct_free_practice")["STATE_RESTRICTED"] is True


def test_engine_underage_in_ma_blocked_but_allowed_in_tx() -> None:
    eng = FantasyEngine()
    user = eng.get_user("usr_901")
    user.date_of_birth = _dob_for_age(20)
    user.state = "MA"
    assert _eligibility(eng, "ct_small_5")["UNDERAGE"] is False
    assert _eligibility(eng, "ct_free_practice")["UNDERAGE"] is True
    user.state = "TX"
    assert _eligibility(eng, "ct_small_5")["UNDERAGE"] is True


def test_no_dob_is_blocked_for_paid_contests() -> None:
    eng = FantasyEngine()
    user = eng.get_user("usr_901")
    user.date_of_birth = None
    user.state = "MA"
    assert _eligibility(eng, "ct_small_5")["AGE_UNVERIFIED"] is False
    assert eng.stage_booking_proposal("usr_901", "ct_small_5") is None


def test_user_who_becomes_ineligible_is_refused_at_confirm() -> None:
    eng = FantasyEngine()
    proposal = eng.stage_booking_proposal("usr_901", "ct_small_5")
    assert proposal is not None
    user = eng.get_user("usr_901")
    wallet, entries = user.wallet_balance, len(eng.list_entries("usr_901"))
    user.date_of_birth = _dob_for_age(20)
    user.state = "MA"
    result = eng.confirm_booking(
        "usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)
    )
    assert not result.success and result.error_code == BookingErrorCode.UNDERAGE
    assert eng.get_user("usr_901").wallet_balance == wallet
    assert len(eng.list_entries("usr_901")) == entries
    assert eng._operator.list_entries("usr_901") == eng.list_entries("usr_901")

    user.date_of_birth = None
    user.state = "WA"
    result = eng.confirm_booking(
        "usr_901", proposal.proposal_id, approval=booking_token("usr_901", proposal.proposal_id)
    )
    assert result.error_code == BookingErrorCode.STATE_RESTRICTED
    assert len(eng.list_entries("usr_901")) == entries


# --- agent path ---


@pytest.mark.parametrize(
    ("state", "dob_age", "code"),
    [("WA", None, "STATE_RESTRICTED"), ("MA", 20, "UNDERAGE")],
)
def test_agent_refuses_booking_for_ineligible_user(state, dob_age, code) -> None:
    eng, graph = _build_test_graph()
    user = eng.get_user("usr_901")
    user.state = state
    if dob_age is not None:
        user.date_of_birth = _dob_for_age(dob_age)
    before = len(eng.list_entries("usr_901"))
    resp = graph.run_chat("Book me into the $10 head-to-head")
    assert resp.mode == IntentMode.ACTION_PROPOSAL
    assert resp.booking_proposal is None
    assert eng.get_pending_booking("usr_901") is None
    assert len(eng.list_entries("usr_901")) == before
    assert ("Paid contests are not available in WA" if code == "STATE_RESTRICTED"
            else "at least 21") in resp.answer
    assert "Free Practice" in resp.answer


# --- endpoint ---


def test_config_endpoint_shape() -> None:
    client = _create_test_client()
    resp = client.get("/api/v1/compliance/config")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {
        "mode", "default_min_age", "regions", "responsible_gaming", "disclaimer", "synthetic"
    }
    assert body == json.loads(compliance_config_response().model_dump_json())
    by_code = {r["code"]: r for r in body["regions"]}
    assert by_code["MA"]["min_age"] == 21 and by_code["WA"]["paid_contests_allowed"] is False
    assert body["responsible_gaming"]["links"][0].keys() == {"label", "url"}
