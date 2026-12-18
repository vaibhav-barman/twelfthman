"""Root pytest config: tests never send traces to LangSmith.

backend.config loads the local .env into os.environ (override=False), which would turn on
LangChain's automatic tracing whenever .env holds LANGSMITH_TRACING and a key. Setting the
variables here, before any backend import, wins over .env. Tests that check tracing build
their own client explicitly.
"""

from __future__ import annotations

import os

for _name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
    os.environ[_name] = "false"
for _name in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
    os.environ[_name] = ""
