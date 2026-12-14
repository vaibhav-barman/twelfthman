"""Regression: pin the number of LLM calls per request type (fake provider, always succeeds).

If a change adds an LLM call to a request path, these counts change and the test fails.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agent_graph import TwelfthmanAgentGraph, heuristic_route_intent
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import (
    CaptainPick,
    ChunkRelevanceScore,
    IntentClassification,
    QueryComplexity,
    RerankResult,
    SubQueries,
    SwapRationale,
)
from backend.rag_pipeline import HybridRagPipeline
from backend.semantic_cache import SemanticCache
from backend.telemetry import request_scope, reset_metrics_store


class _Model:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def invoke(self, _payload: Any) -> Any:
        self.log.append("text")
        return AIMessage(content="Withdrawals have a $10.00 minimum [Source: Withdrawal Minimums].")

    def with_structured_output(self, schema: type[BaseModel], **_kw: Any):
        def _run(payload: Any) -> Any:
            self.log.append(schema.__name__)
            if schema is IntentClassification:
                text = str(payload[-1].content) if isinstance(payload, list) else str(payload)
                return heuristic_route_intent(text)
            if schema is SubQueries:
                return SubQueries(queries=["withdrawal minimum", "texas withdrawal"])
            if schema is RerankResult:
                return RerankResult(
                    ranked_chunks=[
                        ChunkRelevanceScore(chunk_id="x", relevance_score=9.0, reason="r")
                    ]
                )
            if schema is QueryComplexity:
                return QueryComplexity(level="SIMPLE", rationale="t")
            if schema is SwapRationale:
                return SwapRationale(summary="Swap improves expected points.")
            if schema is CaptainPick:
                ids = [
                    line.split(":")[0].lstrip("- ")
                    for line in str(payload[-1].content).splitlines()
                    if line.startswith("- ")
                ]
                return CaptainPick(captain_id=ids[0], vice_captain_id=ids[1], rationale="Top form.")
            raise RuntimeError(f"Unexpected schema {schema}")

        return RunnableLambda(_run)


def _graph() -> tuple[TwelfthmanAgentGraph, list[str]]:
    reset_metrics_store()
    log: list[str] = []
    spec = ProviderSpec(
        name="gemini_primary", display_label="G", model_id="m", fast_model_id="m",
        env_var="K", active=True, supported_models=["m"],
        builder=lambda _m, _t, _r: _Model(log),  # type: ignore[return-value]
    )
    factory = LLMFactory(custom_providers=[spec])
    rag = HybridRagPipeline(llm_factory=factory)
    graph = TwelfthmanAgentGraph(
        fantasy_engine=FantasyEngine(),
        rag_pipeline=rag,
        llm_factory=factory,
        semantic_cache=SemanticCache(enabled=False),
    )
    return graph, log


# name -> (message, exact ordered LLM calls). Router call is always first.
CASES = {
    "policy": (
        "What is the minimum withdrawal amount?",
        ["IntentClassification", "SubQueries", "RerankResult", "text"],
    ),
    "advisory": (
        "Who are the best available all-rounders for my team?",
        ["IntentClassification", "text"],
    ),
    "swap": (
        "Swap out Virat Kohli for the best replacement",
        ["IntentClassification", "SwapRationale"],
    ),
    # "should I" makes the heuristic UNSURE, so one fast-tier complexity call is expected.
    "captain": (
        "Who should I captain?",
        ["IntentClassification", "QueryComplexity", "CaptainPick"],
    ),
}


@pytest.mark.parametrize("name", list(CASES))
def test_llm_call_budget(name: str) -> None:
    message, expected = CASES[name]
    graph, log = _graph()
    with request_scope("/chat") as collector:
        graph.run_chat(message, user_id="usr_901")
    assert log == expected
    assert len(collector.llm_calls) == len(expected)
