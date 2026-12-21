"""ORW-1777 (L4 12-21, for ORW-1491): a chat turn sent while a player decision card is open reaches the storyteller without the tools the reading
owns, and keeps the card's own decision, the competition run and the scene record. The ORW-1491 unit tests set the framing key by hand; this one
plays to an open card on the real engine and sends the turn through the real FE route (the scripted stub as the model). Its first run found the
ORW-1128 act-first restore putting moveTo back on such a turn. Roles only."""
from __future__ import annotations

import json

import pytest

from test_m0_3_midgen_join import STUB, _post_form
from test_orw1290_reading_real_loop import _ENGINE_HAS_SETTLE, _engine, _new_game, stack_rd  # noqa: F401 (the module-scoped stack, reading on)
from _ws_turn_driver import ws_turn

pytestmark = [pytest.mark.browser, pytest.mark.skipif(not _ENGINE_HAS_SETTLE, reason="needs the world-first engine (settleWorld)")]


def _open_card(stack):
    """Advance until the engine holds a decision for the player; return its kind."""
    last = None
    for i in range(400):
        st = _engine(stack, "gameStatus")
        p = st.get("pending")
        if isinstance(p, dict) and p.get("kind"):
            return p["kind"]
        if st.get("phase") == "premiere":   # the premiere waits until the player has met everyone (#380): meet them, as play does
            for h in (st.get("awake") or []) + (st.get("asleep") or []):
                _engine(stack, "markHouseguestMet", {"id": h["id"]})
        _engine(stack, "noteMessage", {"messageId": f"rd1777-wait-{i}"})  # ORW-1524: the house moves on game time, which messages spend
        last = _engine(stack, "advanceGame")
    raise AssertionError(f"the season never put a decision to the player: {json.dumps(st)[:600]} / {json.dumps(last)[:600]}")


def _names(q):
    return {(t.get("function") or {}).get("name") for t in q.get("tools") or []}


def test_a_turn_beside_an_open_card_sends_the_storyteller_without_the_reading_owned_tools(stack_rd):
    from src.agent_tools import NARRATOR_READING_OWNED_TOOLS
    _new_game(stack_rd)
    sid = _post_form(stack_rd["fe"], "/api/session", {"name": "rd1777", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack_rd["endpoint_id"]}, headers=stack_rd["auth"]).get("id")
    assert sid
    kind = _open_card(stack_rd)
    said = "Just thinking it over for a second."
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()
    STUB.script.append({"deltas": ["You turn it over in your head."], "delay": 0, "match": said})
    before = len(STUB.requests)
    res = ws_turn(stack_rd["fe"], sid, said, timeout=120, client_msg_id="rd1777-0", headers=stack_rd["auth"])
    assert res["done"], res
    turn = [q for q in STUB.requests[before:] if q.get("stream") and q.get("tools") and said in json.dumps(q.get("messages") or [], ensure_ascii=False)
            and "readPlayerMessage" not in _names(q)]
    assert turn, f"no storyteller request for the turn (card {kind})"
    offered = _names(turn[0])
    kept = {"submitDecision", "runCompetition", "recordInteraction"}
    assert kept <= offered, f"card {kind}: the card turn lost {sorted(kept - offered)}"
    dropped = (NARRATOR_READING_OWNED_TOOLS - kept) & offered
    assert not dropped, f"card {kind}: the storyteller was still offered the reading-owned {sorted(dropped)}"
    assert _engine(stack_rd, "gameStatus").get("pending"), "a chat line beside the card must not resolve it"
