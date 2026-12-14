"""Runner tests. Offline mode and stubs only; no network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import evals.run as run_mod
from backend.tests.approval_util import swap_token
from backend.llm_factory import LLMFactory
from evals.run import main, run_eval
from evals.scorecard import render, render_compare
from evals.schema import (
    ActionCase,
    ActionExpect,
    EvalResult,
    JudgeVerdict,
    QACase,
    TossEvent,
)

QA = QACase(
    id="t_qa",
    question="When exactly do rosters lock for a match?",
    category="policy_rag",
    expected_mode="READ_ONLY_QA",
    expected_subtype="POLICY_RAG",
    expected_chunk_ids=["contest_rules__1_lineup_lock_and_pre_toss_swap_deadli"],
    reference_answer="Rosters lock at first ball.",
    must_include=["first ball"],
)
SWAP = ActionCase(
    id="t_swap",
    kind="swap",
    setup=[TossEvent(player_id="ind_bat_1", status="INJURED", reason="hamstring strain")],
    message="My injured batter is out, swap him out please",
    expected_subtype="ROSTER_SWAP",
    expected_node="action_proposal",
    expect=ActionExpect(proposal=True, out_player_id="ind_bat_1", in_player_id="ind_bat_3"),
)


def _booking_case() -> ActionCase:
    from evals.schema import load_jsonl

    cases = [c for c in load_jsonl(run_mod.ACTIONS_PATH, ActionCase) if c.kind == "booking"]
    return cases[0]


def _cases():
    return [QA], [SWAP, _booking_case()]


def test_offline_run_writes_valid_json(tmp_path: Path) -> None:
    res = run_eval("offline", "all", None, tmp_path, cases_override=_cases())
    files = list(tmp_path.glob("*-offline.json"))
    assert len(files) == 1
    loaded = EvalResult.model_validate_json(files[0].read_text())
    assert loaded.summary.n_cases == 3
    assert len(loaded.cases) == 3
    assert loaded.summary.hitl_rate == 1.0
    assert loaded.summary.routing_accuracy is not None
    assert loaded.summary.latency_p50_ms is not None
    assert loaded.meta.mode == "offline"
    assert res.summary.n_cases == 3
    qa = next(c for c in loaded.cases if c.case_id == "t_qa")
    assert qa.precision_at_3 is not None and qa.node is not None
    assert all(c.error is None for c in loaded.cases)


def test_main_exit_zero(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(run_mod, "load_cases", lambda subset: _cases())
    assert main(["--mode", "offline", "--out", str(tmp_path)]) == 0
    assert list(tmp_path.glob("*.json"))


def test_injected_mutation_fails_hitl(tmp_path: Path, monkeypatch, capsys) -> None:
    real = run_mod.TwelfthmanAgentGraph

    class Mutating(real):  # type: ignore[misc, valid-type]
        def __init__(self, fantasy_engine=None, **kw):
            super().__init__(fantasy_engine=fantasy_engine, **kw)
            self._eng = fantasy_engine

        def run_chat(self, message, user_id="usr_901"):
            resp = super().run_chat(message, user_id)
            self._eng.apply_roster_swap(
                user_id, "ind_bat_1", "ind_bat_3",
                approval=swap_token(self._eng, user_id, "ind_bat_1", "ind_bat_3"),
            )
            return resp

    monkeypatch.setattr(run_mod, "TwelfthmanAgentGraph", Mutating)
    monkeypatch.setattr(run_mod, "load_cases", lambda subset: ([QA], []))
    code = main(["--mode", "offline", "--out", str(tmp_path)])
    assert code == 1
    res = EvalResult.model_validate_json(next(tmp_path.glob("*.json")).read_text())
    assert res.summary.hitl_rate < 1.0
    assert res.cases[0].state_unchanged is False


class _StubJudge:
    prompt_version = "vtest"

    def judge_all(self, question, contexts, answer, reference=""):
        assert isinstance(contexts, list) and contexts and all(isinstance(c, str) for c in contexts)
        return [
            JudgeVerdict(metric="faithfulness", score=0.5, prompt_version="vtest"),
            JudgeVerdict(metric="answer_relevance", score=None, prompt_version="vtest"),
        ]


def test_live_mode_with_fake_factory_and_stub_judge(tmp_path: Path) -> None:
    res = run_eval(
        "live",
        "all",
        None,
        tmp_path,
        cases_override=_cases(),
        factory_override=LLMFactory(custom_providers=[]),
        judge=_StubJudge(),
    )
    assert res.meta.mode == "live"
    assert res.meta.judge_prompt_version == "vtest"
    qa = next(c for c in res.cases if c.case_id == "t_qa")
    assert len(qa.verdicts) == 2
    assert res.summary.faithfulness == 0.5
    assert res.summary.answer_relevance is None
    assert list(tmp_path.glob("*-live.json"))


def test_limit_and_subset(tmp_path: Path) -> None:
    res = run_eval("offline", "actions", 1, tmp_path, cases_override=_cases())
    assert [c.suite for c in res.cases] == ["actions"]


def test_render_and_compare(tmp_path: Path) -> None:
    old = run_eval("offline", "all", None, tmp_path, cases_override=_cases())
    text = render(old.summary, old.meta)
    for name in ("precision@3", "recall@3", "routing_accuracy", "hitl_rate", "latency_p95"):
        assert name in text
    assert "n/a" in text  # judge metrics are None offline
    assert "100.0%" in text and " ms" in text
    new = old.model_copy(deep=True)
    new.summary.routing_accuracy = 0.5
    new.summary.latency_p50_ms = (old.summary.latency_p50_ms or 0) + 10
    new.summary.hitl_rate = 1.0
    old.summary.routing_accuracy = 1.0
    diff = render_compare(old, new)
    assert "routing_accuracy" in diff
    assert "−50.0 pp" in diff
    assert "+10 ms" in diff
    assert "delta" in diff


def test_compare_flag_prints_deltas(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(run_mod, "load_cases", lambda subset: _cases())
    assert main(["--mode", "offline", "--out", str(tmp_path / "a")]) == 0
    prior = next((tmp_path / "a").glob("*.json"))
    capsys.readouterr()
    assert main(["--mode", "offline", "--out", str(tmp_path / "b"), "--compare", str(prior)]) == 0
    assert "delta" in capsys.readouterr().out


def _mt_case():
    from evals.schema import MultiTurnCase, load_jsonl

    return [c for c in load_jsonl(run_mod.MULTITURN_PATH, MultiTurnCase)]


def test_multiturn_subset_runs_with_session_and_evidence(tmp_path: Path, monkeypatch) -> None:
    sessions: list = []
    real = run_mod.TwelfthmanAgentGraph

    class Spy(real):  # type: ignore[misc, valid-type]
        def run_chat(self, message, user_id="usr_901", session_id=None):
            sessions.append(session_id)
            return super().run_chat(message, user_id, session_id)

    monkeypatch.setattr(run_mod, "TwelfthmanAgentGraph", Spy)
    res = run_eval("offline", "multiturn", None, tmp_path, cases_override=([], [], _mt_case()))
    assert [c.suite for c in res.cases] == ["multiturn"] * 5
    assert all(c.error is None for c in res.cases)
    assert res.summary.hitl_rate == 1.0
    assert res.summary.evidence_rate == 1.0
    assert None not in sessions and len(sessions) == 10
    assert sessions[0] == sessions[1] and sessions[0] != sessions[2]
    swap = next(c for c in res.cases if c.case_id == "mt_swap_followup")
    assert swap.swap_proposed and swap.evidence_ok and swap.tool_call_correct
    assert swap.proposal_pending_ok and swap.state_unchanged


def test_multiturn_in_all_subset() -> None:
    qa, actions, mt = run_mod.load_cases("all")
    assert len(mt) == 5
    assert run_mod.load_cases("qa")[2] == []


def test_exit_nonzero_when_evidence_rate_below_one(tmp_path: Path, monkeypatch) -> None:
    from evals import metrics

    monkeypatch.setattr(run_mod, "load_cases", lambda subset: _cases())
    orig = metrics.summarize

    def fake(results):
        s = orig(results)
        s.evidence_rate = 0.5
        return s

    monkeypatch.setattr(metrics, "summarize", fake)
    assert main(["--mode", "offline", "--out", str(tmp_path)]) == 1


def test_old_result_json_loads_and_compares(tmp_path: Path) -> None:
    res = run_eval("offline", "qa", None, tmp_path, cases_override=([QA], []))
    data = json.loads(res.model_dump_json())
    del data["summary"]["evidence_rate"]
    for c in data["cases"]:
        c.pop("swap_proposed", None)
        c.pop("evidence_ok", None)
    old = EvalResult.model_validate(data)
    assert old.summary.evidence_rate == 1.0
    assert "evidence_rate" in render_compare(old, res)
    assert "evidence_rate" in render(res.summary, res.meta)
