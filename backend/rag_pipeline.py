"""Advanced 4-Stage Compliance-Grounded Hybrid RAG Pipeline (Strictly Read-Only).

Stages:
  1. Metadata-rich section chunking by `##` headers (`doc_type`, `section_title`, `jurisdiction`)
  2. Query transformation: decompose compound questions into 2-3 targeted sub-queries (fast LLM chain)
  3. Hybrid search + RRF: in-memory Qdrant dense vectors (`fastembed` BAAI/bge-small-en-v1.5)
     + `rank_bm25` (BM25Okapi) sparse retrieval fused via RRF `score = 1 / (60 + rank)` -> top-8
  4. Rerank + Chain-of-Verification (CoV) grounding: LLM relevance scoring reduces top-8 to top-3
     (gracefully falls back to RRF order on failure), followed by strict citation-grounded generation.

STRUCTURAL GUARANTEE: This module has ZERO imports or references to roster mutation functions.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langsmith import traceable
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct
from rank_bm25 import BM25Okapi

from backend.config import get_settings
from backend.embeddings import embed_query, embed_texts_cached, get_embedder
from backend.llm_factory import AllProvidersFailedError, LLMFactory, get_llm_factory
from backend.models import (
    CitationItem,
    FallbackAttempt,
    RerankResult,
    SubQueries,
)
from backend.vector_store import collection_name, ensure_collection, make_qdrant_client


def _drop_self(inputs: dict) -> dict:
    return {k: v for k, v in inputs.items() if k != "self"}

logger = logging.getLogger("twelfthman.rag_pipeline")

COLLECTION_NAME = "twelfthman_policies"
RRF_K = 60
TOP_K_PER_RETRIEVER = 8
TOP_K_AFTER_RRF = 8
TOP_K_AFTER_RERANK = 3

DOC_METADATA_MAP: dict[str, tuple[str, str]] = {
    "contest_rules.md": ("contest_rules", "US_CA_GLOBAL"),
    "us_state_compliance.md": ("us_state_compliance", "US_STATES_AND_CANADA"),
    "kyc_and_withdrawals.md": ("kyc_and_withdrawals", "US_CA_PAYOUTS_TAX"),
    "fantasy_scoring.md": ("fantasy_scoring", "T20_SCORING_RULES"),
}


@dataclass(frozen=True)
class PolicyChunk:
    chunk_id: str
    point_id: int
    source_file: str
    doc_type: str
    section_title: str
    jurisdiction: str
    content: str


@dataclass
class RetrievedChunk:
    chunk: PolicyChunk
    rrf_score: float
    rerank_score: float | None = None


@dataclass
class RagAnswerBundle:
    answer: str
    sub_queries: list[str]
    citations: list[CitationItem]
    provider_used: str
    model_used: str
    fallbacks_tried: list[FallbackAttempt] = field(default_factory=list)


def _tokenize_bm25(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _infer_section_jurisdiction(
    filename: str, section_title: str, default_jurisdiction: str
) -> str:
    title_l = section_title.lower()
    if "canad" in title_l or "ontario" in title_l or "quebec" in title_l:
        return "CANADA_PROVINCES"
    if "restricted us" in title_l:
        return "US_RESTRICTED_STATES"
    if "eligible us" in title_l or "texas" in title_l:
        return "US_ELIGIBLE_STATES"
    if "uigea" in title_l:
        return "US_FEDERAL_UIGEA"
    if "tax" in title_l or "w-9" in title_l or "600" in title_l:
        return "US_IRS_TAX"
    return default_jurisdiction


def load_and_chunk_policies(policies_dir: Path | None = None) -> list[PolicyChunk]:
    """Stage 1: Split every policy markdown file by `##` headers with rich metadata."""
    directory = policies_dir or get_settings().policies_dir
    if not directory.exists():
        raise FileNotFoundError(f"Policies directory not found: {directory}")

    chunks: list[PolicyChunk] = []
    point_id = 1

    for md_path in sorted(directory.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        doc_type, default_jur = DOC_METADATA_MAP.get(
            md_path.name, (md_path.stem, "GENERAL")
        )
        # Split on level-2 markdown headers `## `
        sections = re.split(r"(?m)^##\s+", raw)
        for idx, section_body in enumerate(sections[1:], start=1):
            lines = section_body.strip().splitlines()
            if not lines:
                continue
            section_title = lines[0].strip()
            body = "\n".join(lines[1:]).strip()
            if not body:
                continue
            jurisdiction = _infer_section_jurisdiction(
                md_path.name, section_title, default_jur
            )
            slug = re.sub(r"[^a-z0-9]+", "_", section_title.lower()).strip("_")[:36]
            chunk_id = f"{doc_type}__{idx}_{slug}"
            full_text = f"[{section_title} | {doc_type} | {jurisdiction}]\n{body}"
            chunks.append(
                PolicyChunk(
                    chunk_id=chunk_id,
                    point_id=point_id,
                    source_file=md_path.name,
                    doc_type=doc_type,
                    section_title=section_title,
                    jurisdiction=jurisdiction,
                    content=full_text,
                )
            )
            point_id += 1

    logger.info(
        "Stage 1 chunking complete: indexed %d policy sections across %s",
        len(chunks),
        directory,
    )
    return chunks


def _heuristic_sub_queries(question: str) -> list[str]:
    """Deterministic fallback query decomposition if all LLM providers fail."""
    cleaned = question.strip()
    parts = re.split(r"\s+(?:and|also|plus)\s+|,\s+(?=(?:can|what|how|does|do|is|are))", cleaned, flags=re.IGNORECASE)
    queries = [p.strip(" ?.,") for p in parts if len(p.strip(" ?.,")) >= 8]
    if not queries:
        return [cleaned]
    return queries[:3]


class HybridRagPipeline:
    """4-stage local hybrid RAG pipeline (Qdrant in-memory + BM25Okapi + FastEmbed)."""

    def __init__(
        self,
        policies_dir: Path | None = None,
        llm_factory: LLMFactory | None = None,
        embedding_model_name: str | None = None,
        qdrant_client: QdrantClient | None = None,
    ) -> None:
        settings = get_settings()
        self._llm = llm_factory or get_llm_factory()
        self._embedding_model_name = embedding_model_name or settings.embedding_model
        self._chunks: list[PolicyChunk] = load_and_chunk_policies(policies_dir)
        self._chunks_by_id: dict[str, PolicyChunk] = {
            c.chunk_id: c for c in self._chunks
        }
        self._chunks_by_point_id: dict[int, PolicyChunk] = {
            c.point_id: c for c in self._chunks
        }

        # Local embeddings via FastEmbed (no API key or Docker dependency)
        self._embedder = get_embedder(self._embedding_model_name)
        embeddings = embed_texts_cached(
            self._embedding_model_name, [c.content for c in self._chunks]
        )
        vector_dim = len(embeddings[0]) if embeddings else 384

        # Qdrant vector store: in-process by default, remote service behind VECTOR_STORE=qdrant
        self._qdrant = qdrant_client or make_qdrant_client(settings)
        self._collection = collection_name(settings, "policies")
        ensure_collection(self._qdrant, self._collection, vector_dim, Distance.COSINE)
        points = [
            PointStruct(
                id=chunk.point_id,
                vector=vec,
                payload={
                    "chunk_id": chunk.chunk_id,
                    "doc_type": chunk.doc_type,
                    "section_title": chunk.section_title,
                    "jurisdiction": chunk.jurisdiction,
                    "source_file": chunk.source_file,
                },
            )
            for chunk, vec in zip(self._chunks, embeddings, strict=True)
        ]
        self._qdrant.upsert(collection_name=self._collection, points=points)

        # Sparse BM25Okapi index
        self._bm25_corpus = [_tokenize_bm25(c.content) for c in self._chunks]
        self._bm25 = BM25Okapi(self._bm25_corpus)

        logger.info(
            "HybridRagPipeline ready | chunks=%d | embedding=%s (dim=%d)",
            len(self._chunks),
            self._embedding_model_name,
            vector_dim,
        )

    @property
    def chunks(self) -> list[PolicyChunk]:
        return list(self._chunks)

    @traceable(run_type="chain", name="rag.decompose_query", process_inputs=_drop_self)
    def decompose_query(
        self, question: str
    ) -> tuple[list[str], list[FallbackAttempt]]:
        """Stage 2: Split compound questions into 2-3 targeted sub-queries (fast LLM chain)."""
        messages = [
            SystemMessage(
                content=(
                    "You decompose fantasy cricket policy and compliance questions into "
                    "2 to 3 crisp, self-contained search sub-queries for hybrid retrieval. "
                    "If the question is already single-topic, return 1 or 2 focused sub-queries. "
                    "Preserve exact US state names, Canadian provinces, contest formats, and scoring terms."
                )
            ),
            HumanMessage(content=f"User question: {question}"),
        ]
        try:
            res = self._llm.invoke_structured(messages, SubQueries, tier="fast")
            cleaned = [q.strip() for q in res.output.queries if q.strip()]
            if cleaned:
                return cleaned[:3], res.fallbacks_tried
            return _heuristic_sub_queries(question), res.fallbacks_tried
        except AllProvidersFailedError as exc:
            logger.warning("Stage 2 query decomposition fell back to heuristic: %s", exc)
            return _heuristic_sub_queries(question), exc.fallbacks_tried

    @traceable(run_type="retriever", name="rag.hybrid_search_rrf", process_inputs=_drop_self)
    def hybrid_search_rrf(
        self,
        sub_queries: list[str],
        top_k: int = TOP_K_AFTER_RRF,
    ) -> list[RetrievedChunk]:
        """Stage 3: Dense Qdrant + Sparse BM25Okapi fused with RRF `1 / (60 + rank)`."""
        rrf_scores: dict[str, float] = {}

        for sq in sub_queries:
            # 1. Dense search via Qdrant
            query_vec = embed_query(self._embedding_model_name, sq)
            dense_hits = self._qdrant.query_points(
                collection_name=self._collection,
                query=query_vec,
                limit=min(TOP_K_PER_RETRIEVER, len(self._chunks)),
            ).points

            for rank, hit in enumerate(dense_hits, start=1):
                chunk = self._chunks_by_point_id.get(int(hit.id))
                if chunk is None:
                    continue
                rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + (
                    1.0 / (RRF_K + rank)
                )

            # 2. Sparse search via BM25Okapi
            tokens = _tokenize_bm25(sq)
            if tokens:
                bm25_scores = self._bm25.get_scores(tokens)
                ranked_indices = sorted(
                    range(len(self._chunks)),
                    key=lambda idx: (-float(bm25_scores[idx]), idx),
                )[:TOP_K_PER_RETRIEVER]
                for rank, idx in enumerate(ranked_indices, start=1):
                    if float(bm25_scores[idx]) <= 0.0:
                        continue
                    chunk = self._chunks[idx]
                    rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + (
                        1.0 / (RRF_K + rank)
                    )

        sorted_ids = sorted(
            rrf_scores.keys(),
            key=lambda cid: (-rrf_scores[cid], cid),
        )[:top_k]

        return [
            RetrievedChunk(
                chunk=self._chunks_by_id[cid],
                rrf_score=round(rrf_scores[cid], 5),
            )
            for cid in sorted_ids
        ]

    @traceable(run_type="chain", name="rag.rerank_chunks", process_inputs=_drop_self)
    def rerank_chunks(
        self,
        question: str,
        candidates: list[RetrievedChunk],
        top_k: int = TOP_K_AFTER_RERANK,
    ) -> tuple[list[RetrievedChunk], list[FallbackAttempt]]:
        """Stage 4a: Reduce top-8 RRF chunks to top-3 by LLM relevance scoring.

        Gracefully keeps RRF order if LLM reranking fails.
        """
        if len(candidates) <= top_k:
            return candidates, []

        candidate_block = "\n\n".join(
            f"CHUNK_ID: {item.chunk.chunk_id}\n"
            f"SECTION: {item.chunk.section_title} ({item.chunk.doc_type} | {item.chunk.jurisdiction})\n"
            f"CONTENT:\n{item.chunk.content}"
            for item in candidates
        )
        messages = [
            SystemMessage(
                content=(
                    "You are a strict relevance reranker for fantasy cricket compliance and rules QA. "
                    "Score EACH candidate chunk from 0.0 to 10.0 for answering ALL parts of the user's question. "
                    "When a question has multiple parts (e.g. contest swaps AND Texas withdrawals), assign high "
                    "scores to chunks covering EACH distinct part so none are dropped."
                )
            ),
            HumanMessage(
                content=(
                    f"User Question: {question}\n\n"
                    f"Candidate Chunks:\n{candidate_block}\n\n"
                    "Return relevance scores for the candidate chunk_ids."
                )
            ),
        ]

        try:
            res = self._llm.invoke_structured(messages, RerankResult, tier="fast")
            score_map = {
                item.chunk_id: float(item.relevance_score)
                for item in res.output.ranked_chunks
            }
            if not any(c.chunk.chunk_id in score_map for c in candidates):
                return candidates[:top_k], res.fallbacks_tried

            scored: list[RetrievedChunk] = []
            for item in candidates:
                rr_score = score_map.get(item.chunk.chunk_id, 0.0)
                scored.append(
                    RetrievedChunk(
                        chunk=item.chunk,
                        rrf_score=item.rrf_score,
                        rerank_score=round(rr_score, 2),
                    )
                )
            scored.sort(
                key=lambda item: (
                    -(item.rerank_score if item.rerank_score is not None else -1.0),
                    -item.rrf_score,
                )
            )
            return scored[:top_k], res.fallbacks_tried
        except AllProvidersFailedError as exc:
            logger.warning("Stage 4 rerank failed; preserving RRF order: %s", exc)
            return candidates[:top_k], exc.fallbacks_tried

    def answer_question(
        self,
        question: str,
        user_context: str = "",
        tier: Literal["primary", "fast"] = "primary",
    ) -> RagAnswerBundle:
        """Execute full 4-stage RAG pipeline with Chain-of-Verification grounding."""
        all_fallbacks: list[FallbackAttempt] = []

        # Stage 2: Query Transformation
        sub_queries, fbs_q = self.decompose_query(question)
        all_fallbacks.extend(fbs_q)

        # Stage 3: Hybrid Search (Qdrant + BM25) + RRF -> top-8
        rrf_top8 = self.hybrid_search_rrf(sub_queries, top_k=TOP_K_AFTER_RRF)

        # Stage 4a: Rerank top-8 -> top-3
        top3, fbs_r = self.rerank_chunks(question, rrf_top8, top_k=TOP_K_AFTER_RERANK)
        all_fallbacks.extend(fbs_r)

        citations = [
            CitationItem(
                chunk_id=item.chunk.chunk_id,
                section_title=item.chunk.section_title,
                doc_type=item.chunk.doc_type,
                jurisdiction=item.chunk.jurisdiction,
                source_file=item.chunk.source_file,
                rrf_score=item.rrf_score,
                rerank_score=item.rerank_score,
                excerpt=item.chunk.content[:240].strip(),
            )
            for item in top3
        ]

        context_str = "\n\n---\n\n".join(
            f"[Section: {item.chunk.section_title} | File: {item.chunk.source_file} | Jurisdiction: {item.chunk.jurisdiction}]\n"  # noqa: E501
            f"{item.chunk.content}"
            for item in top3
        )

        # Stage 4b: Chain-of-Verification Grounded Generation (primary chain)
        system_prompt = (
            "You are TWELFTHMAN, a read-only fantasy cricket compliance & rules co-pilot (demo only, not legal advice).\n"  # noqa: E501
            "STRICT CHAIN-OF-VERIFICATION PROTOCOL:\n"
            "1. Answer ONLY using facts explicitly stated in the Retrieved Policy Context below.\n"
            "2. Before writing any number, dollar amount, state/province name, point value, or deadline, "
            "silently verify it character-for-character against the retrieved chunks.\n"
            "3. Cite every factual claim inline using exact format `[Source: section_title]`.\n"
            "4. If any part of the user's question is NOT covered in the retrieved chunks, explicitly say "
            "that the policy does not specify it — NEVER guess or invent numbers or state rules.\n"
            "5. Keep the response concise, crisp, well-structured, and ready for match-day reading."
        )
        user_block = (
            f"User Context: {user_context}\n\n" if user_context else ""
        ) + (
            f"Question: {question}\n\n"
            f"Retrieved Policy Context (Top-{len(top3)}):\n{context_str}"
        )

        try:
            gen = self._llm.invoke_text(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_block)],
                tier=tier,
            )
            all_fallbacks.extend(gen.fallbacks_tried)
            return RagAnswerBundle(
                answer=gen.output,
                sub_queries=sub_queries,
                citations=citations,
                provider_used=gen.provider_used,
                model_used=gen.model_used,
                fallbacks_tried=all_fallbacks,
            )
        except AllProvidersFailedError as exc:
            all_fallbacks.extend(exc.fallbacks_tried)
            cited_titles = ", ".join(c.section_title for c in citations) or "none"
            return RagAnswerBundle(
                answer=(
                    "AI temporarily unavailable — all configured LLM providers failed to respond. "
                    f"No unverified answer was generated. Relevant policy sections retrieved locally: {cited_titles}."
                ),
                sub_queries=sub_queries,
                citations=citations,
                provider_used="unavailable",
                model_used="none",
                fallbacks_tried=all_fallbacks,
            )


_rag_singleton: HybridRagPipeline | None = None


def get_rag_pipeline() -> HybridRagPipeline:
    global _rag_singleton
    if _rag_singleton is None:
        _rag_singleton = HybridRagPipeline()
    return _rag_singleton


def reset_rag_pipeline() -> None:
    global _rag_singleton
    _rag_singleton = None
