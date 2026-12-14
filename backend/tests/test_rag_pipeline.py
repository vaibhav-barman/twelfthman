"""Tests for the 4-stage compliance-grounded Hybrid RAG pipeline."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.llm_factory import LLMFactory, ProviderSpec
from backend.models import ChunkRelevanceScore, RerankResult, SubQueries
from backend.rag_pipeline import HybridRagPipeline, load_and_chunk_policies


class _DeterministicRagFakeModel:
    def __init__(self, fail_all: bool = False) -> None:
        self._fail_all = fail_all

    def invoke(self, payload: Any) -> Any:
        if self._fail_all:
            raise RuntimeError("Simulated provider outage")
        return AIMessage(
            content=(
                "Swapping before match lock does not affect your Head-to-Head entry "
                "[Source: Head-to-Head vs Mega Contests], and Texas is an eligible US state "
                "for withdrawals [Source: Eligible US States (Paid Contests and Withdrawals Permitted)]."
            )
        )

    def with_structured_output(self, schema: type[BaseModel]):
        def _run(_payload: Any) -> Any:
            if self._fail_all:
                raise RuntimeError("Simulated structured provider outage")
            if schema is SubQueries:
                return SubQueries(
                    queries=[
                        "Does swapping players before lock affect Head-to-Head contest entry?",
                        "Can verified users withdraw fantasy winnings in Texas?",
                    ]
                )
            if schema is RerankResult:
                return RerankResult(
                    ranked_chunks=[
                        ChunkRelevanceScore(
                            chunk_id="contest_rules__2_head_to_head_vs_mega_contests",
                            relevance_score=9.8,
                            reason="Directly covers H2H swap impact.",
                        ),
                        ChunkRelevanceScore(
                            chunk_id="us_state_compliance__2_eligible_us_states_paid_contests_and",
                            relevance_score=9.7,
                            reason="Directly covers Texas eligibility.",
                        ),
                    ]
                )
            raise RuntimeError(f"Unexpected schema {schema}")

        return RunnableLambda(_run)


def _fake_factory(fail_all: bool = False) -> LLMFactory:
    fake = _DeterministicRagFakeModel(fail_all=fail_all)
    spec = ProviderSpec(
        name="fake_primary",
        display_label="Fake Primary",
        model_id="fake-model",
        fast_model_id="fake-fast",
        env_var="FAKE_KEY",
        active=True,
        supported_models=["fake-model"],
        builder=lambda _m, _t, _r: fake,  # type: ignore[return-value]
    )
    return LLMFactory(custom_providers=[spec])


def test_stage1_section_chunking_attaches_rich_metadata() -> None:
    chunks = load_and_chunk_policies()
    assert len(chunks) >= 14
    doc_types = {c.doc_type for c in chunks}
    assert doc_types == {
        "contest_rules",
        "us_state_compliance",
        "kyc_and_withdrawals",
        "fantasy_scoring",
    }
    assert all(c.section_title and c.jurisdiction and c.source_file for c in chunks)


def test_hybrid_rrf_retrieves_h2h_texas_and_scoring_sections() -> None:
    rag = HybridRagPipeline(llm_factory=_fake_factory(fail_all=False))

    # Compound query (Demo Chip 1)
    bundle = rag.answer_question(
        "Does swapping now affect my Head-to-Head entry, and can I withdraw in Texas?"
    )
    assert len(bundle.sub_queries) == 2
    assert len(bundle.citations) == 3
    titles = " | ".join(c.section_title for c in bundle.citations).lower()
    assert "head-to-head" in titles
    assert "eligible us states" in titles or "withdrawal" in titles
    assert "[Source:" in bundle.answer
    assert bundle.provider_used == "fake_primary"

    # Scoring query (Demo Chip 2) via direct Stage 3 RRF
    scoring_hits = rag.hybrid_search_rrf(
        ["maiden over fantasy points", "captain 2x multiplier points"], top_k=5
    )
    scoring_titles = [h.chunk.section_title.lower() for h in scoring_hits]
    assert any("bowling" in t or "maiden" in t for t in scoring_titles)
    assert any("captain" in t for t in scoring_titles)


def test_rag_graceful_degradation_when_all_providers_fail() -> None:
    rag = HybridRagPipeline(llm_factory=_fake_factory(fail_all=True))
    bundle = rag.answer_question(
        "What is the minimum withdrawal amount and when is a W-9 required?"
    )
    # Stage 2 heuristic splitter + Stage 3 RRF still return top-3 real citations
    assert len(bundle.sub_queries) >= 1
    assert len(bundle.citations) == 3
    # Stage 4 honestly reports unavailability rather than hallucinating
    assert "temporarily unavailable" in bundle.answer.lower()
    assert bundle.provider_used == "unavailable"
    assert len(bundle.fallbacks_tried) >= 1


def test_second_pipeline_reuses_cached_embeddings(monkeypatch) -> None:
    from backend import embeddings

    embeddings.clear_embedding_cache()
    first = HybridRagPipeline(llm_factory=_fake_factory())
    chunk_texts = {c.content for c in first._chunks}

    embedded: list[str] = []
    embedder = embeddings.get_embedder(first._embedding_model_name)
    original = embedder.embed

    def spy(texts, *args, **kwargs):
        texts = list(texts)
        embedded.extend(texts)
        return original(texts, *args, **kwargs)

    monkeypatch.setattr(embedder, "embed", spy)
    second = HybridRagPipeline(llm_factory=_fake_factory())

    assert embeddings.get_embedder(second._embedding_model_name) is embedder
    assert not (set(embedded) & chunk_texts)
    assert len(second._chunks) == len(first._chunks)
