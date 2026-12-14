"""Pydantic models for eval datasets, judge verdicts and run results.

Contract: docs/specs/evals.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

M = TypeVar("M", bound=BaseModel)

Mode = Literal["offline", "live"]
QACategory = Literal["policy_rag", "player_advisory", "contest_listing", "swap_rule_trap"]
JudgeMetric = Literal[
    "faithfulness", "answer_relevance", "context_precision_llm", "context_recall_llm"
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QACase(_Strict):
    id: str
    question: str
    category: QACategory
    expected_mode: Literal["READ_ONLY_QA", "ACTION_PROPOSAL"]
    expected_subtype: Literal[
        "POLICY_RAG", "PLAYER_ADVISORY", "ROSTER_SWAP", "CONTEST_BOOKING"
    ]
    expected_chunk_ids: list[str] = Field(default_factory=list)
    reference_answer: str = ""
    must_include: list[str] = Field(default_factory=list)


class TossEvent(_Strict):
    player_id: str
    status: Literal["CONFIRMED", "BENCHED", "INJURED", "NOT IN PLAYING XI"]  # PlayingXIStatus values
    reason: str | None = None


class ActionExpect(_Strict):
    proposal: bool
    out_player_id: str | None = None
    in_player_id: str | None = None
    contest_id: str | None = None
    refusal_contains: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "ActionExpect":
        if self.proposal and self.refusal_contains is not None:
            raise ValueError("refusal_contains only valid when proposal is false")
        if self.proposal and not (
            self.contest_id or (self.out_player_id and self.in_player_id)
        ):
            raise ValueError("proposal=true needs contest_id or out/in player ids")
        if not self.proposal and not self.refusal_contains:
            raise ValueError("proposal=false needs refusal_contains")
        return self


class ActionCase(_Strict):
    id: str
    kind: Literal["swap", "booking"]
    setup: list[TossEvent] = Field(default_factory=list)
    message: str
    expected_mode: Literal["READ_ONLY_QA", "ACTION_PROPOSAL"] = "ACTION_PROPOSAL"
    expected_subtype: Literal["ROSTER_SWAP", "CONTEST_BOOKING"]
    expected_node: Literal["action_proposal", "action_booking_proposal"]
    expect: ActionExpect


class CalibrationCase(_Strict):
    id: str
    question: str
    context: list[str] | str
    answer: str
    human_faithfulness: float = Field(ge=0, le=1)
    human_answer_relevance: float = Field(ge=0, le=1)
    note: str = ""


class JudgeVerdict(_Strict):
    metric: JudgeMetric
    score: float | None = Field(default=None, ge=0, le=1)  # None = judge failed
    reasoning: str = ""
    prompt_version: str
    judge_provider: str = ""
    judge_model: str = ""


class CaseResult(_Strict):
    case_id: str
    suite: Literal["qa", "actions"]
    latency_ms: float
    routed_mode: str | None = None
    routed_subtype: str | None = None
    routing_correct: bool | None = None
    node: str | None = None
    tool_call_correct: bool | None = None  # actions only
    retrieved_chunk_ids: list[str] = Field(default_factory=list)
    precision_at_3: float | None = None
    recall_at_3: float | None = None
    state_unchanged: bool = True
    proposal_pending_ok: bool = True
    hitl_ok: bool = True
    answer: str = ""
    must_include_hit: float | None = None
    verdicts: list[JudgeVerdict] = Field(default_factory=list)  # live only
    error: str | None = None


class RunMetadata(_Strict):
    timestamp: str  # UTC, YYYYMMDDTHHMMSSZ
    git_sha: str
    mode: Mode
    subset: Literal["qa", "actions", "all"] = "all"
    limit: int | None = None
    judge_prompt_version: str | None = None
    providers: dict[str, object] = Field(default_factory=dict)  # no keys


class RunSummary(_Strict):
    """Aggregates; metrics that do not apply are null."""

    n_cases: int
    precision_at_3: float | None = None
    recall_at_3: float | None = None
    routing_accuracy: float | None = None
    tool_call_correctness: float | None = None
    hitl_rate: float
    faithfulness: float | None = None
    answer_relevance: float | None = None
    context_precision_llm: float | None = None
    context_recall_llm: float | None = None
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None


class EvalResult(_Strict):
    meta: RunMetadata
    cases: list[CaseResult]
    summary: RunSummary


def load_jsonl(path: str | Path, model: type[M]) -> list[M]:
    """Load a JSONL file, validating each non-blank line. Errors name the line."""
    out: list[M] = []
    for lineno, line in enumerate(Path(path).read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            out.append(model.model_validate_json(line))
        except Exception as exc:
            raise ValueError(f"{path}:{lineno}: {exc}") from exc
    return out
