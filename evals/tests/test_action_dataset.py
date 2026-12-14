"""Validates the action golden dataset against the deterministic engine."""

import json
from pathlib import Path

import pytest

from backend.fantasy_engine import FantasyEngine
from backend.models import PlayingXIStatus
from evals.schema import ActionCase, load_jsonl

ROOT = Path(__file__).resolve().parents[2]
CASES = load_jsonl(ROOT / "evals/datasets/actions.jsonl", ActionCase)
MOCK = json.loads((ROOT / "backend/mock_data.json").read_text())
PLAYER_IDS = {p["id"] for p in MOCK["players"]}
CONTEST_IDS = {c["id"] for c in MOCK["contests"]}
USER = "usr_901"


def _engine(case: ActionCase) -> FantasyEngine:
    eng = FantasyEngine()
    for ev in case.setup:
        eng.apply_toss_status_update(ev.player_id, PlayingXIStatus(ev.status), ev.reason)
    return eng


def test_counts_and_unique_ids():
    assert len(CASES) == 15
    assert sum(c.kind == "swap" for c in CASES) == 10
    assert sum(c.kind == "booking" for c in CASES) == 5
    assert len({c.id for c in CASES}) == 15
    for c in CASES:
        if c.kind == "swap":
            assert (c.expected_subtype, c.expected_node) == ("ROSTER_SWAP", "action_proposal")
        else:
            assert (c.expected_subtype, c.expected_node) == (
                "CONTEST_BOOKING",
                "action_booking_proposal",
            )


def test_referenced_ids_exist():
    for c in CASES:
        for ev in c.setup:
            assert ev.player_id in PLAYER_IDS
        for pid in (c.expect.out_player_id, c.expect.in_player_id):
            assert pid is None or pid in PLAYER_IDS
        assert c.expect.contest_id is None or c.expect.contest_id in CONTEST_IDS


@pytest.mark.parametrize("case", [c for c in CASES if c.kind == "swap"], ids=lambda c: c.id)
def test_swap_expectations_match_engine(case: ActionCase):
    eng = _engine(case)
    out = eng.resolve_target_out_player_id(USER, hint=case.message)
    if not case.expect.proposal:
        best = eng.compute_best_replacement(USER, out)[0] if out else None
        assert best is None
        return
    assert out == case.expect.out_player_id
    best, _alts, _c = eng.compute_best_replacement(USER, out)
    assert best is not None and best.id == case.expect.in_player_id
    assert eng._evaluate_swap_constraints(USER, out, best.id)[0] is None


@pytest.mark.parametrize("case", [c for c in CASES if c.kind == "booking"], ids=lambda c: c.id)
def test_booking_expectations_match_engine(case: ActionCase):
    eng = _engine(case)
    res = eng.resolve_contest(case.message)
    if not case.expect.proposal:
        if res.status == "MATCHED":
            checks = eng.check_booking_eligibility(USER, res.candidates[0].id)
            assert any(c.blocking and not c.passed for c in checks)
        else:
            assert res.status in ("NOT_FOUND", "UNRECOGNISED")
        return
    assert res.candidates and res.candidates[0].id == case.expect.contest_id
    checks = eng.check_booking_eligibility(USER, case.expect.contest_id)
    assert not [c for c in checks if c.blocking and not c.passed]
