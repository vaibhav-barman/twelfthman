"""The landing page's booking-checks graphic must show the checks the engine really runs."""

import re
from pathlib import Path

from backend.fantasy_engine import FantasyEngine

FIELD_PLOT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "landing" / "FieldPlot.tsx"
NUMBER_WORDS = {
    5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve",
}


def _plot_labels() -> list[str]:
    return re.findall(r"label: '([^']+)'", FIELD_PLOT.read_text(encoding="utf-8"))


def _engine_blocking_labels() -> list[str]:
    checks = FantasyEngine().check_booking_eligibility("usr_901", "ct_h2h_10")
    return [c.label for c in checks if c.blocking]


def test_landing_graphic_shows_every_blocking_booking_check_with_the_card_label() -> None:
    assert sorted(_plot_labels()) == sorted(_engine_blocking_labels())


def test_landing_graphic_includes_the_age_check() -> None:
    assert "Age eligible" in _plot_labels()


def test_landing_graphic_count_in_caption_and_alt_text_matches() -> None:
    text = FIELD_PLOT.read_text(encoding="utf-8")
    word = NUMBER_WORDS[len(_engine_blocking_labels())]
    assert f"clear {word} checks" in text
    assert f"the {word} checks run on every booking" in text
