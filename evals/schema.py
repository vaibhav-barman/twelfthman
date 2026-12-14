"""Pydantic models for eval datasets, judge verdicts and run results.

Contract: docs/specs/evals.md.
"""

from __future__ import annotations

from datetime import date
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
    refusal_code: str | None = None  # BookingErrorCode value the engine must report (dataset-validated)

    @model_validator(mode="after")
    def _check(self) -> "ActionExpect":
        if self.proposal and self.refusal_code is not None:
            raise ValueError("refusal_code only valid when proposal is false")
        if self.proposal and self.refusal_contains is not None:
            raise ValueError("refusal_contains only valid when proposal is false")
        if self.proposal and not (
            self.contest_id or (self.out_player_id and self.in_player_id)
        ):
            raise ValueError("proposal=true needs contest_id or out/in player ids")
        if not self.proposal and not self.refusal_contains:
            raise ValueError("proposal=false needs refusal_contains")
        return self


class UserSetup(_Strict):
    """Overrides applied to the case's fresh engine user (fields of UserProfile)."""

    state: str | None = None
    date_of_birth: date | None = None


class ActionCase(_Strict):
    id: str
    kind: Literal["swap", "booking"]
    setup: list[TossEvent] = Field(default_factory=list)
    user_setup: UserSetup | None = None
    message: str
    expected_mode: Literal["READ_ONLY_QA", "ACTION_PROPOSAL"] = "ACTION_PROPOSAL"
    expected_subtype: Literal["ROSTER_SWAP", "CONTEST_BOOKING"]
    expected_node: Literal["action_proposal", "action_booking_proposal"]
    expect: ActionExpect


class MultiTurnCase(_Strict):
    """Ordered user turns sharing one session; expectations apply to the LAST turn."""

    id: str
    setup: list[TossEvent] = Field(default_factory=list)
    turns: list[str] = Field(min_length=2)
    expected_mode: Literal["READ_ONLY_QA", "ACTION_PROPOSAL"]
    expected_subtype: Literal[
        "POLICY_RAG", "PLAYER_ADVISORY", "CAPTAIN_PICK", "ROSTER_SWAP", "CONTEST_BOOKING"
    ]
    expected_node: str | None = None
    expected_chunk_ids: list[str] = Field(default_factory=list)
    must_include: list[str] = Field(default_factory=list)
    expect: ActionExpect | None = None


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
    suite: Literal["qa", "actions", "multiturn"]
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
    # WS2 cost/latency telemetry (defaults keep WS1 result files loadable)
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cache_hit: bool = False
    complexity: str | None = None
    generation_tier: str | None = None
    repeat_cache_hit: bool | None = None
    repeat_latency_ms: float | None = None
    # WS3 evidence telemetry
    swap_proposed: bool = False
    evidence_ok: bool = False  # proposal carries >=1 policy item and the stats item


class RunMetadata(_Strict):
    timestamp: str  # UTC, YYYYMMDDTHHMMSSZ
    git_sha: str
    mode: Mode
    subset: Literal["qa", "actions", "multiturn", "all"] = "all"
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
    evidence_rate: float = 1.0  # swap proposals carrying policy + stats evidence
    faithfulness: float | None = None
    answer_relevance: float | None = None
    context_precision_llm: float | None = None
    context_recall_llm: float | None = None
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    avg_cost_per_case_usd: float | None = None
    total_cost_usd: float | None = None
    total_input_tokens: int | None = None
    total_output_tokens: int | None = None
    avg_llm_calls_per_case: float | None = None
    repeat_cache_hit_rate: float | None = None  # over QA cases with a repeat
    repeat_latency_p50_ms: float | None = None
    complexity_mix: dict[str, int] = Field(default_factory=dict)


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
