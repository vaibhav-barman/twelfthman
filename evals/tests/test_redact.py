"""Result files are committed to a public repo: no account ids or keys in them."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import evals.run as run_mod
from evals.redact import redact
from evals.run import run_eval
from evals.schema import EvalResult
from evals.tests.test_run import QA

ORG = "org_" + "01abcdefghjkmnpqrstvwxyz99"
RESULTS = Path(run_mod.__file__).parent / "results"


@pytest.mark.parametrize(
    ("secret", "expected"),
    [
        (ORG, "org_REDACTED"),
        ("AIza" + "Sy0-_x" * 6, "AIza_REDACTED"),
        ("gsk_" + "Ab3" * 12, "gsk_REDACTED"),
        ("nvapi-" + "Ab3-_" * 8, "nvapi-REDACTED"),
    ],
)
def test_redacts_account_ids_and_keys(secret: str, expected: str) -> None:
    assert redact(f"in `{secret}` service") == f"in `{expected}` service"
    # JSON text: an escaped newline puts a letter right before the id.
    assert redact(f"\\n{secret} x") == f"\\n{expected} x"


def test_leaves_normal_text_alone() -> None:
    text = "org_REDACTED contest_rules__1_lineup_lock ind_bat_1 org_chart_review"
    assert redact(text) == text


def test_run_writes_redacted_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(*_a: object, **_k: object) -> None:
        raise RuntimeError(f"429 in organization `{ORG}`")

    monkeypatch.setattr("backend.agent_graph.TwelfthmanAgentGraph.run_chat", _fail)
    run_eval("offline", "all", None, tmp_path, cases_override=([QA], []))
    text = next(tmp_path.glob("*-offline.json")).read_text()
    assert ORG not in text
    assert "org_REDACTED" in text
    EvalResult.model_validate_json(text)


def test_committed_results_are_clean() -> None:
    dirty = [p.name for p in RESULTS.glob("*.json") if redact(p.read_text()) != p.read_text()]
    assert dirty == []
    assert not any(re.search(r"org_\d", p.read_text()) for p in RESULTS.glob("*.json"))
