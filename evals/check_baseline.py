"""Offline eval regression gate for CI.

    python -m evals.check_baseline [--baseline PATH] --current PATH

Exit codes: 0 pass, 1 regression, 2 missing or unreadable baseline/current file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EPSILON = 1e-9
RESULTS_DIR = Path(__file__).parent / "results"
# Higher is better; a drop below baseline - EPSILON fails.
GUARDED = (
    ("routing_accuracy", "routing accuracy"),
    ("recall_at_3", "retrieval recall@3"),
    ("precision_at_3", "retrieval precision@3"),
    ("tool_call_correctness", "tool-call correctness"),
)


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """Return failure messages; an empty list means the run passes."""
    base, cur = baseline["summary"], current["summary"]
    failures: list[str] = []
    hitl = cur.get("hitl_rate")
    if hitl is None or hitl < 1.0:
        failures.append(f"HITL pass rate is {hitl}, must be 100%")
    if base.get("n_cases") != cur.get("n_cases"):
        failures.append(
            f"case count changed (baseline {base.get('n_cases')}, current "
            f"{cur.get('n_cases')}): datasets changed, commit a fresh offline baseline "
            "(make eval-offline) to evals/results/"
        )
        return failures
    for key, label in GUARDED:
        b, c = base.get(key), cur.get(key)
        if b is None:
            continue
        if c is None:
            failures.append(f"{label} missing from current run (baseline {b:.4f})")
        elif c < b - EPSILON:
            failures.append(f"{label} regressed: {c:.4f} < baseline {b:.4f}")
    return failures


def latest_baseline(results_dir: Path | None = None) -> Path | None:
    results_dir = results_dir or RESULTS_DIR
    files = sorted(results_dir.glob("*-offline.json"))
    return files[-1] if files else None


def _load(path: Path, what: str) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        print(f"error: cannot read {what} {path}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals.check_baseline")
    ap.add_argument("--baseline", default=None)
    ap.add_argument("--current", required=True)
    args = ap.parse_args(argv)

    base_path = Path(args.baseline) if args.baseline else latest_baseline()
    if base_path is None:
        print("error: no committed offline baseline in evals/results/", file=sys.stderr)
        return 2
    try:
        baseline = _load(base_path, "baseline")
        current = _load(Path(args.current), "current result")
    except SystemExit as exc:
        return int(exc.code or 2)
    failures = compare(baseline, current)
    print(f"baseline: {base_path}\ncurrent:  {args.current}")
    if failures:
        for msg in failures:
            print(f"FAIL: {msg}")
        return 1
    print("OK: no regression against baseline")
    return 0


if __name__ == "__main__":
    sys.exit(main())
