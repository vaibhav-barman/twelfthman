"""Versioned LLM judge (Groq/NIM only, never Gemini). Contract: docs/specs/evals.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from backend.config import Settings, get_settings
from backend.llm_factory import AllProvidersFailedError, LLMFactory
from evals.schema import JudgeMetric, JudgeVerdict

DEFAULT_PROMPT_PATH = Path(__file__).parent / "prompts" / "judge_v1.md"
METRICS: list[JudgeMetric] = [
    "faithfulness",
    "answer_relevance",
    "context_precision_llm",
    "context_recall_llm",
]

_SYSTEM = (
    "You are an impartial evaluation judge. Respond with brief reasoning and a "
    "numeric score between 0 and 1."
)


class _JudgeOutput(BaseModel):
    reasoning: str
    score: float = Field(ge=0, le=1)


def load_prompt(path: str | Path = DEFAULT_PROMPT_PATH) -> tuple[str, dict[str, str]]:
    """Return (version, {metric: template}) parsed from the prompt file."""
    text = Path(path).read_text()
    m = re.search(r"^prompt_version:\s*(\S+)\s*$", text, re.MULTILINE)
    if not m:
        raise ValueError(f"{path}: missing 'prompt_version:' header")
    templates: dict[str, str] = {}
    parts = re.split(r"^## (\w+)\s*$", text, flags=re.MULTILINE)
    for name, body in zip(parts[1::2], parts[2::2], strict=False):
        templates[name] = body.strip()
    return m.group(1), templates


def _fmt_context(context: list[str] | str) -> str:
    if isinstance(context, str):
        return context
    return "\n\n".join(f"[Chunk {i}] {c}" for i, c in enumerate(context, start=1))


class Judge:
    def __init__(
        self,
        factory: LLMFactory | None = None,
        settings: Settings | None = None,
        prompt_path: str | Path = DEFAULT_PROMPT_PATH,
    ) -> None:
        settings = settings or get_settings()
        if factory is None:
            factory = LLMFactory(
                settings=settings,
                provider_names=settings.eval_judge_provider_list,
                model_override=settings.eval_judge_model,
            )
        health = factory.get_health()
        names = [p.provider for p in health.providers]
        names += [o.split(" ")[0] for o in health.primary_order + health.fast_order]
        if any(n.startswith("gemini") for n in names):
            raise ValueError("Judge must not use Gemini providers")
        self.factory = factory
        self.prompt_version, self.templates = load_prompt(prompt_path)

    def judge(
        self,
        metric: JudgeMetric,
        question: str,
        context: list[str] | str,
        answer: str,
        reference: str = "",
    ) -> JudgeVerdict:
        base: dict[str, Any] = {"metric": metric, "prompt_version": self.prompt_version}
        try:
            prompt = self.templates[metric].format(
                question=question,
                context=_fmt_context(context),
                answer=answer,
                reference=reference,
            )
            res = self.factory.invoke_structured(
                [SystemMessage(content=_SYSTEM), HumanMessage(content=prompt)],
                _JudgeOutput,
                tier="primary",
            )
            out = res.output
            return JudgeVerdict(
                score=out.score,
                reasoning=out.reasoning,
                judge_provider=res.provider_used,
                judge_model=res.model_used,
                **base,
            )
        except AllProvidersFailedError as exc:
            return JudgeVerdict(
                score=None, reasoning=f"judge failed: all providers failed ({exc})", **base
            )
        except Exception as exc:  # validation or unexpected output
            return JudgeVerdict(
                score=None, reasoning=f"judge failed: {type(exc).__name__}: {exc}"[:500], **base
            )

    def judge_all(
        self,
        question: str,
        contexts: list[str] | str,
        answer: str,
        reference: str = "",
    ) -> list[JudgeVerdict]:
        return [
            self.judge(m, question, contexts, answer, reference) for m in METRICS
        ]
