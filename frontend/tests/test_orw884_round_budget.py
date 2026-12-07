"""ORW-884 - the per-turn round budget is 12, with a loud log when a turn hits it.

Prod, last 14 days, 341 turns: 52 reached round 2, 10 round 3, 3 round 4, 3 round 5, 1 round 6, none past 6. 12 is twice the observed maximum. The code default (`MAX_AGENT_ROUNDS`), the settings default
(`agent_max_rounds`, which the chat route actually reads) and the route's clamp agree; hitting the cap logs a WARNING with the `ROUND-CAP-HIT` marker and still emits `rounds_exhausted` (the player's Continue).
Roles only."""
from pathlib import Path

from src import agent_tools, settings

ROOT = Path(__file__).resolve().parents[1]


def test_the_code_default_and_the_settings_default_are_twelve():
    assert agent_tools.MAX_AGENT_ROUNDS == 12
    assert settings.DEFAULT_SETTINGS["agent_max_rounds"] == 12


def test_hitting_the_cap_is_a_warning_with_a_marker_and_still_emits_rounds_exhausted():
    src = (ROOT / "src" / "agent_loop.py").read_text(encoding="utf-8")
    i = src.index("ROUND-CAP-HIT")
    seg = src[i - 80:i + 400]
    assert "logger.warning(" in seg
    assert "rounds_exhausted" in src[i:i + 600] and '"type": "rounds_exhausted"' in src[i:i + 700]
