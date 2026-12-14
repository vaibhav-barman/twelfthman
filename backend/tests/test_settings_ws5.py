"""WS5 settings: JWT, webhook, rate limits, prod guards."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend import config
from backend.config import Settings

ENV_KEYS = [
    "APP_ENV", "JWT_SECRET", "JWT_ALGORITHM", "JWT_TTL_MINUTES", "WEBHOOK_SECRET",
    "RATE_LIMIT_ENABLED", "RATE_LIMIT_CHAT", "RATE_LIMIT_LOGIN", "RATE_LIMIT_DEFAULT",
    "DEMO_ADMIN_LOGIN_ENABLED", "CORS_ORIGINS",
]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def make(**env) -> Settings:
    return Settings(_env_file=None, **env)


def test_defaults_load():
    s = make()
    assert s.app_env == "dev" and not s.is_prod
    assert s.jwt_secret is None and s.webhook_secret is None
    assert s.jwt_algorithm == "HS256" and s.jwt_ttl_minutes == 60
    assert s.rate_limit_enabled is True
    assert (s.rate_limit_chat, s.rate_limit_login, s.rate_limit_default) == (
        "20/minute", "10/minute", "120/minute",
    )
    assert s.demo_admin_login_enabled is None
    assert s.effective_webhook_secret() is None


def test_env_vars_are_read(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("JWT_TTL_MINUTES", "5")
    monkeypatch.setenv("WEBHOOK_SECRET", "  whsec  ")
    s = Settings(_env_file=None)
    assert s.app_env == "test" and s.jwt_ttl_minutes == 5
    assert s.effective_webhook_secret() == "whsec"
    assert "whsec" not in repr(s)


def test_ttl_must_be_positive():
    with pytest.raises(ValidationError):
        make(JWT_TTL_MINUTES=0)


def test_prod_without_jwt_secret_raises():
    with pytest.raises(RuntimeError):
        make(APP_ENV="prod").resolved_jwt_secret()


def test_prod_with_jwt_secret_returns_it():
    assert make(APP_ENV="prod", JWT_SECRET="s3cret").resolved_jwt_secret() == "s3cret"


@pytest.mark.parametrize("env", ["dev", "test"])
def test_non_prod_returns_stable_ephemeral_secret(env, caplog):
    s = make(APP_ENV=env)
    with caplog.at_level("WARNING", logger=config.logger.name):
        first = s.resolved_jwt_secret()
    assert len(first) >= 32
    assert "JWT_SECRET" in caplog.text
    assert s.resolved_jwt_secret() == first
    assert make(APP_ENV="test").resolved_jwt_secret() == first


def test_prod_rejects_wildcard_cors():
    with pytest.raises(ValidationError):
        make(APP_ENV="prod", CORS_ORIGINS="https://a.example,*")


def test_prod_accepts_explicit_origins_and_dev_allows_wildcard():
    assert make(APP_ENV="prod", CORS_ORIGINS="https://a.example").cors_origin_list == [
        "https://a.example"
    ]
    assert make(APP_ENV="dev", CORS_ORIGINS="*").cors_origin_list == ["*"]


@pytest.mark.parametrize(
    ("env", "explicit", "expected"),
    [
        ("dev", None, True), ("test", None, True), ("prod", None, False),
        ("prod", True, True), ("dev", False, False),
    ],
)
def test_demo_admin_login_resolves_per_env(env, explicit, expected):
    kwargs = {"APP_ENV": env}
    if explicit is not None:
        kwargs["DEMO_ADMIN_LOGIN_ENABLED"] = explicit
    assert make(**kwargs).demo_admin_login_allowed is expected
