"""ORW-1250 (step 5, R2): the FE half of the one recorder door, `recordTexture`.

Pins: the call is exactly {messageId, items}; the hook is a strict no-op when the setting is off, with no message id, or with nothing extracted;
a failing model or engine is silent; the belt is counted only when the engine accepted an item; the message id the engine heard reaches the hook
(client id and the srv-<uuid> case); the hook is registered in BOTH the parallel and serial post-turn branches, inside the OOC / non-diegetic guard.
"""
import asyncio
import re
from pathlib import Path

import pytest

from src import orwell_engine as oe
from src import orwell_texture as tx

NARR = "In the kitchen the first speaker said they would back the player at the next vote, and a chipped mug sat on the ledge by the sink."
PRESENT = [{"id": "npc:a", "name": "Role A"}]
REPLY = ('{"entries":[{"text":"they would back the player at the next vote","speaker":"npc:a","addressedTo":["player"],"kind":"promise"}],'
         '"features":["a chipped mug on the ledge"]}')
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


def test_capture_builds_both_item_types_and_counts_accepted_rows():
    sent = []

    async def llm(_m):
        return REPLY

    async def write(mid, items):
        sent.append((mid, items))
        return {"accepted": True, "results": [{"type": "ledger", "accepted": True}, {"type": "roomCanon", "accepted": False, "reason": "lexicon"}]}

    n = run(tx.capture_texture(NARR, "m1", PRESENT, [], "kitchen", llm, write))
    assert n == 1
    assert len(sent) == 1 and sent[0][0] == "m1"
    types = [i["type"] for i in sent[0][1]]
    assert types == ["ledger", "roomCanon"]
    assert sent[0][1][0]["entry"]["speaker"] == "npc:a" and sent[0][1][1]["entry"] == {"roomId": "kitchen", "feature": "a chipped mug on the ledge"}


def test_capture_no_items_no_id_or_short_narration_writes_nothing():
    calls = []

    async def llm(_m):
        calls.append(1)
        return '{"entries":[],"features":[]}'

    async def write(mid, items):
        raise AssertionError("must not write")

    assert run(tx.capture_texture(NARR, "m1", PRESENT, [], "kitchen", llm, write)) == 0
    assert run(tx.capture_texture(NARR, "", PRESENT, [], "kitchen", llm, write)) == 0
    assert run(tx.capture_texture("short", "m1", PRESENT, [], "kitchen", llm, write)) == 0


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

    assert run(tx.capture_texture(NARR, "m1", PRESENT, [], "kitchen", boom, write)) == 0
    assert run(tx.capture_texture(NARR, "m1", PRESENT, [], "kitchen", llm, bad_write)) == 0
    assert run(tx.capture_texture(NARR, "m1", PRESENT, [], "kitchen", llm, write_none)) == 0


def _wire(monkeypatch, *, setting, brief=True, msg_id="m1", engine_reply=None):
    monkeypatch.setattr("src.settings.record_texture_enabled", lambda: setting)
    monkeypatch.setattr("src.orwell_show_brief.show_brief_enabled", lambda: brief)
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "")
    oe._NOTED_MESSAGE_ID.clear()
    if msg_id:
        oe.stash_noted_message_id("u", msg_id)
    calls = {"llm": 0, "record": [], "temps": []}

    async def wa(user=None, **kw):
        return {"room": "kitchen", "present": PRESENT, "nearby": []}

    async def rec(mid, items, user=None):
        calls["record"].append((mid, items, user))
        return engine_reply if engine_reply is not None else {"accepted": True, "results": [{"type": "ledger", "accepted": True}]}

    async def llm_call_async(**kw):
        calls["llm"] += 1
        calls["temps"].append(kw.get("temperature"))
        return REPLY

    monkeypatch.setattr(oe, "whereabouts", wa)
    monkeypatch.setattr(oe, "record_texture", rec)
    monkeypatch.setattr("src.llm_core.llm_call_async", llm_call_async)
    belts = []
    monkeypatch.setattr("src.orwell_sync_ledger.note_belt", lambda user, name, *a, **k: belts.append((user, name)))
    return calls, belts


def test_hook_is_a_strict_noop_when_the_setting_is_off(monkeypatch):
    calls, belts = _wire(monkeypatch, setting=False)
    assert run(tx.after_turn(NARR, "u", "http://x", "m", {})) == 0
    assert {k: calls[k] for k in ("llm", "record")} == {"llm": 0, "record": []} and belts == []


def test_hook_is_a_noop_when_the_show_brief_is_off(monkeypatch):
    calls, belts = _wire(monkeypatch, setting=True, brief=False)
    assert run(tx.after_turn(NARR, "u", "http://x", "m", {})) == 0
    assert {k: calls[k] for k in ("llm", "record")} == {"llm": 0, "record": []} and belts == []


def test_hook_skips_when_no_message_id_was_stashed(monkeypatch):
    calls, belts = _wire(monkeypatch, setting=True, msg_id=None)
    assert run(tx.after_turn(NARR, "u", "http://x", "m", {})) == 0
    assert {k: calls[k] for k in ("llm", "record")} == {"llm": 0, "record": []} and belts == []


@pytest.mark.parametrize("mid", ["client-msg-1", "srv-0123456789abcdef0123456789abcdef"])
def test_the_stashed_message_id_reaches_the_engine_call_and_the_belt_fires(monkeypatch, mid):
    calls, belts = _wire(monkeypatch, setting=True, msg_id=mid)
    assert run(tx.after_turn(NARR, "u", "http://x", "m", {})) == 1
    assert calls["llm"] == 1 and len(calls["record"]) == 1
    assert calls["temps"] == [0]  # TC-5.8 criterion 1 (this hook): ONE recorder call per shown reply, at temperature 0
    assert calls["record"][0][0] == mid and calls["record"][0][2] == "u"
    assert belts == [("u", "record-texture")]


def test_belt_is_not_counted_when_the_engine_accepted_nothing(monkeypatch):
    refused = {"accepted": True, "results": [{"type": "ledger", "accepted": False, "reason": "x"}]}
    for reply in (refused, {"accepted": False, "reason": "disabled"}, {"accepted": True, "repeated": True}, None):
        calls, belts = _wire(monkeypatch, setting=True, engine_reply=reply or {})
        assert run(tx.after_turn(NARR, "u", "http://x", "m", {})) == 0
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


def test_setting_is_off_by_default_and_forced_off_by_the_diagnostic_profile(monkeypatch):
    from src.settings import record_texture_enabled
    monkeypatch.delenv("ORWELL_RECORD_TEXTURE", raising=False)
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    assert record_texture_enabled() is False
    monkeypatch.setenv("ORWELL_RECORD_TEXTURE", "1")
    assert record_texture_enabled() is True
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert record_texture_enabled() is False


def test_hook_is_registered_in_both_post_turn_branches_inside_the_ooc_guard():
    src = (SRC / "agent_loop.py").read_text()
    guard = src.index("_is_ooc_aside_text(_extract_last_user_message(messages))")
    block = src[guard:guard + 2200]
    assert "asyncio.ensure_future(_record_texture_after_turn())" in block  # the parallel branch
    assert "await _record_texture_after_turn()" in block  # the serial branch
    assert "failsoft-ok: record-texture-hook" in src
    # the older belts are untouched in both branches
    for name in ("_room_canon_after_turn", "_open_ledger_after_turn"):
        assert f"asyncio.ensure_future({name}())" in block and f"await {name}()" in block
