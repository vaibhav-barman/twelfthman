"""Validates the multi-turn golden dataset."""

import json
from pathlib import Path

from backend.rag_pipeline import load_and_chunk_policies
from evals.schema import MultiTurnCase, load_jsonl

ROOT = Path(__file__).resolve().parents[2]
CASES = load_jsonl(ROOT / "evals/datasets/multiturn.jsonl", MultiTurnCase)
MOCK = json.loads((ROOT / "backend/mock_data.json").read_text())
PLAYER_IDS = {p["id"] for p in MOCK["players"]}


def test_count_and_unique_ids():
    assert len(CASES) == 5
    assert len({c.id for c in CASES}) == 5
    assert all(len(c.turns) >= 2 for c in CASES)


def test_chunk_and_player_ids_exist():
    chunk_ids = {c.chunk_id for c in load_and_chunk_policies()}
    for c in CASES:
        assert set(c.expected_chunk_ids) <= chunk_ids
        for ev in c.setup:
            assert ev.player_id in PLAYER_IDS
        if c.expect:
            for pid in (c.expect.out_player_id, c.expect.in_player_id):
                assert pid is None or pid in PLAYER_IDS


def test_covers_required_shapes():
    subtypes = {c.expected_subtype for c in CASES}
    assert {"POLICY_RAG", "CAPTAIN_PICK", "PLAYER_ADVISORY", "ROSTER_SWAP"} <= subtypes
    assert any(c.expected_mode == "ACTION_PROPOSAL" for c in CASES)
    assert any(c.expected_mode == "READ_ONLY_QA" and "swap" in c.turns[0].lower() for c in CASES)
