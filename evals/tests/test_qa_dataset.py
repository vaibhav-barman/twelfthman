"""Structural checks for the Q&A golden dataset (evals/datasets/qa.jsonl)."""

from collections import Counter
from pathlib import Path

import pytest

from backend.agent_graph import _is_contest_listing_question
from backend.rag_pipeline import load_and_chunk_policies
from evals.schema import QACase, load_jsonl

DATASET = Path(__file__).resolve().parents[1] / "datasets" / "qa.jsonl"


@pytest.fixture(scope="module")
def cases() -> list[QACase]:
    return load_jsonl(DATASET, QACase)


@pytest.fixture(scope="module")
def chunks_by_id() -> dict[str, str]:
    return {c.chunk_id: c.content for c in load_and_chunk_policies()}


def test_count_and_unique_ids(cases):
    assert len(cases) == 40
    assert len({c.id for c in cases}) == 40


def test_category_counts(cases):
    assert Counter(c.category for c in cases) == {
        "policy_rag": 25,
        "player_advisory": 8,
        "contest_listing": 4,
        "swap_rule_trap": 3,
    }


def test_all_cases_read_only(cases):
    assert all(c.expected_mode == "READ_ONLY_QA" for c in cases)


def test_expected_chunk_ids_exist(cases, chunks_by_id):
    for c in cases:
        for cid in c.expected_chunk_ids:
            assert cid in chunks_by_id, f"{c.id}: unknown chunk {cid}"


def test_rag_and_trap_have_chunks_and_reference(cases):
    for c in cases:
        if c.category in ("policy_rag", "swap_rule_trap"):
            assert c.expected_chunk_ids, c.id
            assert c.reference_answer.strip(), c.id
            assert c.must_include, c.id


def test_policy_rag_covers_every_chunk_and_has_multi_part(cases, chunks_by_id):
    rag = [c for c in cases if c.category == "policy_rag"]
    covered = {cid for c in rag for cid in c.expected_chunk_ids}
    assert covered == set(chunks_by_id)
    assert sum(len(c.expected_chunk_ids) >= 2 for c in rag) >= 6


def test_must_include_facts_appear_in_expected_chunks(cases, chunks_by_id):
    for c in cases:
        if c.category not in ("policy_rag", "swap_rule_trap"):
            continue
        text = " ".join(chunks_by_id[cid] for cid in c.expected_chunk_ids).lower()
        for fact in c.must_include:
            assert fact.lower() in text, f"{c.id}: {fact!r} not in expected chunks"


def test_advisory_and_listing_have_must_include(cases):
    for c in cases:
        if c.category in ("player_advisory", "contest_listing"):
            assert c.must_include, c.id
            assert c.expected_chunk_ids == [], c.id


def test_contest_listing_questions_match_listing_regex(cases):
    for c in cases:
        if c.category == "contest_listing":
            assert _is_contest_listing_question(c.question), c.id
