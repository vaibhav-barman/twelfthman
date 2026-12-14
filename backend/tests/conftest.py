"""Shared fixtures: fixed fake auth secrets and a clean settings cache per test."""

from __future__ import annotations

import pytest

from backend.config import reload_settings

FAKE_JWT_SECRET = "test-only-jwt-secret-not-a-real-credential-0123456789"


@pytest.fixture(autouse=True)
def _auth_env(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("JWT_SECRET", FAKE_JWT_SECRET)
    monkeypatch.setenv("WEBHOOK_SECRET", "")  # blank = unset; tests that sign set their own
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    reload_settings()
    yield
    monkeypatch.undo()
    reload_settings()
