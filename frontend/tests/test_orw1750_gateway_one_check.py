"""ORW-1750: a gateway turn (feature 0072: Telegram and the other messaging platforms) runs the web path's closing 'one check' (ORW-1249) on the narrated reply.

Before: `gateway/handler.py::_call_player_turn` ran only the knowledge wall, the presence wall, the inline-planning scrub and `scrub_for_platform`, so a reply the web path's check would
rewrite (or replace with the engine's plain line) reached the platform as the narrator wrote it: here, the narrator saying a houseguest was voted out when the engine has evicted nobody.
After: the gateway runs the SAME `one_check_turn.check_turn` (no second implementation), with the same switch (`agent_loop.one_check_active`) and the same fail-closed posture: a check
that cannot judge (the state unreadable, the check raising) sends the honest pause line, never the unchecked draft; a clean reply passes unchanged.

Stubbed engine and narrator only (no model, no key). Invented names, roles only."""
from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _FRONTEND not in sys.path:
    sys.path.insert(0, _FRONTEND)

# A closed-set phantom: the narrator announces an eviction the engine has not run (the scene-breaker rule of the one check, a go-live rule).
PHANTOM = "Before the ceremony starts, Bo Lane tells everyone that Ana Reed has been voted out."
CLEAN = "Cy Moss is rinsing a mug at the sink."
REWRITE = "Cy Moss rinses a mug at the sink while the house waits for the week to start."


def _board():
    """A premiere board: three houseguests, all active, nobody evicted, no ceremony yet."""
    return {"started": True, "phase": "premiere", "ceremony": {"hoh": None, "nominees": [], "veto": {}}, "eviction": None, "finished": False,
            "player": {"id": "p", "name": "Wren Alder", "status": "active"},
            "whereabouts": {"room": "kitchen", "present": [{"name": "Cy Moss"}]}, "timeOfDay": "evening", "beatSeq": 5,
            "house": [{"id": "a", "name": "Ana Reed", "status": "active"}, {"id": "b", "name": "Bo Lane", "status": "active"}, {"id": "c", "name": "Cy Moss", "status": "active"}]}


def _engine(board=None, polled_exc=None):
    """A fake `src.orwell_engine` with every read a gateway turn (and its check) makes."""
    eng = MagicMock()
    eng.EngineToolError = type("EngineToolError", (Exception,), {"no_game": False})
    b = board if board is not None else _board()
    eng.get_game_state = AsyncMock(return_value=b)
    eng.get_game_state_polled = AsyncMock(side_effect=polled_exc) if polled_exc else AsyncMock(return_value=b)
    eng.get_moment_prompt = AsyncMock(return_value={"systemPrompt": "You are in the house."})
    eng.sealed_from_house = AsyncMock(return_value=[])
    eng.knowledge_scope_manifest = AsyncMock(return_value=[])
    return eng


def _patches(eng, draft, rewrite=None):
    """The ORW-1749 harness pattern: point `from src import orwell_engine` (module AND package attribute) at the fake; stub the narration, the rewrite call and the consequence fold."""
    import src.orwell_engine  # noqa: F401  (bind the attribute so it can be patched)
    from src import engine_read_cache
    ps = [patch.dict("sys.modules", {"src.orwell_engine": eng}), patch("src.orwell_engine", eng),
          patch("gateway.handler.fold_gateway_turn", AsyncMock(return_value=None)),
          patch("gateway.handler._narrate_gateway_turn", AsyncMock(return_value=draft)),
          patch.object(engine_read_cache, "peek", lambda *a, **k: None)]
    if rewrite is not None:
        ps.append(patch("gateway.handler._rewrite_gateway_turn", rewrite))
    return ps


@pytest.fixture(autouse=True)
def _check_on_and_clean(monkeypatch):
    """The shipped switches (`game_one_check` and the hold, both ON by default) are pinned ON here, and the judge rules that call the utility model are pinned OFF (no model in a test):
    the deterministic rules decide. Process caches the walls keep are cleared."""
    from src import settings as st
    real = st.get_setting
    pinned = {"game_one_check": True, "game_hold_until_checked": True, "game_one_check_judge": False, "game_one_check_canon_judge": False, "game_one_check_persona_judge": False}
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: pinned[k] if k in pinned else real(k, d))
    from src import one_check
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ("scene-breaker", "knowledge-wall", "presence-wall"))
    import routes.chat_helpers as ch
    ch._KW_SEALED_CACHE.clear()
    ch._LAST_BEAT_SIG.clear()
    yield
    one_check.reset_registry()


def _turn(eng, draft, rewrite=None, message="What is everyone saying?"):
    from gateway.handler import handle_platform_turn
    ps = _patches(eng, draft, rewrite)
    for p in ps:
        p.start()
    try:
        return asyncio.run(handle_platform_turn("telegram", "telegram:1", message, orwell_user="u-1750"))
    finally:
        for p in reversed(ps):
            p.stop()


