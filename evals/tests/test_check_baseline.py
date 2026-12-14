import json
from pathlib import Path

import pytest

from evals.check_baseline import compare, main


def _res(**over):
    s = {
        "n_cases": 55,
        "hitl_rate": 1.0,
        "routing_accuracy": 0.87,
        "recall_at_3": 0.93,
        "precision_at_3": 0.37,
        "tool_call_correctness": 0.93,
    }
    s.update(over)
    return {"summary": s}


def test_pass_and_improvement():
    assert compare(_res(), _res()) == []
    assert compare(_res(), _res(routing_accuracy=0.95)) == []


def test_hitl_drop():
    out = compare(_res(), _res(hitl_rate=0.98))
    assert any("HITL" in m for m in out)


def test_routing_drop():
    out = compare(_res(), _res(routing_accuracy=0.80))
    assert any("routing" in m for m in out)


def test_retrieval_drop():
    assert any("recall" in m for m in compare(_res(), _res(recall_at_3=0.5)))
    assert any("precision" in m for m in compare(_res(), _res(precision_at_3=0.1)))


def test_tool_call_drop():
    assert any("tool-call" in m for m in compare(_res(), _res(tool_call_correctness=0.5)))


def test_epsilon_tolerated():
    assert compare(_res(), _res(routing_accuracy=0.87 - 1e-12)) == []


def test_case_count_mismatch():
    out = compare(_res(), _res(n_cases=60))
    assert any("fresh offline baseline" in m for m in out)


def test_cli_missing_baseline(tmp_path: Path):
    cur = tmp_path / "cur.json"
    cur.write_text(json.dumps(_res()))
    assert main(["--baseline", str(tmp_path / "nope.json"), "--current", str(cur)]) == 2


def test_cli_no_default_baseline(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("evals.check_baseline.RESULTS_DIR", tmp_path)
    cur = tmp_path / "cur.json"
    cur.write_text(json.dumps(_res()))
    assert main(["--current", str(cur)]) == 2


def test_cli_default_picks_newest(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("evals.check_baseline.RESULTS_DIR", tmp_path)
    (tmp_path / "2026-offline.json").write_text(json.dumps(_res(routing_accuracy=0.1)))
    (tmp_path / "2027-offline.json").write_text(json.dumps(_res()))
    (tmp_path / "2028-live.json").write_text("{}")
    cur = tmp_path / "cur.json"
    cur.write_text(json.dumps(_res(routing_accuracy=0.5)))
    assert main(["--current", str(cur)]) == 1


@pytest.mark.parametrize("ok", [True, False])
def test_cli_exit_codes(tmp_path: Path, ok: bool):
    b, c = tmp_path / "b.json", tmp_path / "c.json"
    b.write_text(json.dumps(_res()))
    c.write_text(json.dumps(_res() if ok else _res(hitl_rate=0.5)))
    assert main(["--baseline", str(b), "--current", str(c)]) == (0 if ok else 1)
