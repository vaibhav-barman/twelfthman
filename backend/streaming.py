"""SSE streaming for chat (task 3.5): node-to-step mapping and the event pump.

`TwelfthmanAgentGraph.stream_chat` yields `StreamStepEvent`s and one `ChatResponse`;
this module maps graph nodes to steps and turns that stream into SSE events.

The graph runs in ONE worker thread (with the telemetry scope opened in that thread)
and hands events to the async response generator through a queue. Iterating a sync
generator across threadpool calls would copy the context per call and break the
`request_scope` contextvar, so we do not do that.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

from fastapi.sse import ServerSentEvent

from backend.models import ChatResponse, StreamErrorEvent, StreamStep, StreamStepEvent
from backend.telemetry import MetricsStore, request_scope

logger = logging.getLogger("twelfthman.streaming")

SAFE_ERROR_MESSAGE = "Something went wrong while processing your request. Please try again."

_STEP_LABELS: dict[StreamStep, str] = {
    StreamStep.ROUTING: "Understanding your question",
    StreamStep.CACHE_LOOKUP: "Checking recent answers",
    StreamStep.RETRIEVING: "Retrieving policy sections",
    StreamStep.RERANKING: "Ranking the most relevant sections",
    StreamStep.GENERATING: "Writing a grounded answer",
    StreamStep.RANKING_PLAYERS: "Ranking players",
    StreamStep.PICKING_CAPTAIN: "Picking captain options",
    StreamStep.STAGING_PROPOSAL: "Preparing a proposal for your approval",
}

# Graph node -> steps announced when that node starts. `remember_turn` emits nothing.
NODE_STEPS: dict[str, tuple[StreamStep, ...]] = {
    "intent_router": (StreamStep.ROUTING,),
    "semantic_cache_lookup": (StreamStep.CACHE_LOOKUP,),
    "read_only_policy_rag": (
        StreamStep.RETRIEVING,
        StreamStep.RERANKING,
        StreamStep.GENERATING,
    ),
    "read_only_player_advisory": (StreamStep.RANKING_PLAYERS,),
    "read_only_contest_listing": (StreamStep.RANKING_PLAYERS,),
    "read_only_captain_pick": (StreamStep.PICKING_CAPTAIN,),
    "action_proposal": (StreamStep.STAGING_PROPOSAL,),
    "action_booking_proposal": (StreamStep.STAGING_PROPOSAL,),
    "remember_turn": (),
}


def step_event(step: StreamStep) -> StreamStepEvent:
    return StreamStepEvent(step=step, label=_STEP_LABELS[step])


def events_for_node(node: str) -> list[StreamStepEvent]:
    return [step_event(s) for s in NODE_STEPS.get(node, ())]


_DONE = object()


def sse_chat_events(
    make_stream: Callable[[], Iterator[StreamStepEvent | ChatResponse]],
    endpoint: str,
    store: MetricsStore | None,
) -> AsyncIterator[ServerSentEvent]:
    """Async generator of SSE events: steps, then exactly one `final` or `error`."""

    async def gen() -> AsyncIterator[ServerSentEvent]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Any] = asyncio.Queue()
        stop = threading.Event()

        def put(item: Any) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, item)

        def worker() -> None:
            try:
                with request_scope(endpoint, store=store):
                    try:
                        for item in make_stream():
                            if stop.is_set():
                                return
                            if isinstance(item, ChatResponse):
                                put(ServerSentEvent(data=item, event="final"))
                                break
                            put(ServerSentEvent(data=item, event="step"))
                    except Exception:
                        logger.exception("chat stream failed")
                        put(
                            ServerSentEvent(
                                data=StreamErrorEvent(message=SAFE_ERROR_MESSAGE),
                                event="error",
                            )
                        )
            finally:
                # After the telemetry scope has recorded, so /metrics sees this request.
                put(_DONE)

        ctx = contextvars.copy_context()
        thread = threading.Thread(target=ctx.run, args=(worker,), daemon=True)
        thread.start()
        try:
            while True:
                item = await queue.get()
                if item is _DONE:
                    return
                yield item
        finally:
            stop.set()

    return gen()
