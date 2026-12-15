"""ORW-1328 (TC-7.4, third slice): with the reading call having read the turn, the game turn's tool contract drops the two bullets that tell the narrator to call what it no longer calls.
Without the reading the preamble is byte-identical. Roles only."""
from __future__ import annotations

import re

from src import agent_loop as al


def test_without_the_reading_the_preamble_is_unchanged():
    assert al.game_agent_preamble(False) is al.GAME_AGENT_PREAMBLE


def test_with_the_reading_the_dead_bullets_are_gone_and_the_failure_and_decision_bullets_stay():
    r = al.game_agent_preamble(True)
    assert "COMPETITION WINNER" not in r and "record real scenes with recordInteraction" not in r
    assert "IF AN OUTCOME TOOL FAILS" in r and "NEVER blindly retry advanceGame or submitDecision" in r
    assert "Binding decisions happen ONLY through submitDecision" in r
    assert "never state week, phase, HOH, nominees, or veto from recollection" in r  # the ground-truth bullet
    assert r.startswith(al._STABLE_TAIL_START)
    assert len(al.GAME_AGENT_PREAMBLE) - len(r) > 600


def test_what_is_kept_is_a_whole_set_of_the_original_bullets_and_nothing_new():
    full, r = al.GAME_AGENT_PREAMBLE, al.game_agent_preamble(True)
    bullets = lambda t: [b for b in re.split(r"(?m)^(?=- )", t.partition("RULES:\n")[2]) if b.strip()]
    assert len(bullets(full)) == 5 and len(bullets(r)) == 3
    assert all(b in full for b in bullets(r))
    assert r.partition("RULES:\n")[0] == full.partition("RULES:\n")[0]


def test_the_system_prompt_uses_it_only_on_a_turn_the_reading_read(monkeypatch):
    seen = []
    monkeypatch.setattr(al, "_prose_toolless_this_turn", lambda owner: seen.append(owner) or True)
    msgs, _ = al._build_system_prompt([{"role": "user", "content": "hi"}], "m", None, None, game_mode="game", owner="o1")
    text = " ".join(m["content"] for m in msgs if m.get("role") == "system" and isinstance(m.get("content"), str))
    assert "IF AN OUTCOME TOOL FAILS" in text and "COMPETITION WINNER" not in text and seen == ["o1"]
    monkeypatch.setattr(al, "_prose_toolless_this_turn", lambda owner: False)
    msgs, _ = al._build_system_prompt([{"role": "user", "content": "hi"}], "m", None, None, game_mode="game", owner="o1")
    assert "COMPETITION WINNER" in " ".join(m["content"] for m in msgs if m.get("role") == "system" and isinstance(m.get("content"), str))
