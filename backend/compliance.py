"""Region and age gates, driven by `compliance.json` (synthetic demo rules, not legal advice).

Pure Python: the LLM never decides eligibility. Region rules and the age gate apply to
paid entries only, which matches the pre-existing behaviour (free contests are open to
everyone). For paid entries they fail closed: no date of birth (unknown age), an empty
region or a region code with no rule in compliance.json blocks the entry.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.config import get_settings
from backend.models import (
    BookingErrorCode,
    ComplianceConfigResponse,
    HelpLink,
    RegionRule,
    ResponsibleGamingInfo,
)


@dataclass(frozen=True)
class ComplianceResult:
    allowed: bool
    error_code: BookingErrorCode | None = None
    message: str = ""


_OK = ComplianceResult(True)


class ComplianceChecker:
    def __init__(self, config: dict[str, Any]) -> None:
        self._config = config
        self.mode: str = config.get("mode", "denylist")
        self.default_min_age: int = int(config.get("default_min_age", 18))
        self._regions: dict[str, dict[str, Any]] = config.get("regions", {})
        self._denylist = {c.upper() for c in config.get("denylist", [])}
        self._allowlist = {c.upper() for c in config.get("allowlist", [])}
        self._known_regions = (
            {c.upper() for c in self._regions} | self._denylist | self._allowlist
        )

    @classmethod
    def from_path(cls, path: Path | str) -> ComplianceChecker:
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def _rule(self, region_code: str) -> dict[str, Any] | None:
        return self._regions.get(region_code.upper())

    def min_age_for(self, region_code: str) -> int:
        rule = self._rule(region_code)
        return int(rule["min_age"]) if rule else self.default_min_age

    def check_region(self, region_code: str, *, paid: bool) -> ComplianceResult:
        if not paid:
            return _OK
        code = (region_code or "").strip().upper()
        if not code or (self.mode != "allowlist" and code not in self._known_regions):
            # Fail closed: no region on file, or (denylist mode) one we have no rule for.
            # Allowlist mode already refuses anything unlisted, below.
            return ComplianceResult(
                False,
                BookingErrorCode.REGION_UNKNOWN,
                "Paid contests need a verified region on your profile.",
            )
        if self.mode == "allowlist":
            if code not in self._allowlist:
                return ComplianceResult(
                    False,
                    BookingErrorCode.REGION_NOT_ALLOWED,
                    f"Paid contests are not available in {region_code}.",
                )
        elif code in self._denylist:
            return ComplianceResult(
                False,
                BookingErrorCode.STATE_RESTRICTED,
                f"Paid contests are not available in {region_code}.",
            )
        rule = self._rule(code)
        if rule is not None and not rule.get("paid_contests_allowed", True):
            return ComplianceResult(
                False,
                BookingErrorCode.STATE_RESTRICTED,
                f"Paid contests are not available in {region_code}.",
            )
        return _OK

    def check_age(self, age: int | None, region_code: str) -> ComplianceResult:
        if age is None:
            # Fail closed: the age rule cannot be checked without a date of birth.
            return ComplianceResult(
                False,
                BookingErrorCode.AGE_UNVERIFIED,
                "Paid contests need a verified date of birth on your profile.",
            )
        minimum = self.min_age_for(region_code)
        if age < minimum:
            return ComplianceResult(
                False,
                BookingErrorCode.UNDERAGE,
                f"You must be at least {minimum} to join paid contests in {region_code}.",
            )
        return _OK

    def config_response(self) -> ComplianceConfigResponse:
        cfg = self._config
        rg = cfg["responsible_gaming"]
        return ComplianceConfigResponse(
            mode=self.mode,  # type: ignore[arg-type]
            default_min_age=self.default_min_age,
            regions=[RegionRule(code=code, **rule) for code, rule in self._regions.items()],
            responsible_gaming=ResponsibleGamingInfo(
                helpline_label=rg["helpline_label"],
                helpline_url=rg["helpline_url"],
                links=[HelpLink(**link) for link in rg.get("links", [])],
                age_notice=rg["age_notice"],
            ),
            disclaimer=cfg["disclaimer"],
        )


@lru_cache(maxsize=1)
def get_compliance() -> ComplianceChecker:
    return ComplianceChecker.from_path(get_settings().compliance_config_file)


def reload_compliance() -> ComplianceChecker:
    get_compliance.cache_clear()
    return get_compliance()


def check_region(region_code: str, *, paid: bool) -> ComplianceResult:
    return get_compliance().check_region(region_code, paid=paid)


def check_age(age: int | None, region_code: str) -> ComplianceResult:
    return get_compliance().check_age(age, region_code)


def compliance_config_response() -> ComplianceConfigResponse:
    return get_compliance().config_response()