def test_a_phantom_eviction_never_reaches_the_platform_the_check_rewrites_it():
    calls = []

    async def rewrite(msgs, user):
        calls.append(msgs)
        return REWRITE
    out = _turn(_engine(), PHANTOM + " " + CLEAN, rewrite=rewrite)
    assert "voted out" not in out
    assert out == REWRITE
    assert len(calls) == 1  # ONE rewrite, as on the web path
    assert "Production note" in calls[0][-1]["content"] and calls[0][-2] == {"role": "assistant", "content": PHANTOM + " " + CLEAN}


def test_a_rewrite_that_still_carries_the_phantom_gives_the_engine_plain_line_never_the_draft():
    async def rewrite(msgs, user):
        return PHANTOM
    out = _turn(_engine(), PHANTOM + " " + CLEAN, rewrite=rewrite)
    assert "voted out" not in out
    assert "Cy Moss" in out and "here with you" in out  # the plain line from the engine's facts (who is here)


def test_a_failed_rewrite_call_gives_the_plain_line():
    async def rewrite(msgs, user):
        raise RuntimeError("model down")
    out = _turn(_engine(), PHANTOM + " " + CLEAN, rewrite=rewrite)
    assert "voted out" not in out and "here with you" in out


def test_a_clean_reply_passes_unchanged_and_asks_for_no_rewrite():
    rewrite = AsyncMock(return_value=REWRITE)
    out = _turn(_engine(), CLEAN, rewrite=rewrite)
    assert out == CLEAN
    rewrite.assert_not_called()


def test_an_unreadable_board_fails_closed_the_pause_line_not_the_draft():
    from src.agent_loop import _NARRATOR_AWAY_LINE
    out = _turn(_engine(polled_exc=RuntimeError("engine blip")), PHANTOM + " " + CLEAN, rewrite=AsyncMock(return_value=REWRITE))
    assert "voted out" not in out and CLEAN not in out
    assert out == _NARRATOR_AWAY_LINE


def test_a_check_that_raises_fails_closed_the_pause_line_not_the_draft():
    from src.agent_loop import _NARRATOR_AWAY_LINE
    with patch("src.one_check_turn.check_turn", AsyncMock(side_effect=RuntimeError("check bug"))):
        out = _turn(_engine(), PHANTOM + " " + CLEAN, rewrite=AsyncMock(return_value=REWRITE))
    assert "voted out" not in out and CLEAN not in out
    assert out == _NARRATOR_AWAY_LINE


def test_the_check_switched_off_is_the_rollback_the_reply_is_as_before(monkeypatch):
    from src import settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: False if k == "game_one_check" else real(k, d))
    rewrite = AsyncMock(return_value=REWRITE)
    out = _turn(_engine(), PHANTOM + " " + CLEAN, rewrite=rewrite)
    assert PHANTOM in out  # off: the gateway's walls only, as before ORW-1750
    rewrite.assert_not_called()


def test_the_gateway_calls_the_web_paths_check_not_a_copy():
    """One implementation: the handler imports `one_check_turn.check_turn` and the web path's switch; it defines no rule of its own."""
    import inspect
    import gateway.handler as h
    src_text = inspect.getsource(h)
    assert "one_check_turn" in src_text and "check_turn(" in src_text and "one_check_active(" in src_text
    assert "register_rule" not in src_text and "run_check(" not in src_text


def test_the_rewrite_goes_through_the_gateway_walls_and_drops_a_tool_call(monkeypatch):
    """The rewrite call is the narrator's model, and its text passes the same walls the draft passed (the web path runs the rewrite through its own per-chunk pipeline)."""
    import gateway.handler as h

    async def llm(messages):
        return '<tool_call>{"name": "advanceGame"}</tool_call>'
    monkeypatch.setattr(h, "_resolve_gateway_llm", AsyncMock(return_value=llm))
    assert asyncio.run(h._rewrite_gateway_turn([{"role": "user", "content": "x"}], "u-1750")) == ""

    async def llm2(messages):
        return CLEAN
    seen = []

    async def kw(user, text):
        seen.append(text)
        return text
    monkeypatch.setattr(h, "_resolve_gateway_llm", AsyncMock(return_value=llm2))
    monkeypatch.setattr(h, "screen_knowledge_wall", kw)
    monkeypatch.setattr(h, "screen_presence_wall", AsyncMock(side_effect=lambda user, text: text))
    assert asyncio.run(h._rewrite_gateway_turn([{"role": "user", "content": "x"}], "u-1750")) == CLEAN
    assert seen == [CLEAN]
