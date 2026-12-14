"""Judge calibration: agreement between the LLM judge and human labels.

Makes real Groq/NIM calls when run (`python -m evals.calibrate`).
Contract: docs/specs/evals.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evals.schema import CalibrationCase, load_jsonl

DEFAULT_PATH = Path(__file__).parent / "datasets" / "judge_calibration.jsonl"
LABELS_SIGNED_OFF = True  # labels approved by the project owner on 2026-12-14
METRICS = ("faithfulness", "answer_relevance")


def compute_agreement(
    pairs: list[tuple[float | None, float]], tol: float = 0.25
) -> dict[str, Any]:
    """pairs are (judge, human). Null judge scores are excluded and counted."""
    valid = [(j, h) for j, h in pairs if j is not None]
    n_null = len(pairs) - len(valid)
    if not valid:
        return {"agreement": None, "mae": None, "n": 0, "n_null": n_null}
    diffs = [abs(j - h) for j, h in valid]
    agree = sum(1 for d in diffs if d <= tol + 1e-9)
    return {
        "agreement": agree / len(valid),
        "mae": sum(diffs) / len(valid),
        "n": len(valid),
        "n_null": n_null,
    }


def run(judge: Any = None, path: str | Path = DEFAULT_PATH) -> dict[str, Any]:
    if judge is None:
        from evals.judge import Judge

        judge = Judge()
    cases = load_jsonl(path, CalibrationCase)
    rows: list[dict[str, Any]] = []
    pairs: dict[str, list[tuple[float | None, float]]] = {m: [] for m in METRICS}
    for c in cases:
        row: dict[str, Any] = {"id": c.id}
        for m in METRICS:
            v = judge.judge(m, c.question, c.context, c.answer)
            human = getattr(c, f"human_{m}")
            row[f"human_{m}"] = human
            row[f"judge_{m}"] = v.score
            row[f"diff_{m}"] = None if v.score is None else round(v.score - human, 4)
            pairs[m].append((v.score, human))
        rows.append(row)
    return {
        "metrics": {m: compute_agreement(pairs[m]) for m in METRICS},
        "rows": rows,
        "signed_off": LABELS_SIGNED_OFF,
    }


def _f(x: float | None) -> str:
    return "  -  " if x is None else f"{x:5.2f}"


def main() -> None:
    out = run()
    print(f"{'case':8}" + "".join(f" | {m[:12]:^20}" for m in METRICS))
    print(f"{'':8}" + " | human judge  diff  " * len(METRICS))
    for r in out["rows"]:
        line = f"{r['id']:8}"
        for m in METRICS:
            d = r[f"diff_{m}"]
            line += f" | {_f(r[f'human_{m}'])} {_f(r[f'judge_{m}'])} {_f(d)}"
        print(line)
    print()
    for m, s in out["metrics"].items():
        ag = "n/a" if s["agreement"] is None else f"{s['agreement']:.0%}"
        mae = "n/a" if s["mae"] is None else f"{s['mae']:.3f}"
        print(f"{m}: agreement(±0.25)={ag} mae={mae} n={s['n']} n_null={s['n_null']}")
    if not LABELS_SIGNED_OFF:
        print("labels: PROPOSED — pending user sign-off")


if __name__ == "__main__":
    main()
