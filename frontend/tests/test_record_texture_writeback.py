"""ORW-1250 / ORW-1317: the FE half of the engine's `recordTexture` door (the houseguests' own habits, one section of the turn's one recorder call).

Pins: the call is exactly {messageId, items}; no message id, nothing extracted or an unfit entry writes nothing; a failing model or engine is silent; the belt is counted only when the engine
accepted an item; the message id the engine heard reaches the hook; the switch is ON by default.
"""
import asyncio
import json
import re
from pathlib import Path

import pytest

from src import orwell_engine as oe
from src import orwell_texture as tx

NARR = "In the kitchen the first speaker hummed while stirring and, as always, salted their coffee, and a chipped mug sat on the ledge by the sink."
PRESENT = [{"id": "npc:a", "name": "Role A"}]
ENTRY = {"npcId": "npc:a", "category": "habit", "text": "salted their coffee as always"}
REPLY = json.dumps({"ownLife": [ENTRY]})
SRC = Path(__file__).resolve().parent.parent / "src"


def run(coro):
    return asyncio.run(coro)


def test_sends_exactly_message_id_and_items_through_the_engine_wrapper(monkeypatch):
    seen = {}

    async def fake_call(name, args, user=None, **kw):
        seen["name"], seen["args"], seen["user"] = name, args, user
        return {"accepted": True}

    monkeypatch.setattr(oe, "_call", fake_call)
    items = [{"type": "roomCanon", "entry": {"roomId": "kitchen", "feature": "a mug"}}]
    run(oe.record_texture("m1", items, user="u"))
    assert seen == {"name": "recordTexture", "args": {"messageId": "m1", "items": items}, "user": "u"}
    assert set(seen["args"]) == {"messageId", "items"}


def test_capture_sends_own_life_items_and_counts_accepted_rows():
    sent = []

    async def llm(_m):
        return REPLY

    async def write(mid, items):
        sent.append((mid, items))
        return {"accepted": True, "results": [{"type": "ownLife", "accepted": True}]}

    assert run(tx.capture_own_life(NARR, "m1", PRESENT, llm, write)) == 1
    assert sent == [("m1", [{"type": "ownLife", "entry": ENTRY}])]


@pytest.mark.parametrize("entry", [
    {**ENTRY, "npcId": "npc:z"},                                   # not in the room
    {**ENTRY, "category": "alliance"},                             # not a habit
    {**ENTRY, "text": "secretly married with three children"},     # not the narration's words
    {**ENTRY, "text": "salted " * 30},                             # too long
])
def test_capture_drops_unfit_entries(entry):
    assert tx.clean_own_life(json.dumps({"ownLife": [entry]}), {"npc:a"}, NARR) == []


def test_capture_no_items_no_id_or_short_narration_writes_nothing():
    async def llm(_m):
        return '{"ownLife":[]}'

    async def write(mid, items):
        raise AssertionError("must not write")

    assert run(tx.capture_own_life(NARR, "m1", PRESENT, llm, write)) == 0
    assert run(tx.capture_own_life(NARR, "", PRESENT, llm, write)) == 0
    assert run(tx.capture_own_life("short", "m1", PRESENT, llm, write)) == 0


def test_capture_is_fail_soft_on_model_and_engine_errors():
    async def boom(_m):
        raise RuntimeError("model down")

    async def llm(_m):
        return REPLY

    async def bad_write(mid, items):
        raise RuntimeError("engine down")

    async def write_none(mid, items):
        return None

    async def write(mid, items):
        raise AssertionError("must not write")

    assert run(tx.capture_own_life(NARR, "m1", PRESENT, boom, write)) == 0
    assert run(tx.capture_own_life(NARR, "m1", PRESENT, llm, bad_write)) == 0
    assert run(tx.capture_own_life(NARR, "m1", PRESENT, llm, write_none)) == 0


