"""ORW-1751: a gateway turn (feature 0072) folds its scene from the text the player was SENT, never from the raw narrator draft.

Before: `gateway/handler.py::_call_player_turn` ran `fold_gateway_turn` on the raw draft, BEFORE the inline-planning scrub, the knowledge wall, the presence wall and the one check
(ORW-1750). A houseguest named only in a sentence a wall cut, or in a phantom the check rewrote, was recorded as a scene participant; a turn the check paused (the narrator-away line
sent, the draft never sent) still folded the draft. That is game state from text the player never saw.
After: the fold runs last, on the delivered text (after every wall, the check and `scrub_for_platform`), as the web path banks its scene belt on the checked reply (`_oc_check` sets
`cleaned_round` to the shown text, or to "" on a pause). A paused or failed-closed turn folds nothing.

The REAL fold runs here (its deterministic floor: no utility model resolves), so the assertion is on what `recordInteraction` receives. Stubbed engine and narrator only (no model,
no key). Invented names, roles only."""
from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _FRONTEND not in sys.path:
    sys.path.insert(0, _FRONTEND)

# A closed-set phantom naming two houseguests (the one check's scene-breaker rule rewrites it), then a clean sentence naming a third.
PHANTOM = "Before the ceremony starts, Bo Lane tells everyone that Ana Reed has been voted out."
CLEAN = "Cy Moss is rinsing a mug at the sink."
REWRITE = "Cy Moss rinses a mug at the sink while the house waits for the week to start."
MESSAGE = "What is everyone saying?"  # names nobody: every participant the floor finds comes from the narration


def _board():
    return {"started": True, "phase": "premiere", "ceremony": {"hoh": None, "nominees": [], "veto": {}}, "eviction": None, "finished": False,
            "player": {"id": "p", "name": "Wren Alder", "status": "active"},
            "whereabouts": {"room": "kitchen", "present": [{"name": "Cy Moss"}]}, "timeOfDay": "evening", "beatSeq": 5,
            "house": [{"id": "a", "name": "Ana Reed", "status": "active"}, {"id": "b", "name": "Bo Lane", "status": "active"}, {"id": "c", "name": "Cy Moss", "status": "active"}]}


def _engine(board=None, polled_exc=None, state_exc=None):
    """A fake `src.orwell_engine`: every read a gateway turn, its check and its fold make, and a recording `record_interaction`."""
    eng = MagicMock()
    eng.EngineToolError = type("EngineToolError", (Exception,), {"no_game": False})
    b = board if board is not None else _board()
    eng.get_game_state = AsyncMock(side_effect=state_exc) if state_exc else AsyncMock(return_value=b)
    eng.get_game_state_polled = AsyncMock(side_effect=polled_exc) if polled_exc else AsyncMock(return_value=b)
    eng.get_moment_prompt = AsyncMock(return_value={"systemPrompt": "You are in the house."})
    eng.sealed_from_house = AsyncMock(return_value=[])
    eng.knowledge_scope_manifest = AsyncMock(return_value=[])
    # Everyone is in the room, so the fold's presence filter keeps whoever the narration names.
    eng.whereabouts = AsyncMock(return_value={"present": [{"id": h["id"]} for h in b["house"]]})
    eng.record_interaction = AsyncMock(return_value={"ok": True})
    return eng


@pytest.fixture(autouse=True)
def _check_on_and_clean(monkeypatch):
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


def _turn(eng, draft, rewrite=None, extra=()):
    """One REAL gateway turn with the REAL fold (no utility model, so its deterministic floor: participants are the houseguests the text names)."""
    import src.orwell_engine  # noqa: F401  (bind the attribute so it can be patched)
    from src import engine_read_cache
    from gateway.handler import handle_platform_turn
    ps = [patch.dict("sys.modules", {"src.orwell_engine": eng}), patch("src.orwell_engine", eng),
          patch("gateway.handler._narrate_gateway_turn", AsyncMock(return_value=draft)),
          patch("src.orwell_cast_authoring._resolve_llm_fn", AsyncMock(return_value=None)),
          patch("src.orwell_game_session.publish_game_updated", lambda *a, **k: None),
          patch.object(engine_read_cache, "peek", lambda *a, **k: None), *extra]
    if rewrite is not None:
        ps.append(patch("gateway.handler._rewrite_gateway_turn", rewrite))
    for p in ps:
        p.start()
    try:
        return asyncio.run(handle_platform_turn("telegram", "telegram:1", MESSAGE, orwell_user="u-1751"))
    finally:
        for p in reversed(ps):
            p.stop()


def _recorded_ids(eng) -> list:
    return [c.kwargs.get("with_ids") for c in eng.record_interaction.await_args_list]


