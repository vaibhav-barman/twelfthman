"""Schema, config and data contract tests for WS4 task 4.0."""

import json
from datetime import date

from backend.config import BACKEND_DIR, Settings
from backend.fantasy_engine import RESTRICTED_STATES
from backend.models import (
    ApprovalToken,
    BookingErrorCode,
    ComplianceConfigResponse,
    OperatorReceipt,
    UserProfile,
)

RAW = json.loads((BACKEND_DIR / "compliance.json").read_text(encoding="utf-8"))


def _config() -> ComplianceConfigResponse:
    regions = [{"code": c, **r} for c, r in RAW["regions"].items()]
    return ComplianceConfigResponse(
        mode=RAW["mode"],
        default_min_age=RAW["default_min_age"],
        regions=regions,
        responsible_gaming=RAW["responsible_gaming"],
        disclaimer=RAW["disclaimer"],
    )


def test_compliance_json_parses():
    cfg = _config()
    assert cfg.synthetic is True
    assert cfg.mode == "denylist"
    assert "not legal advice" in RAW["_note"]
    assert cfg.responsible_gaming.links
    assert "not affiliated" in cfg.disclaimer


def test_lists_reference_known_regions():
    for code in RAW["denylist"] + RAW["allowlist"]:
        assert code in RAW["regions"]


def test_restricted_states_match_legacy_constant():
    restricted = {c for c, r in RAW["regions"].items() if not r["paid_contests_allowed"]}
    assert restricted == set(RESTRICTED_STATES) == set(RAW["denylist"])
    assert RAW["regions"]["MA"]["min_age"] == 21
    assert RAW["regions"]["TX"]["min_age"] == 18


def _user(**kw):
    base = dict(id="u", name="n", state="TX", state_name="Texas", kyc_verified=True,
                wallet_balance=1.0, active_contest="c", contest_entry_fee=1.0)
    return UserProfile(**{**base, **kw})


def test_user_age_computed_and_none_without_dob():
    assert _user().age is None
    today = date.today()
    dob = date(today.year - 30, 1, 1)
    assert _user(date_of_birth=dob).age == 30
    assert _user(date_of_birth=date(today.year - 20, today.month, today.day)).age == 20
    assert "age" in _user(date_of_birth=dob).model_dump()


def test_settings_defaults():
    s = Settings(_env_file=None)
    assert s.data_provider == "synthetic"
    assert s.operator_adapter == "mock"
    assert s.approval_token_ttl_seconds == 300
    assert s.compliance_config_file == BACKEND_DIR / "compliance.json"


def test_mock_data_validates_and_demo_user_is_27():
    data = json.loads(Settings(_env_file=None).data_file_path.read_text(encoding="utf-8"))
    user = UserProfile(**data["user"])
    assert user.date_of_birth == date(1999, 3, 15)
    assert user.age >= 27


def test_new_error_codes_and_schemas():
    assert BookingErrorCode.UNDERAGE.value == "UNDERAGE"
    assert BookingErrorCode.REGION_NOT_ALLOWED.value == "REGION_NOT_ALLOWED"
    assert BookingErrorCode.STATE_RESTRICTED.value == "STATE_RESTRICTED"
    assert {"token", "action", "user_id", "proposal_id", "expires_at"} <= set(ApprovalToken.model_fields)
    assert OperatorReceipt.model_fields["operator"].default == "mock"
