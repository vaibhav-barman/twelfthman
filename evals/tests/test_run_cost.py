"""Cost/latency fields, repeat pass and scorecard rows (WS2 gate). No network."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

import evals.run as run_mod
from backend.agent_graph import heuristic_route_intent
from backend.tests.approval_util import swap_token
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import (
    ChunkRelevanceScore,
    IntentClassification,
    QueryComplexity,
    RerankResult,
    SubQueries,
)
from backend.semantic_cache import SemanticCache
from evals import metrics, scorecard
from evals.run import main, run_eval
from evals.schema import ActionCase, CaseResult, EvalResult, QACase
from evals.tests.test_run import QA, SWAP, _cases

RESULTS = Path(run_mod.DEFAULT_OUT)


def _embed(text: str) -> list[float]:
    seed = int(hashlib.sha256(text.strip().lower().encode()).hexdigest()[:8], 16)
    return list(np.random.default_rng(seed).normal(size=32))


class _Model:
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    def invoke(self, _payload: Any) -> Any:
        return AIMessage(content="Rosters lock at first ball [Source: Lineup Lock].")

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            if schema is IntentClassification:
                text = str(payload[-1].content) if isinstance(payload, list) else str(payload)
                return heuristic_route_intent(text)
            if schema is SubQueries:
                return SubQueries(queries=["roster lock time", "lineup lock"])
            if schema is RerankResult:
                return RerankResult(
                    ranked_chunks=[
                        ChunkRelevanceScore(
                            chunk_id="contest_rules__1_lineup_lock_and_pre_toss_swap_deadli",
                            relevance_score=9.0,
                            reason="r",
                        )
                    ]
                )
            if schema is QueryComplexity:
                return QueryComplexity(level="COMPLEX", rationale="t")
            raise RuntimeError(schema)

        return RunnableLambda(_run)


def _fake_factory() -> LLMFactory:
    spec = ProviderSpec(
        name="gemini_primary",
        display_label="Gemini Primary",
        model_id="gemini-4-hydrogen",
        fast_model_id="gemini-3.5-flash-lite",
        env_var="GOOGLE_API_KEY",
        active=True,
        supported_models=["gemini-4-hydrogen"],
        builder=lambda m, _t, _r: _Model(m),  # type: ignore[return-value]
    )
    return LLMFactory(custom_providers=[spec])


@pytest.fixture
def cached_graph(monkeypatch):
    real = run_mod.TwelfthmanAgentGraph

    class Cached(real):  # type: ignore[misc, valid-type]
        def __init__(self, **kw):
            super().__init__(semantic_cache=SemanticCache(embed_fn=_embed, enabled=True), **kw)

    monkeypatch.setattr(run_mod, "TwelfthmanAgentGraph", Cached)


def test_offline_run_writes_cost_fields(tmp_path: Path) -> None:
    res = run_eval("offline", "all", None, tmp_path, cases_override=_cases())
    loaded = EvalResult.model_validate_json(next(tmp_path.glob("*-offline.json")).read_text())
    s = loaded.summary
    assert s.total_cost_usd == 0.0 and s.avg_cost_per_case_usd == 0.0
    assert s.total_input_tokens == 0 and s.total_output_tokens == 0
    assert s.avg_llm_calls_per_case is not None
    assert s.repeat_cache_hit_rate == 0.0  # offline answers are never cached
    assert s.repeat_latency_p50_ms is not None
    qa = next(c for c in res.cases if c.suite == "qa")
    assert qa.repeat_cache_hit is False and qa.repeat_latency_ms is not None
    assert qa.complexity is not None


def test_repeat_pass_records_cache_hit_with_fake_factory(tmp_path: Path, cached_graph) -> None:
    res = run_eval(
        "live", "qa", None, tmp_path, cases_override=([QA], []),
        factory_override=_fake_factory(), judge=_NoJudge(),
    )
    qa = res.cases[0]
    assert qa.error is None
    assert qa.cache_hit is False  # first pass is a miss
    assert qa.llm_calls > 1
    assert qa.repeat_cache_hit is True
    assert qa.repeat_latency_ms is not None
    assert qa.hitl_ok and qa.state_unchanged
    assert res.summary.repeat_cache_hit_rate == 1.0
    assert res.summary.repeat_latency_p50_ms == qa.repeat_latency_ms
    assert res.summary.complexity_mix == {qa.complexity: 1}


def test_no_repeat_skips_repeat(tmp_path: Path, cached_graph) -> None:
    res = run_eval(
        "live", "qa", None, tmp_path, cases_override=([QA], []),
        factory_override=_fake_factory(), judge=_NoJudge(), repeat=False,
    )
    assert res.cases[0].repeat_cache_hit is None
    assert res.cases[0].repeat_latency_ms is None
    assert res.summary.repeat_cache_hit_rate is None
    assert res.summary.repeat_latency_p50_ms is None


def test_no_repeat_cli_flag(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(run_mod, "load_cases", lambda subset: _cases())
    assert main(["--mode", "offline", "--out", str(tmp_path), "--no-repeat"]) == 0
    res = EvalResult.model_validate_json(next(tmp_path.glob("*.json")).read_text())
    assert all(c.repeat_cache_hit is None for c in res.cases)


def test_actions_never_repeat(tmp_path: Path) -> None:
    res = run_eval("offline", "actions", None, tmp_path, cases_override=([], [SWAP]))
    assert res.cases[0].repeat_cache_hit is None
    assert res.summary.repeat_cache_hit_rate is None


def test_repeat_not_counted_in_first_pass_and_mutation_fails_hitl(
    tmp_path: Path, monkeypatch
) -> None:
    real = run_mod.TwelfthmanAgentGraph

    class MutateOnSecond(real):  # type: ignore[misc, valid-type]
        def __init__(self, fantasy_engine=None, **kw):
            super().__init__(fantasy_engine=fantasy_engine, **kw)
            self._eng, self._n = fantasy_engine, 0

        def run_chat(self, message, user_id="usr_901"):
            resp = super().run_chat(message, user_id)
            self._n += 1
            if self._n == 2:
                self._eng.apply_roster_swap(
                    user_id, "ind_bat_1", "ind_bat_3",
                    approval=swap_token(self._eng, user_id, "ind_bat_1", "ind_bat_3"),
                )
            return resp

    monkeypatch.setattr(run_mod, "TwelfthmanAgentGraph", MutateOnSecond)
    res = run_eval("offline", "qa", None, tmp_path, cases_override=([QA], []))
    c = res.cases[0]
    assert c.hitl_ok is False and c.state_unchanged is False
    assert res.summary.hitl_rate == 0.0


class _NoJudge:
    prompt_version = "v0"

    def judge_all(self, *a, **k):
        return []


def test_summary_math_known_values() -> None:
    def cr(i, suite="qa", **kw):
        return CaseResult(case_id=str(i), suite=suite, latency_ms=10.0, **kw)

    cases = [
        cr(1, llm_calls=4, input_tokens=100, output_tokens=20, cost_usd=0.002,
           complexity="COMPLEX", repeat_cache_hit=True, repeat_latency_ms=5.0),
        cr(2, llm_calls=2, input_tokens=50, output_tokens=10, cost_usd=0.001,
           complexity="SIMPLE", repeat_cache_hit=False, repeat_latency_ms=15.0),
        cr(3, llm_calls=0, complexity="COMPLEX", repeat_cache_hit=True, repeat_latency_ms=25.0),
        cr(4, suite="actions", llm_calls=6, cost_usd=0.003, input_tokens=10, output_tokens=5),
    ]
    s = metrics.summarize(cases)
    assert s.total_cost_usd == pytest.approx(0.006)
    assert s.avg_cost_per_case_usd == pytest.approx(0.0015)
    assert s.total_input_tokens == 160 and s.total_output_tokens == 35
    assert s.avg_llm_calls_per_case == 3.0
    assert s.repeat_cache_hit_rate == pytest.approx(2 / 3)
    assert s.repeat_latency_p50_ms == 15.0
    assert s.complexity_mix == {"COMPLEX": 2, "SIMPLE": 1}


def test_summary_without_repeats() -> None:
    s = metrics.summarize([CaseResult(case_id="a", suite="qa", latency_ms=1.0)])
    assert s.repeat_cache_hit_rate is None and s.repeat_latency_p50_ms is None


def test_old_result_files_load_and_compare() -> None:
    files = [RESULTS / "20261214T155647Z-offline.json", RESULTS / "20261214T161753Z-live.json"]
    assert len(files) >= 2
    loaded = [EvalResult.model_validate_json(f.read_text()) for f in files]
    for r in loaded:
        assert r.cases[0].llm_calls == 0 and r.cases[0].repeat_cache_hit is None
        assert r.summary.avg_cost_per_case_usd is None
        assert "n/a" in scorecard.render(r.summary, r.meta)
    out = scorecard.render_compare(loaded[0], loaded[1])
    assert "avg_cost/case" in out and "repeat_cache_hit" in out


def test_scorecard_rows_and_deltas() -> None:
    cases = [CaseResult(case_id="a", suite="qa", latency_ms=1.0, cost_usd=0.0123,
                        input_tokens=1000, output_tokens=200, llm_calls=3,
                        repeat_cache_hit=True, repeat_latency_ms=7.0)]
    from evals.schema import RunMetadata

    meta = RunMetadata(timestamp="t", git_sha="x", mode="offline")
    new = EvalResult(meta=meta, cases=cases, summary=metrics.summarize(cases))
    text = scorecard.render(new.summary, new.meta)
    assert "$0.0123" in text and "1000" in text and "200" in text
    assert "3.00" in text and "100.0%" in text and "7 ms" in text
    old = new.model_copy(deep=True)
    old.summary.avg_cost_per_case_usd = 0.0100
    old.summary.repeat_cache_hit_rate = None
    diff = scorecard.render_compare(old, new)
    assert "+$0.0023" in diff
    assert "n/a" in diff
