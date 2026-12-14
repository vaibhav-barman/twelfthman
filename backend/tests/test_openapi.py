"""OpenAPI contract: tags, operation ids, documented errors and the committed schema file."""

from __future__ import annotations

import json

import pytest

from backend.openapi_dump import OPENAPI_PATH, build_schema, render_schema

TAGS = {"auth", "state", "toss", "roster", "booking", "chat", "admin", "health", "compliance"}
METHODS = {"get", "post", "put", "delete", "patch"}

PUBLIC = {
    "/api/v1/auth/demo-login",
    "/api/v1/compliance/config",
    "/api/v1/health/llm",
    "/api/v1/webhooks/toss",
    "/health",
}
# Routes that carry their own (non-default) limit or none at all.
NOT_LIMITED = {"/api/v1/health/llm", "/health"}
LIMITED_429 = {"/api/v1/chat", "/api/v1/chat/stream", "/api/v1/auth/demo-login"}
BODY_ROUTES = {
    ("/api/v1/auth/demo-login", "post"),
    ("/api/v1/chat", "post"),
    ("/api/v1/chat/stream", "post"),
    ("/api/v1/confirm-booking", "post"),
    ("/api/v1/webhooks/toss", "post"),
}
ADMIN = {"/api/v1/reset", "/api/v1/auth/demo-login"}


@pytest.fixture(scope="module")
def schema() -> dict:
    return build_schema()


def _operations(schema: dict):
    for path, item in schema["paths"].items():
        for method, op in item.items():
            if method in METHODS:
                yield path, method, op


def test_every_operation_has_tag_summary_and_unique_id(schema) -> None:
    ids: list[str] = []
    for path, _method, op in _operations(schema):
        assert op.get("tags") and set(op["tags"]) <= TAGS, (path, op.get("tags"))
        assert op.get("summary"), path
        ids.append(op["operationId"])
        assert not op["operationId"].startswith(("get_api", "post_api")), op["operationId"]
    assert len(ids) == len(set(ids))
    assert "approve_swap" in ids and "chat_stream" in ids


def test_spa_catch_all_and_static_are_excluded(schema) -> None:
    assert "/{full_path}" not in schema["paths"]
    assert not any(p.startswith("/assets") for p in schema["paths"])


def test_protected_routes_declare_bearer_and_401(schema) -> None:
    assert schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    for path, _method, op in _operations(schema):
        if path in PUBLIC:
            assert "security" not in op, path
        else:
            assert op["security"] == [{"HTTPBearer": []}], path
            assert "401" in op["responses"], path


def test_documented_error_responses(schema) -> None:
    for path, _method, op in _operations(schema):
        codes = set(op["responses"])
        if path == "/api/v1/reset":
            assert "403" in codes
        if path in LIMITED_429 or path not in NOT_LIMITED:
            assert "429" in codes, path
        else:
            assert "429" not in codes, path
        if (path, method) in BODY_ROUTES:
            assert "422" in codes, path
        for code in codes:
            if code.startswith(("4", "5")):
                assert "application/json" in op["responses"][code]["content"], (path, code)
    paths = schema["paths"]
    for p in ("/api/v1/approve-swap", "/api/v1/confirm-booking", "/api/v1/cancel-booking"):
        assert {"403", "404", "409"} <= set(paths[p]["post"]["responses"]), p
        ref = paths[p]["post"]["responses"]["409"]["content"]["application/json"]["schema"]
        assert ref["$ref"].endswith("/ActionErrorResponse")
    ref = paths["/api/v1/state"]["get"]["responses"]["401"]["content"]["application/json"]["schema"]
    assert ref["$ref"].endswith("/ErrorResponse")


def test_chat_stream_is_event_stream(schema) -> None:
    ok = schema["paths"]["/api/v1/chat/stream"]["post"]["responses"]["200"]
    assert "text/event-stream" in ok["content"]


def test_schema_has_no_env_specific_values(schema) -> None:
    text = json.dumps(schema)
    assert "servers" not in schema
    assert "localhost" not in text and "127.0.0.1" not in text
    assert "api_key" not in text.lower().replace("api_key_", "")


def test_committed_openapi_json_is_current() -> None:
    assert OPENAPI_PATH.exists(), "docs/openapi.json is missing: run `make openapi`"
    committed = OPENAPI_PATH.read_text()
    assert committed == render_schema(build_schema()), (
        "docs/openapi.json is out of date: run `make openapi` (then `make types`) and commit"
    )