def _wire(monkeypatch, *, msg_id="m1", engine_reply=None):
    oe._NOTED_MESSAGE_ID.clear()
    if msg_id:
        oe.stash_noted_message_id("u", msg_id)
    calls = {"llm": 0, "record": []}

    async def wa(user=None, **kw):
        return {"room": "kitchen", "present": PRESENT, "nearby": []}

    async def rec(mid, items, user=None):
        calls["record"].append((mid, items, user))
        return engine_reply if engine_reply is not None else {"accepted": True, "results": [{"type": "ownLife", "accepted": True}]}

    async def llm(_messages):
        calls["llm"] += 1
        return REPLY

    monkeypatch.setattr(oe, "whereabouts", wa)
    monkeypatch.setattr(oe, "record_texture", rec)
    belts = []
    monkeypatch.setattr("src.orwell_sync_ledger.note_belt", lambda user, name, *a, **k: belts.append((user, name)))
    return calls, belts, llm


def test_hook_skips_when_no_message_id_was_stashed(monkeypatch):
    calls, belts, llm = _wire(monkeypatch, msg_id=None)
    assert run(tx.after_turn(NARR, "u", llm)) == 0
    assert calls == {"llm": 0, "record": []} and belts == []


@pytest.mark.parametrize("mid", ["client-msg-1", "srv-0123456789abcdef0123456789abcdef"])
def test_the_stashed_message_id_reaches_the_engine_call_and_the_belt_fires(monkeypatch, mid):
    calls, belts, llm = _wire(monkeypatch, msg_id=mid)
    assert run(tx.after_turn(NARR, "u", llm)) == 1
    assert calls["llm"] == 1 and len(calls["record"]) == 1
    assert calls["record"][0][0] == mid and calls["record"][0][2] == "u"
    assert belts == [("u", "record-texture")]


def test_belt_is_not_counted_when_the_engine_accepted_nothing(monkeypatch):
    refused = {"accepted": True, "results": [{"type": "ownLife", "accepted": False, "reason": "x"}]}
    for reply in (refused, {"accepted": False, "reason": "disabled"}, {"accepted": True, "repeated": True}, {}):
        calls, belts, llm = _wire(monkeypatch, engine_reply=reply)
        assert run(tx.after_turn(NARR, "u", llm)) == 0
        assert len(calls["record"]) == 1 and belts == []


def test_note_player_message_stashes_the_id(monkeypatch):
    src = (Path(__file__).resolve().parent.parent / "routes" / "chat_helpers.py").read_text()
    m = re.search(r'_mid = client_msg_id or f"srv-\{uuid\.uuid4\(\)\.hex\}"\n(.*?)\n', src)
    assert m and "orwell_engine.stash_noted_message_id(user, _mid)" in m.group(1)
    oe._NOTED_MESSAGE_ID.clear()
    oe.stash_noted_message_id("u", None)
    assert oe.noted_message_id("u") is None
    oe.stash_noted_message_id("u", "srv-abc")
    assert oe.noted_message_id("u") == "srv-abc" and oe.noted_message_id("other") is None


def test_setting_is_on_by_default_and_can_be_switched_off(monkeypatch):
    from src.settings import record_texture_enabled
    monkeypatch.delenv("ORWELL_RECORD_TEXTURE", raising=False)
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    assert record_texture_enabled() is True
    monkeypatch.setenv("ORWELL_RECORD_TEXTURE", "0")
    assert record_texture_enabled() is False
    monkeypatch.delenv("ORWELL_RECORD_TEXTURE")
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert record_texture_enabled() is False


def test_hook_is_registered_in_both_post_turn_branches_inside_the_ooc_guard():
    src = (SRC / "agent_loop.py").read_text()
    guard = src.index("_is_ooc_aside_text(_extract_last_user_message(messages))")
    block = src[guard:guard + 4200]
    assert "asyncio.ensure_future(_record_texture_after_turn())" in block  # the parallel branch
    assert "await _record_texture_after_turn()" in block  # the serial branch
    assert "failsoft-ok: record-texture-hook" in src
    # the captures whose requests the one call carries run in both branches
    for name in ("_room_canon_after_turn", "_open_ledger_after_turn"):
        assert f"asyncio.ensure_future({name}())" in block and f"await {name}()" in block
