"""Calibration tests; stub judge only, no network."""

from __future__ import annotations

from evals.calibrate import DEFAULT_PATH, compute_agreement, run
from evals.schema import CalibrationCase, JudgeVerdict, load_jsonl


def test_agreement_all_agree() -> None:
    r = compute_agreement([(1.0, 1.0), (0.75, 0.5), (0.0, 0.0)])
    assert r["agreement"] == 1.0 and r["n"] == 3 and r["n_null"] == 0
    assert abs(r["mae"] - 0.25 / 3) < 1e-9


def test_agreement_all_off() -> None:
    r = compute_agreement([(0.0, 1.0), (0.25, 1.0)])
    assert r["agreement"] == 0.0
    assert abs(r["mae"] - 0.875) < 1e-9
    assert r["n"] == 2


def test_agreement_tolerance_boundary_inclusive() -> None:
    assert compute_agreement([(0.75, 1.0)])["agreement"] == 1.0
    assert compute_agreement([(0.5, 1.0)], tol=0.25)["agreement"] == 0.0


def test_nulls_excluded_and_counted() -> None:
    r = compute_agreement([(None, 1.0), (1.0, 1.0), (None, 0.5)])
    assert r == {"agreement": 1.0, "mae": 0.0, "n": 1, "n_null": 2}


def test_empty_and_all_null() -> None:
    assert compute_agreement([]) == {"agreement": None, "mae": None, "n": 0, "n_null": 0}
    r = compute_agreement([(None, 1.0)])
    assert r["agreement"] is None and r["n"] == 0 and r["n_null"] == 1


def test_dataset_shape() -> None:
    cases = load_jsonl(DEFAULT_PATH, CalibrationCase)
    assert len(cases) == 10
    assert len({c.id for c in cases}) == 10
    for attr in ("human_faithfulness", "human_answer_relevance"):
        vals = [getattr(c, attr) for c in cases]
        assert all((v * 4) == int(v * 4) for v in vals), attr
        assert min(vals) <= 0.25 and max(vals) == 1.0, attr
    assert all(c.note and c.answer and c.context for c in cases)


class _StubJudge:
    def __init__(self, score: float | None) -> None:
        self.score = score
        self.calls: list[str] = []

    def judge(self, metric, question, context, answer, reference=""):
        self.calls.append(metric)
        return JudgeVerdict(metric=metric, score=self.score, prompt_version="v1")


def test_run_with_stub_judge() -> None:
    stub = _StubJudge(1.0)
    out = run(stub)
    assert len(out["rows"]) == 10
    assert set(out["metrics"]) == {"faithfulness", "answer_relevance"}
    assert stub.calls.count("faithfulness") == 10
    assert stub.calls.count("answer_relevance") == 10
    for m in out["metrics"].values():
        assert m["n"] == 10 and m["n_null"] == 0
        assert 0.0 <= m["agreement"] <= 1.0
    row = out["rows"][0]
    assert row["judge_faithfulness"] == 1.0 and "human_faithfulness" in row


def test_run_with_failing_judge_counts_nulls() -> None:
    out = run(_StubJudge(None))
    for m in out["metrics"].values():
        assert m["n"] == 0 and m["n_null"] == 10 and m["agreement"] is None
