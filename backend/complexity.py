"""Query complexity router: picks the model tier for Path A generation.

A transparent heuristic scores the query. Clear cases skip the LLM; only UNSURE
queries pay for one fast-tier call. Any failure falls back to COMPLEX (quality first).
"""

from __future__ import annotations

import logging
import re

from langchain_core.messages import HumanMessage, SystemMessage

from backend.config import get_settings
from backend.llm_factory import LLMFactory, get_llm_factory
from backend.models import ComplexityDecision, QueryComplexity, QueryComplexityLevel

logger = logging.getLogger(__name__)

# --- Heuristic constants -------------------------------------------------------
SHORT_QUERY_MAX_WORDS = 10  # a SIMPLE query must be at most this long
LONG_QUERY_MIN_WORDS = 25  # one "strong" signal
VERY_LONG_QUERY_MIN_WORDS = 35  # long multi-part question: COMPLEX on its own
STRONG_SIGNALS_FOR_COMPLEX = 2

CLAUSE_CONNECTORS = (" and ", " or ", " but ", " then ", ";")
COMPARISON_PATTERN = re.compile(
    r"\b(compare|compared|versus|vs\.?|difference|better|which is)\b", re.IGNORECASE
)
REASONING_PATTERN = re.compile(r"\b(should i|why|explain|what if)\b", re.IGNORECASE)
NUMERIC_PATTERN = re.compile(
    r"\b(calculate|how much would|after fees|after the fee|net of fees)\b", re.IGNORECASE
)
ENTITY_NAMES = (
    "india", "australia", "england", "pakistan", "ontario", "quebec", "texas",
    "florida", "washington", "california", "new york", "nevada", "canada", "us",
    "usa", "mega gpp", "head to head", "head-to-head", "paypal",
)  # fmt: skip
ENTITY_PATTERN = re.compile(r"\b(" + "|".join(re.escape(e) for e in ENTITY_NAMES) + r")\b", re.I)
MIN_ENTITIES_FOR_SIGNAL = 2

_SYSTEM_PROMPT = (
    "Classify a fantasy-cricket question as SIMPLE or COMPLEX. SIMPLE: a single fact "
    "lookup answerable from one rule. COMPLEX: needs comparison, multi-step reasoning, "
    "calculation or combining several rules. Give a one-line rationale."
)


def complexity_signals(query: str) -> dict[str, int | bool]:
    """Return the named signals behind the heuristic (useful for tests and debugging)."""
    text = f" {query.lower().strip()} "
    words = len(query.split())
    clauses = sum(text.count(c) for c in CLAUSE_CONNECTORS) + max(query.count("?") - 1, 0)
    entities = {m.group(1).lower() for m in ENTITY_PATTERN.finditer(query)}
    return {
        "words": words,
        "long": words >= LONG_QUERY_MIN_WORDS,
        "multi_clause": clauses >= 1,
        "comparison": bool(COMPARISON_PATTERN.search(query)),
        "reasoning": bool(REASONING_PATTERN.search(query)),
        "multi_entity": len(entities) >= MIN_ENTITIES_FOR_SIGNAL,
        "numeric": bool(NUMERIC_PATTERN.search(query)),
    }


def heuristic_complexity(query: str) -> QueryComplexityLevel:
    signals = complexity_signals(query)
    words = int(signals["words"])
    strong = sum(
        bool(signals[k])
        for k in ("long", "multi_clause", "comparison", "reasoning", "multi_entity", "numeric")
    )
    if strong >= STRONG_SIGNALS_FOR_COMPLEX or words >= VERY_LONG_QUERY_MIN_WORDS:
        return QueryComplexityLevel.COMPLEX
    if strong == 0 and words <= SHORT_QUERY_MAX_WORDS:
        return QueryComplexityLevel.SIMPLE
    return QueryComplexityLevel.UNSURE


class ComplexityRouter:
    def __init__(self, llm_factory: LLMFactory | None = None, *, enabled: bool | None = None):
        self._llm_factory = llm_factory
        self._enabled = get_settings().complexity_router_enabled if enabled is None else enabled

    @property
    def llm_factory(self) -> LLMFactory:
        if self._llm_factory is None:
            self._llm_factory = get_llm_factory()
        return self._llm_factory

    def classify(self, query: str) -> ComplexityDecision:
        if not self._enabled:
            return _decision(QueryComplexityLevel.COMPLEX, "disabled", "router disabled")
        level = heuristic_complexity(query)
        if level is not QueryComplexityLevel.UNSURE:
            return _decision(level, "heuristic", "heuristic score")
        try:
            result = self.llm_factory.invoke_structured(
                [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=query)],
                QueryComplexity,
                tier="fast",
            )
            out = result.output
            return _decision(QueryComplexityLevel(out.level), "llm", out.rationale)
        except Exception as exc:  # quality first: any failure means the primary tier
            logger.warning("complexity router fallback: %s", exc)
            return _decision(QueryComplexityLevel.COMPLEX, "fallback", f"fallback: {exc}")


def _decision(level: QueryComplexityLevel, source: str, rationale: str) -> ComplexityDecision:
    tier = "fast" if level is QueryComplexityLevel.SIMPLE else "primary"
    return ComplexityDecision(level=level, tier=tier, source=source, rationale=rationale)  # type: ignore[arg-type]