# ── case A: the fold records the delivered text, not the draft ──────────────


def test_a_phantom_the_check_rewrote_is_not_recorded_the_delivered_scene_is():
    eng = _engine()
    out = _turn(eng, PHANTOM + " " + CLEAN, rewrite=AsyncMock(return_value=REWRITE))
    assert out == REWRITE
    # Only the houseguest the player was SENT: the two named only in the rewritten-away phantom are not scene participants.
    assert _recorded_ids(eng) == [["c"]]


def test_a_sentence_the_knowledge_wall_cut_is_not_recorded():
    """A houseguest who appears only in a sentence the knowledge wall strips (voicing a sealed Diary-Room secret) is not folded as a participant."""
    from routes.chat_helpers import _sealed_signatures
    sealed = "I am planning to backdoor the Head of Household"
    fact = {"content": sealed, "knownTo": [], "signatures": _sealed_signatures(sealed)}
    draft = 'Ana Reed: "Yes, I heard you were planning to backdoor the Head of Household." ' + CLEAN
    eng = _engine()
    out = _turn(eng, draft, rewrite=AsyncMock(return_value=""), extra=(
        patch("routes.chat_helpers.fetch_sealed_from_house", AsyncMock(return_value=[fact])),
        patch("routes.chat_helpers._kw_active_names", return_value=["Ana Reed", "Bo Lane", "Cy Moss"]),
        patch("routes.chat_helpers.stash_knowledge_wall_reground")))
    assert "backdoor" not in out and "Ana Reed" not in out
    assert _recorded_ids(eng) == [["c"]]


def test_the_fold_is_handed_exactly_the_delivered_text():
    seen = []

    async def fold(user, message, narration, house):
        seen.append(narration)
    eng = _engine()
    out = _turn(eng, PHANTOM + " " + CLEAN, rewrite=AsyncMock(return_value=REWRITE), extra=(patch("gateway.handler.fold_gateway_turn", fold),))
    assert seen == [out] == [REWRITE]


def test_a_clean_reply_is_folded_as_sent():
    eng = _engine()
    out = _turn(eng, CLEAN, rewrite=AsyncMock(return_value=REWRITE))
    assert out == CLEAN
    assert _recorded_ids(eng) == [["c"]]


# ── case B: a paused turn folds nothing ──────────────────────────────────────


def test_a_turn_the_check_paused_folds_nothing():
    from src.agent_loop import _NARRATOR_AWAY_LINE
    eng = _engine(polled_exc=RuntimeError("engine blip"))  # the check cannot read the board: the pause line
    out = _turn(eng, PHANTOM + " " + CLEAN, rewrite=AsyncMock(return_value=REWRITE))
    assert out == _NARRATOR_AWAY_LINE
    eng.record_interaction.assert_not_called()


def test_a_check_that_raised_folds_nothing():
    from src.agent_loop import _NARRATOR_AWAY_LINE
    eng = _engine()
    out = _turn(eng, PHANTOM + " " + CLEAN, rewrite=AsyncMock(return_value=REWRITE),
                extra=(patch("src.one_check_turn.check_turn", AsyncMock(side_effect=RuntimeError("check bug"))),))
    assert out == _NARRATOR_AWAY_LINE
    eng.record_interaction.assert_not_called()


# ── case C: a turn that fails closed folds nothing ───────────────────────────


def test_an_unreachable_engine_folds_nothing():
    eng = _engine(state_exc=ConnectionError("engine down"))
    out = _turn(eng, PHANTOM + " " + CLEAN)
    assert "unavailable" in out
    eng.record_interaction.assert_not_called()


def test_a_narration_failure_folds_nothing():
    eng = _engine()
    import src.orwell_engine  # noqa: F401
    from src import engine_read_cache
    from gateway.handler import handle_platform_turn
    ps = [patch.dict("sys.modules", {"src.orwell_engine": eng}), patch("src.orwell_engine", eng),
          patch("gateway.handler._narrate_gateway_turn", AsyncMock(side_effect=RuntimeError("model down"))),
          patch.object(engine_read_cache, "peek", lambda *a, **k: None)]
    for p in ps:
        p.start()
    try:
        out = asyncio.run(handle_platform_turn("telegram", "telegram:1", MESSAGE, orwell_user="u-1751"))
    finally:
        for p in reversed(ps):
            p.stop()
    assert "unavailable" in out
    eng.record_interaction.assert_not_called()


def test_a_reply_the_walls_emptied_folds_nothing():
    eng = _engine()
    out = _turn(eng, PHANTOM + " " + CLEAN, extra=(patch("gateway.handler.screen_knowledge_wall", AsyncMock(return_value="")),))
    assert "unavailable" in out
    eng.record_interaction.assert_not_called()
