"""Task 3.3: captain / vice-captain picks (read-only advice)."""

from __future__ import annotations

import hashlib
from typing import Any

import numpy as np
import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, heuristic_route_intent
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import (
    CaptainPick,
    IntentClassification,
    IntentMode,
    IntentSubtype,
    PlayingXIStatus,
    QueryComplexity,
)
from backend.rag_pipeline import HybridRagPipeline
from backend.semantic_cache import SemanticCache

QUESTIONS = [
    "Who should I captain?",
    "Best vice-captain pick for today?",
    "Which two players should be my C and VC?",
]


def _fake_embed(text: str) -> list[float]:
    seed = int(hashlib.sha256(text.strip().lower().encode()).hexdigest()[:8], 16)
    return list(np.random.default_rng(seed).normal(size=32))


class _Fake:
    def __init__(self, pick: Any = None, fail: bool = False, classify: Any = None) -> None:
        self.pick = pick
        self.fail = fail
        self.classify = classify
        self.pick_calls = 0

    def invoke(self, _payload: Any) -> Any:
        if self.fail:
            raise RuntimeError("down")
        return AIMessage(content="ok")

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(payload: Any) -> Any:
            if self.fail:
                raise RuntimeError("down")
            if schema is IntentClassification:
                if self.classify is not None:
                    return self.classify
                return heuristic_route_intent(str(payload[-1].content))
            if schema is CaptainPick:
                self.pick_calls += 1
                return self.pick(payload) if callable(self.pick) else self.pick
            if schema is QueryComplexity:
                return QueryComplexity(level="SIMPLE", rationale="t")
            raise RuntimeError(f"unexpected {schema}")

        return RunnableLambda(_run)


def _build(fake: _Fake, cache: bool = False):
    eng = FantasyEngine()
    spec = ProviderSpec(
        name="mock",
        display_label="Mock",
        model_id="m-primary",
        fast_model_id="m-fast",
        env_var="GOOGLE_API_KEY",
        active=True,
        supported_models=["m-primary"],
        builder=lambda _m, _t, _r: fake,  # type: ignore[return-value]
    )
    factory = LLMFactory(custom_providers=[spec])
    rag = HybridRagPipeline(llm_factory=factory)
    sc = SemanticCache(embed_fn=_fake_embed, enabled=True) if cache else None
    graph = TwelfthmanAgentGraph(
        fantasy_engine=eng, rag_pipeline=rag, llm_factory=factory, semantic_cache=sc
    )
    return eng, graph


# --- Engine ranking ---


def test_ranking_is_deterministic_and_ordered() -> None:
    eng = FantasyEngine()
    a = eng.rank_captain_candidates("usr_901", limit=5)
    b = eng.rank_captain_candidates("usr_901", limit=5)
    assert [c.player_id for c in a] == [c.player_id for c in b]
    assert len(a) == 5
    keys = [(-c.score, c.player_id) for c in a]
    assert keys == sorted(keys)
    by_id = {p.id: p for p in eng.get_roster_state("usr_901").players}
    for c in a:
        p = by_id[c.player_id]
        assert c.score == pytest.approx(p.venue_avg + p.recent_form_avg)
        assert c.reason


def test_ties_break_by_player_id_ascending() -> None:
    eng = FantasyEngine()
    for pid in list(eng._saved_rosters["usr_901"]):
        eng._players[pid].venue_avg = 10.0
        eng._players[pid].recent_form_avg = 10.0
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901", limit=5)]
    assert ids == sorted(eng._saved_rosters["usr_901"])[:5]


def test_only_confirmed_players_are_ranked() -> None:
    eng = FantasyEngine()
    top = eng.rank_captain_candidates("usr_901")[0].player_id
    eng.apply_toss_status_update(top, PlayingXIStatus.INJURED, "tweak")
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    assert top not in ids


def test_fewer_than_limit_eligible() -> None:
    eng = FantasyEngine()
    ids = list(eng._saved_rosters["usr_901"])
    for pid in ids[2:]:
        eng._players[pid].playing_xi_status = PlayingXIStatus.NOT_IN_PLAYING_XI
    assert len(eng.rank_captain_candidates("usr_901", limit=5)) == 2


def test_ranking_changes_no_state() -> None:
    eng = FantasyEngine()
    v = eng.state_version
    eng.rank_captain_candidates("usr_901")
    assert eng.state_version == v


# --- Routing ---


@pytest.mark.parametrize("q", QUESTIONS + ["Set Hardik as captain"])
def test_heuristic_routes_captain_questions(q: str) -> None:
    c = heuristic_route_intent(q)
    assert c.mode == IntentMode.READ_ONLY_QA
    assert c.intent_subtype == IntentSubtype.CAPTAIN_PICK


def test_heuristic_does_not_hijack_policy_question() -> None:
    c = heuristic_route_intent("What are the fantasy points for a maiden over and captain?")
    assert c.intent_subtype != IntentSubtype.CAPTAIN_PICK


