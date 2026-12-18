"""Regression tests for the security-hardening findings (see docs/security-report.md).

Each test fails on the code before its fix and passes after it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from backend.agent_graph import TwelfthmanAgentGraph
from backend.fantasy_engine import FantasyEngine
from backend.llm_factory import LLMFactory
from backend.main import create_app
from backend.rag_pipeline import HybridRagPipeline
from backend.tests.auth_util import login
from backend.tests.test_api import _ApiTestFakeModel, _create_test_client
from backend.tests.test_llm_fallback import _FakeChatModel, _make_spec

REPO = Path(__file__).resolve().parents[2]
FAKE_KEY = "AIzaSyFAKEKEY-not-real-1234567890abcd"


# --- SEC-01: provider error text must not reach API clients -----------------------------


def _leaky(_payload: Any) -> Any:
    raise RuntimeError(
        f"401 Unauthorized for url https://generativelanguage.example/v1/models?key={FAKE_KEY} "
        "Authorization: Bearer gsk_fakegroqkey1234567890"
    )


def test_sec01_fallback_error_is_classified_not_raw_provider_text() -> None:
    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        custom_providers=[
            _make_spec("gemini_primary", "m-a", _FakeChatModel(text_fn=_leaky)),
            _make_spec("groq", "m-b", _FakeChatModel(text_fn=lambda _: AIMessage(content="ok"))),
        ],
    )
    result = factory.invoke_text(["hello"])
    err = result.fallbacks_tried[0].error
    assert FAKE_KEY not in err
    assert "gsk_" not in err and "Bearer" not in err and "http" not in err
    assert err.startswith("RuntimeError: ")


def test_sec01_chat_response_does_not_echo_provider_error_text() -> None:
    leaky_model = _FakeChatModel(text_fn=_leaky)
    leaky_model.with_structured_output = lambda _schema: _FakeChatModel(text_fn=_leaky)  # type: ignore[method-assign,assignment]
    good = _ApiTestFakeModel()
    eng = FantasyEngine()
    factory = LLMFactory(
        sleep_fn=lambda _s: None,
        custom_providers=[
            _make_spec("gemini_primary", "m-a", leaky_model),
            _make_spec("groq", "m-b", good),  # type: ignore[arg-type]
        ],
    )
    rag = HybridRagPipeline(llm_factory=factory)
    graph = TwelfthmanAgentGraph(fantasy_engine=eng, rag_pipeline=rag, llm_factory=factory)
    client = login(TestClient(create_app(fantasy_engine=eng, llm_factory=factory, agent_graph=graph)))
    resp = client.post("/api/v1/chat", json={"message": "Can I withdraw in Texas?"})
    assert resp.status_code == 200
    body = resp.text
    assert FAKE_KEY not in body
    assert "gsk_fakegroqkey" not in body


def test_sec01_redact_secrets_masks_common_key_shapes() -> None:
    from backend.redaction import redact_secrets

    text = (
        f"key={FAKE_KEY} Authorization: Bearer abc.def.ghi gsk_abcdefghijklmnop1234 "
        "nvapi-abcdefghijklmnop1234 lsv2_pt_abcdefghijklmnop1234 "
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c3JfOTAxIn0.c2lnbmF0dXJlc2lnbmF0dXJl"
    )
    out = redact_secrets(text)
    for leaked in (FAKE_KEY, "abc.def.ghi", "gsk_abc", "nvapi-abc", "lsv2_pt_abc", "eyJhbGci"):
        assert leaked not in out
    assert "[REDACTED]" in out


# --- SEC-02: approve-swap must apply exactly the proposal the human approved -------------


def test_sec02_approve_swap_rejects_player_ids_that_differ_from_the_proposal() -> None:
    client = _create_test_client()
    sim = client.post("/api/v1/simulate-toss").json()
    prop = sim["proposal"]
    assert prop["in_player"]["id"] == "ind_bat_3"

    resp = client.post(
        "/api/v1/approve-swap",
        json={
            "proposal_id": prop["proposal_id"],
            "out_player_id": prop["out_player"]["id"],
            "in_player_id": "ind_bat_4",
        },
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "PROPOSAL_MISMATCH"
    roster_ids = {p["id"] for p in client.get("/api/v1/state").json()["roster"]["players"]}
    assert "ind_bat_4" not in roster_ids and "ind_bat_1" in roster_ids


def test_sec02_approve_swap_with_matching_ids_still_works() -> None:
    client = _create_test_client()
    prop = client.post("/api/v1/simulate-toss").json()["proposal"]
    resp = client.post(
        "/api/v1/approve-swap",
        json={
            "proposal_id": prop["proposal_id"],
            "out_player_id": prop["out_player"]["id"],
            "in_player_id": prop["in_player"]["id"],
        },
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


# --- SEC-03: HSTS on every response served by the public Caddy site ----------------------


def test_sec03_caddyfile_sets_hsts_for_the_whole_site() -> None:
    script = (REPO / "deploy" / "frontend-setup.sh").read_text()
    caddyfile = script.split("cat > /etc/caddy/Caddyfile <<EOF", 1)[1].split("\nEOF", 1)[0]
    assert re.search(
        r'header\s*\{[^}]*Strict-Transport-Security\s+"max-age=\d{7,}', caddyfile
    ) or re.search(r'header\s+Strict-Transport-Security\s+"max-age=\d{7,}', caddyfile)


# --- Low one-line fixes: nginx version banner, dead webhook route, test tools in the image ---


def test_low_nginx_hides_version_and_has_no_dead_webhook_proxy() -> None:
    conf = (REPO / "frontend" / "nginx.conf").read_text()
    assert re.search(r"^\s*server_tokens\s+off;", conf, re.M)
    assert "location /webhooks/" not in conf


def test_low_frontend_runtime_image_is_not_the_eol_nginx_1_27_branch() -> None:
    dockerfile = (REPO / "frontend" / "Dockerfile").read_text()
    runtime = re.search(r"^FROM\s+(nginx:\S+)\s+AS runtime", dockerfile, re.M)
    assert runtime and not runtime.group(1).startswith("nginx:1.27")


def test_low_pytest_is_a_dev_dependency_not_baked_into_the_backend_image() -> None:
    runtime = (REPO / "backend" / "requirements.txt").read_text()
    dev = (REPO / "backend" / "requirements-dev.txt").read_text()
    assert not re.search(r"^pytest\b", runtime, re.M)
    assert re.search(r"^pytest\b", dev, re.M)


# --- SEC-07: missing date of birth or region fails closed for paid contests --------------


def test_sec07_compliance_blocks_unknown_age_and_region_for_paid_entries() -> None:
    from backend.compliance import get_compliance
    from backend.models import BookingErrorCode

    checker = get_compliance()
    age = checker.check_age(None, "TX")
    assert not age.allowed and age.error_code == BookingErrorCode.AGE_UNVERIFIED
    for region in ("", "  ", "ZZ", "texas"):
        res = checker.check_region(region, paid=True)
        assert not res.allowed and res.error_code == BookingErrorCode.REGION_UNKNOWN, region
    assert checker.check_region("", paid=False).allowed  # free contests stay open
    assert checker.check_region("TX", paid=True).allowed
    assert checker.check_age(30, "TX").allowed


def test_sec07_profile_without_dob_or_region_cannot_book_a_paid_contest() -> None:
    eng = FantasyEngine()
    paid = next(c for c in eng.list_contests() if c.entry_fee > 0)
    free = next(c for c in eng.list_contests() if c.entry_fee == 0)
    user = eng._users["usr_901"]

    eng._users["usr_901"] = user.model_copy(update={"date_of_birth": None})
    codes = {c.code for c in eng.check_booking_eligibility("usr_901", paid.id) if not c.passed}
    assert "AGE_UNVERIFIED" in codes
    assert eng.stage_booking_proposal("usr_901", paid.id, explanation="x") is None

    eng._users["usr_901"] = user.model_copy(update={"state": ""})
    codes = {c.code for c in eng.check_booking_eligibility("usr_901", paid.id) if not c.passed}
    assert "REGION_UNKNOWN" in codes
    assert eng.stage_booking_proposal("usr_901", paid.id, explanation="x") is None

    free_codes = {c.code for c in eng.check_booking_eligibility("usr_901", free.id) if not c.passed}
    assert "REGION_UNKNOWN" not in free_codes and "AGE_UNVERIFIED" not in free_codes


# --- SEC-04 mitigation: daily demo budget for chat (whole app and per IP) ----------------


def _budget_app(monkeypatch, tmp_path: Path, *, total: int, per_ip: int):
    from backend.config import reload_settings

    monkeypatch.setenv("DEMO_DAILY_CHAT_LIMIT", str(total))
    monkeypatch.setenv("DEMO_DAILY_CHAT_LIMIT_PER_IP", str(per_ip))
    monkeypatch.setenv("DEMO_USAGE_FILE", str(tmp_path / "usage.json"))
    reload_settings()
    return _create_test_client().app


def _chat(app, ip: str, path: str = "/api/v1/chat") -> dict:
    client = login(TestClient(app, client=(ip, 50000)))
    resp = client.post(path, json={"message": "What is the credit cap?"})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_sec04_app_wide_daily_chat_cap_returns_friendly_message(monkeypatch, tmp_path) -> None:
    app = _budget_app(monkeypatch, tmp_path, total=2, per_ip=10)
    for ip in ("198.51.100.1", "198.51.100.2"):
        assert _chat(app, ip)["rag_trace"]["provider_used"] != "demo-limit"
    capped = _chat(app, "198.51.100.3")
    assert capped["rag_trace"]["provider_used"] == "demo-limit"
    assert "demo limit reached" in capped["answer"].lower()
    assert "tomorrow" in capped["answer"].lower()
    assert capped["proposal"] is None and capped["booking_proposal"] is None


def test_sec04_per_ip_daily_cap(monkeypatch, tmp_path) -> None:
    app = _budget_app(monkeypatch, tmp_path, total=100, per_ip=1)
    assert _chat(app, "198.51.100.9")["rag_trace"]["provider_used"] != "demo-limit"
    assert _chat(app, "198.51.100.9")["rag_trace"]["provider_used"] == "demo-limit"
    assert _chat(app, "198.51.100.10")["rag_trace"]["provider_used"] != "demo-limit"


def test_sec04_stream_endpoint_is_capped_too(monkeypatch, tmp_path) -> None:
    app = _budget_app(monkeypatch, tmp_path, total=1, per_ip=10)
    _chat(app, "198.51.100.20")
    client = login(TestClient(app, client=("198.51.100.21", 50000)))
    resp = client.post("/api/v1/chat/stream", json={"message": "What is the credit cap?"})
    assert resp.status_code == 200
    assert "event: final" in resp.text and "demo-limit" in resp.text


def test_sec04_budget_survives_restart_and_resets_next_day(tmp_path) -> None:
    import datetime as dt

    from backend.demo_budget import DemoBudget

    today = dt.date(2026, 12, 18)
    path = tmp_path / "usage.json"
    first = DemoBudget(daily_limit=2, per_ip_limit=5, path=path, today=lambda: today)
    assert first.try_consume("1.1.1.1") == "ok"
    assert first.try_consume("1.1.1.1") == "ok"
    restarted = DemoBudget(daily_limit=2, per_ip_limit=5, path=path, today=lambda: today)
    assert restarted.try_consume("2.2.2.2") == "daily_limit"
    assert "1.1.1.1" not in path.read_text()  # IPs are stored hashed
    tomorrow = DemoBudget(
        daily_limit=2, per_ip_limit=5, path=path, today=lambda: today + dt.timedelta(days=1)
    )
    assert tomorrow.try_consume("2.2.2.2") == "ok"


def test_sec04_prod_deploy_persists_the_demo_budget_across_hourly_restarts() -> None:
    script = (REPO / "deploy" / "backend-setup.sh").read_text()
    assert "-v /var/lib/twelfthman:/data" in script
    assert "-e DEMO_USAGE_FILE=/data/demo-usage.json" in script
    assert "install -d -o 10001 -g 10001" in script
