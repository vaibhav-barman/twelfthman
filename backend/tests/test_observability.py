"""LangSmith tracing: off without a key, redacted when on, and tagged per chat turn."""

from __future__ import annotations

import json
from typing import Any

import langsmith as ls
import pytest
import requests
from fastapi.testclient import TestClient
from langsmith import Client
from langsmith.utils import tracing_is_enabled

from backend.agent_graph import TwelfthmanAgentGraph
from backend.config import Settings, reload_settings
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory, ProviderSpec
from backend.main import create_app
from backend.observability import build_client, configure_tracing
from backend.rag_pipeline import HybridRagPipeline
from backend.tests.test_api import _ApiTestFakeModel

FAKE_PROVIDER_KEY = "AIzaSyFAKEKEY-not-real-0000000000000"
FAKE_LS_KEY = "lsv2_pt_fake_test_key_0000000000000000"
FAKE_APPROVAL = "0123456789abcdef0123456789abcdef." + "a" * 64


class _CapturingSession(requests.Session):
    """Records what the LangSmith client would upload; never touches the network."""

    def __init__(self) -> None:
        super().__init__()
        self.bodies: list[str] = []

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:  # type: ignore[override]
        data = kwargs.get("data")
        if isinstance(data, bytes):
            self.bodies.append(data.decode("utf-8", "replace"))
        elif data is not None:
            self.bodies.append(str(data))
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b"{}"
        resp.headers["content-type"] = "application/json"
        resp.url = url
        return resp


@pytest.fixture()
def restore_tracing(monkeypatch):
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        monkeypatch.setenv(name, "false")
    yield
    ls.configure(enabled=False, client=None, project_name=None, tags=None)
    monkeypatch.undo()
    reload_settings()


def test_tracing_stays_off_without_a_key_even_if_tracing_flag_is_true(restore_tracing) -> None:
    s = Settings(_env_file=None, LANGSMITH_TRACING=True, LANGSMITH_API_KEY="")
    assert configure_tracing(s) is False
    assert not tracing_is_enabled()


def test_tracing_off_by_default(restore_tracing) -> None:
    assert configure_tracing(Settings(_env_file=None)) is False
    assert not tracing_is_enabled()


def _traced_client(session: _CapturingSession) -> TestClient:
    s = Settings(
        _env_file=None,
        LANGSMITH_TRACING=True,
        LANGSMITH_API_KEY=FAKE_LS_KEY,
        LANGSMITH_PROJECT="twelfthman-test",
    )
    ls_client: Client = build_client(
        s, api_url="http://langsmith.invalid", session=session, auto_batch_tracing=False
    )
    eng = FantasyEngine()
    fake = _ApiTestFakeModel()
    spec = ProviderSpec(
        name="gemini_primary",
        display_label="Gemini Primary",
        model_id="gemini-test",
        fast_model_id="gemini-test",
        env_var="GOOGLE_API_KEY",
        active=True,
        supported_models=["gemini-test"],
        builder=lambda _m, _t, _r: fake,  # type: ignore[return-value]
    )
    factory = LLMFactory(custom_providers=[spec])
    rag = HybridRagPipeline(llm_factory=factory)
    graph = TwelfthmanAgentGraph(fantasy_engine=eng, rag_pipeline=rag, llm_factory=factory)
    app = create_app(fantasy_engine=eng, llm_factory=factory, agent_graph=graph)
    assert configure_tracing(s, client=ls_client) is True  # after create_app's own call
    return TestClient(app)


def test_traces_redact_keys_jwts_approval_tokens_and_authorization(restore_tracing) -> None:
    session = _CapturingSession()
    client = _traced_client(session)
    login = client.post("/api/v1/auth/demo-login", json={"user_id": "usr_901"})
    jwt = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {jwt}"}

    message = (
        f"Can I withdraw in Texas? my key={FAKE_PROVIDER_KEY} "
        f"Authorization: Bearer {jwt} approval {FAKE_APPROVAL}"
    )
    resp = client.post("/api/v1/chat", json={"message": message[:1500]}, headers=headers)
    assert resp.status_code == 200
    ls.get_current_run_tree()  # no-op; keeps the import used in all SDK versions
    uploaded = "\n".join(session.bodies)

    assert uploaded, "tracing was on but nothing was uploaded"
    assert '"chat_turn"' in uploaded
    for secret in (FAKE_PROVIDER_KEY, jwt, FAKE_APPROVAL, FAKE_LS_KEY):
        assert secret not in uploaded
    assert "[REDACTED]" in uploaded


def test_chat_turn_is_tagged_with_route_provider_model_cache_and_age_rule(restore_tracing) -> None:
    session = _CapturingSession()
    client = _traced_client(session)
    jwt = client.post("/api/v1/auth/demo-login", json={"user_id": "usr_902"}).json()["access_token"]
    resp = client.post(
        "/api/v1/chat",
        json={"message": "Book me into the Mega contest"},
        headers={"Authorization": f"Bearer {jwt}"},
    )
    assert resp.status_code == 200

    turns = []
    for body in session.bodies:
        try:
            run = json.loads(body)
        except ValueError:
            continue
        if run.get("name") == "chat_turn" and run.get("tags"):
            turns.append(run)
    assert turns, "no finished chat_turn run was uploaded"
    run = turns[-1]
    tags = set(run["tags"])
    assert "route:action" in tags
    assert "age_blocked:true" in tags  # Maya: MA, 20, paid contest
    assert any(t.startswith("provider:") for t in tags)
    assert any(t.startswith("model:") for t in tags)
    assert "cache:miss" in tags
    meta = run["extra"]["metadata"]
    assert meta["demo_user_id"] == "usr_902"
    assert meta["compliance_block"] == "UNDERAGE"
    assert run["name"] == "chat_turn"  # the user id is metadata, never the run name


def test_prod_deploy_reads_langsmith_key_from_parameter_store_only() -> None:
    from pathlib import Path

    script = (Path(__file__).resolve().parents[2] / "deploy" / "backend-setup.sh").read_text()
    assert "$P/LANGSMITH_API_KEY" in script  # loaded with the other SecureStrings
    assert "-e LANGSMITH_API_KEY" not in script  # never a plain env var on the unit
    assert "-e LANGSMITH_PROJECT=twelfthman-prod" in script
    assert "-e LANGSMITH_TRACING=true" in script