@pytest.mark.parametrize("q", QUESTIONS)
def test_llm_router_captain_pick_reaches_node(q: str) -> None:
    cls = IntentClassification(
        mode=IntentMode.READ_ONLY_QA,
        intent_subtype=IntentSubtype.CAPTAIN_PICK,
        rationale="captain",
    )
    eng, graph = _build(_Fake(pick=None, fail=False, classify=cls))
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    resp = graph.run_chat(q)
    assert resp.rag_trace.intent_subtype == IntentSubtype.CAPTAIN_PICK
    assert resp.captain_pick is not None
    assert resp.captain_pick.captain.player_id in ids


# --- Node ---


def _pick_of(ids: list[str], rationale: str = "Strong form.") -> CaptainPick:
    return CaptainPick(captain_id=ids[0], vice_captain_id=ids[1], rationale=rationale)


def test_valid_llm_pick_is_used() -> None:
    eng = FantasyEngine()
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    _, graph = _build(_Fake(pick=_pick_of([ids[1], ids[0]])))
    resp = graph.run_chat(QUESTIONS[0])
    cp = resp.captain_pick
    assert cp is not None
    assert (cp.captain.player_id, cp.vice_captain.player_id) == (ids[1], ids[0])
    assert cp.provider_used != "deterministic-engine"
    assert resp.mode == IntentMode.READ_ONLY_QA
    assert resp.mode_badge == "Read-Only Q&A Mode"
    assert "fantasy app" in resp.answer.lower()
    assert len(cp.candidates) == 5


def test_out_of_set_pick_is_rejected() -> None:
    eng = FantasyEngine()
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    _, graph = _build(_Fake(pick=CaptainPick(captain_id="nobody", vice_captain_id=ids[0])))
    cp = graph.run_chat(QUESTIONS[0]).captain_pick
    assert cp is not None
    assert (cp.captain.player_id, cp.vice_captain.player_id) == (ids[0], ids[1])
    assert cp.provider_used == "deterministic-engine"


def test_captain_equal_vice_is_rejected() -> None:
    eng = FantasyEngine()
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    _, graph = _build(_Fake(pick=CaptainPick(captain_id=ids[2], vice_captain_id=ids[2])))
    cp = graph.run_chat(QUESTIONS[0]).captain_pick
    assert cp is not None
    assert (cp.captain.player_id, cp.vice_captain.player_id) == (ids[0], ids[1])
    assert cp.provider_used == "deterministic-engine"


def test_ungrounded_number_falls_back_to_template() -> None:
    eng = FantasyEngine()
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    _, graph = _build(_Fake(pick=_pick_of([ids[2], ids[3]], "Averages 987.6 at this venue.")))
    cp = graph.run_chat(QUESTIONS[0]).captain_pick
    assert cp is not None
    assert (cp.captain.player_id, cp.vice_captain.player_id) == (ids[0], ids[1])
    assert "987.6" not in cp.rationale


def test_llm_outage_still_gives_valid_pick() -> None:
    eng = FantasyEngine()
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    _, graph = _build(_Fake(fail=True))
    resp = graph.run_chat(QUESTIONS[0])
    cp = resp.captain_pick
    assert cp is not None
    assert resp.rag_trace.router_provider == "heuristic-fallback"
    assert (cp.captain.player_id, cp.vice_captain.player_id) == (ids[0], ids[1])
    assert cp.captain.player_id != cp.vice_captain.player_id
    assert cp.provider_used == "deterministic-engine"


def test_set_captain_request_is_advice_only_and_changes_nothing() -> None:
    eng, graph = _build(_Fake(fail=True))
    snap = lambda: (  # noqa: E731
        [p.id for p in eng.get_roster_state("usr_901").players],
        eng.get_user("usr_901").wallet_balance,
        len(eng.list_entries("usr_901")),
        eng.state_version,
    )
    before = snap()
    resp = graph.run_chat("Set Hardik as my captain")
    assert resp.mode == IntentMode.READ_ONLY_QA
    assert resp.captain_pick is not None
    assert resp.roster_mutated is False
    assert "fantasy app" in resp.answer.lower()
    assert snap() == before


# --- Cache and facade ---


def test_cache_hit_returns_captain_pick() -> None:
    eng = FantasyEngine()
    ids = [c.player_id for c in eng.rank_captain_candidates("usr_901")]
    fake = _Fake(pick=_pick_of(ids))
    _, graph = _build(fake, cache=True)
    first = graph.run_chat(QUESTIONS[0])
    second = graph.run_chat(QUESTIONS[0])
    assert first.rag_trace.cache_hit is False
    assert second.rag_trace.cache_hit is True
    assert second.captain_pick is not None
    assert second.captain_pick == first.captain_pick
    assert fake.pick_calls == 1


def test_facades_expose_ranking_only_on_read_only_view() -> None:
    _, graph = _build(_Fake(fail=True))
    assert hasattr(graph.read_only_view, "rank_captain_candidates")
    assert not hasattr(graph.staging_view, "rank_captain_candidates")
    assert not hasattr(graph.booking_view, "rank_captain_candidates")
    for name in ("apply_roster_swap", "confirm_booking", "set_captain", "apply_toss_status_update"):
        assert not hasattr(graph.read_only_view, name)
