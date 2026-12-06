"""ORW-1353: with the overseer active (the shipped default) and no model configured, a stall at the force level still gets the floor's L39b forced advance.

After ORW-1238 the inline overseer runs on the rule table with or without a model. Its pacing verdict is `nudge` (it never picks `force-advance`), and dispatching that
in front of the floor re-prompted every stall, so the L39b force never fired. A pacing verdict now falls through to the floor; the overseer keeps the non-pacing levers.
Roles only; a seeded turn with stubbed engine and narrator."""
import importlib
import json
import os

import pytest

base = importlib.import_module("tests.test_reinject_continue_never_reopen")
al, orwell_engine, chat_helpers, _run, OWNER = base.al, base.orwell_engine, base.chat_helpers, base._run, base.OWNER
_clean_state = base._clean_state


def _stalled_turn_at_the_force_level(monkeypatch, tmp_path, mode):
    base._isolate_settings(monkeypatch, tmp_path)
    from src.settings import save_settings
    save_settings({"overseer_mode": mode})
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)
    monkeypatch.setattr(al, "get_setting", lambda key, default=None: default)
    import src.tool_index as ti
    monkeypatch.setattr(ti, "get_tool_index", lambda: None)
    monkeypatch.setattr(al, "_player_turn_is_lull", lambda messages: True)
    monkeypatch.setattr(al, "_effective_advance_grace", lambda owner: 0)
    al._ADVANCE_STALL_LEVEL[al._belt_key(OWNER)] = al._ADVANCE_FORCE_LEVEL
    chat_helpers._LAST_BEAT_SEQ[OWNER] = 7

    async def fake_state(user=None, **kw):
        return {"phase": "premiere", "moment": "premiere", "week": 1, "finished": False, "house": []}
    monkeypatch.setattr(orwell_engine, "get_game_state", fake_state)
    advances = []

    async def fake_advance(expected_beat_seq=None, idempotency_key=None, user=None):
        advances.append(1)
        return {"beatSeq": 8, "phase": "premiere"}
    monkeypatch.setattr(orwell_engine, "advance_game", fake_advance)

    async def fake_stream(candidates, messages, **kwargs):
        yield 'data: ' + json.dumps({"type": "finish", "reason": "stop"}) + '\n\n'
        yield "data: [DONE]\n\n"
    monkeypatch.setattr(al, "stream_llm_with_fallback", fake_stream)

    async def drive():
        async for _c in al.stream_agent_loop("https://api.openai.com/v1/chat/completions", "deepseek/deepseek-v4-pro",
                                             [{"role": "system", "content": "narrator"}, {"role": "user", "content": "I take a slow lap around the house."}],
                                             max_rounds=2, game_mode="game", owner=OWNER):
            pass
    _run(drive())
    return len(advances)


@pytest.mark.parametrize("mode", ["off", "active"])
def test_the_l39b_force_fires_with_the_overseer_off_or_active(monkeypatch, tmp_path, mode):
    assert _stalled_turn_at_the_force_level(monkeypatch, tmp_path, mode) == 1


def test_the_inline_overseer_does_not_dispatch_a_pacing_nudge():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "agent_loop.py"), encoding="utf-8").read()
    assert 'if _ov_verdict_a is not None and _ov_verdict_a.lever not in ("hold", "nudge"):' in src


@pytest.fixture(autouse=True)
def _orw1297_world_first_off(monkeypatch):
    """ORW-1297 slice 2: under world first the schedule moves the weekly beats and these narrator-advance belts stand down (pinned in test_orw1297_s2_belts_stand_down.py). This file pins the belt itself, so it runs with world first off."""
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")
