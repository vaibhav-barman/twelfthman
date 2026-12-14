"""SSE streaming tests (task 3.5): POST /api/v1/chat/stream."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.tests.auth_util import login
from backend.fantasy_engine import FantasyEngine
from backend.main import create_app
from backend.telemetry import MetricsStore
from backend.tests.test_memory import Q1, Q2, SID_A, SWAP, _build, _prompts

URL = "/api/v1/chat/stream"
VOLATILE = {"latency_ms", "proposal_id", "created_at", "timestamp"}


def parse_sse(text: str) -> list[tuple[str, Any]]:
    """Parse raw SSE text into (event, json data) frames; comments are skipped."""
    frames: list[tuple[str, Any]] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        event, data = "message", []
        for line in block.split("\n"):
            if line.startswith(":") or not line:
                continue
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                event = value
            elif field == "data":
                data.append(value)
        if data:
            frames.append((event, json.loads("\n".join(data))))
    return frames


def _strip(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip(v) for k, v in obj.items() if k not in VOLATILE}
    if isinstance(obj, list):
        return [_strip(v) for v in obj]
    return obj


def _client(cache: bool = False, store: MetricsStore | None = None):
    graph, log, eng = _build(cache=cache)
    app = create_app(
        fantasy_engine=eng, agent_graph=graph, llm_factory=graph._llm, metrics_store=store
    )
    return login(TestClient(app)), graph, eng


def _stream(client: TestClient, **body: Any) -> list[tuple[str, Any]]:
    r = client.post(URL, json=body)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    return parse_sse(r.text)


def test_policy_question_event_order() -> None:
    client, _, _ = _client()
    frames = _stream(client, message=Q1)
    events = [e for e, _ in frames]
    assert events.count("final") == 1 and events[-1] == "final"
    assert set(events[:-1]) == {"step"}
    steps = [d["step"] for e, d in frames if e == "step"]
    assert steps == ["ROUTING", "CACHE_LOOKUP", "RETRIEVING", "RERANKING", "GENERATING"]
    assert all(d["label"] for e, d in frames if e == "step")


def test_final_equals_chat_response() -> None:
    for msg in (Q1, SWAP):
        c1, _, e1 = _client()
        c2, _, e2 = _client()
        for c in (c1, c2):
            c.post("/api/v1/simulate-toss")
        chat = c1.post("/api/v1/chat", json={"message": msg}).json()
        final = [d for e, d in _stream(c2, message=msg) if e == "final"][0]
        assert _strip(final) == _strip(chat)


def test_swap_streams_staging_and_stays_pending() -> None:
    client, _, eng = _client()
    client.post("/api/v1/simulate-toss")
    before = [p.id for p in eng.get_roster_state("usr_901").players]
    frames = _stream(client, message=SWAP)
    assert "STAGING_PROPOSAL" in [d["step"] for e, d in frames if e == "step"]
    final = frames[-1][1]
    assert frames[-1][0] == "final"
    assert final["proposal"]["status"] == "PENDING"
    assert final["roster_mutated"] is False
    assert [p.id for p in eng.get_roster_state("usr_901").players] == before


def test_cache_hit_emits_cache_lookup_then_final() -> None:
    client, _, _ = _client(cache=True)
    first = _stream(client, message=Q1)
    assert first[-1][1]["rag_trace"]["cache_hit"] is False
    second = _stream(client, message=Q1)
    assert [d["step"] for e, d in second if e == "step"] == ["ROUTING", "CACHE_LOOKUP"]
    assert second[-1][0] == "final" and second[-1][1]["rag_trace"]["cache_hit"] is True
    assert "RETRIEVING" not in [d.get("step") for e, d in second if e == "step"]


def test_error_event_has_no_final_and_no_traceback() -> None:
    client, graph, _ = _client()

    def boom(*_a: Any, **_k: Any):
        raise RuntimeError("secret internal detail /usr/lib/x.py")
        yield  # pragma: no cover

    graph.stream_chat = boom  # type: ignore[method-assign]
    frames = _stream(client, message=Q1)
    assert [e for e, _ in frames] == ["error"]
    msg = frames[0][1]["message"]
    assert msg and "Traceback" not in msg and "secret" not in msg and ".py" not in msg


def test_error_after_steps_ends_stream_with_single_error() -> None:
    client, graph, _ = _client()
    graph._graph.stream = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))  # type: ignore[method-assign]
    frames = _stream(client, message=Q1)
    assert [e for e, _ in frames] == ["error"]


def test_session_id_follow_up_remembers_turn_one() -> None:
    g, log, eng = _build()
    client = login(TestClient(create_app(fantasy_engine=eng, agent_graph=g, llm_factory=g._llm)))
    _stream(client, message=Q1, session_id=SID_A)
    log.clear()
    frames = _stream(client, message=Q2, session_id=SID_A)
    assert frames[-1][0] == "final"
    assert Q1 in _prompts(log, "IntentClassification")[0]


def test_bad_session_id_is_422_before_stream() -> None:
    client, _, _ = _client()
    r = client.post(URL, json={"message": Q1, "session_id": "bad id!"})
    assert r.status_code == 422


def test_metrics_counts_stream_requests() -> None:
    store = MetricsStore(window=20)
    client, _, _ = _client(store=store)
    _stream(client, message=Q1)
    data = client.get("/api/v1/metrics").json()
    assert data["requests"] == 1
    assert data["llm_calls"] > 0
    assert store.snapshot().requests == 1


def test_anonymous_thread_is_cleaned_up() -> None:
    client, graph, _ = _client()
    _stream(client, message=Q1)
    assert graph._threads == set()
