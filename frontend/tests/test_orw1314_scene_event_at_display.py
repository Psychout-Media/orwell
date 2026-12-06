"""ORW-1314 (TC-5.4): a social scene is recorded as an engine event when shown (no fold); the staged fold settles onto that event later. Fakes only; roles only."""
import asyncio
import importlib

import pytest

al = importlib.import_module("src.agent_loop")
fl = importlib.import_module("src.fold_ledger")
oe = importlib.import_module("src.orwell_engine")


class Rec:
    def __init__(self, result=None, boom=False):
        self.calls, self.result, self.boom = [], result if result is not None else {"eventId": "evt:mcp:7"}, boom

    async def __call__(self, content, **kw):
        if self.boom:
            raise RuntimeError("engine down")
        self.calls.append((content, kw))
        return self.result


def run(coro):
    return asyncio.run(coro)


def test_event_recorded_at_display_has_no_fold_and_returns_its_id(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    rec = Rec()
    monkeypatch.setattr(oe, "record_interaction", rec)
    eid = run(al._record_scene_event_at_display("u", "a joke that landed", ["npc:1"], None, "k1"))
    assert eid == "evt:mcp:7"
    content, kw = rec.calls[0]
    assert "kind" not in kw and "consequence" not in kw, "nothing folds at display"
    assert kw["idempotency_key"] == "k1:event", "its own key: never the fold's"


def test_world_first_off_or_an_engine_error_leaves_todays_path(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")
    rec = Rec()
    monkeypatch.setattr(oe, "record_interaction", rec)
    assert run(al._record_scene_event_at_display("u", "x", ["npc:1"], None, "k")) is None and not rec.calls
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setattr(oe, "record_interaction", Rec(boom=True))
    assert run(al._record_scene_event_at_display("u", "x", ["npc:1"], None, "k")) is None
    monkeypatch.setattr(oe, "record_interaction", Rec(result={"error": "no"}))
    assert run(al._record_scene_event_at_display("u", "x", ["npc:1"], None, "k")) is None


def test_the_staged_fold_carries_the_display_event_id():
    e = fl._make_entry(content="c", with_ids=["npc:1"], kind="bonding", consequence=None, felt_minutes=None, idempotency_key="k", fold_onto="evt:mcp:7")
    assert e["fold_onto"] == "evt:mcp:7"
    assert fl._make_entry(content="c", with_ids=[], kind="bonding", consequence=None, felt_minutes=None, idempotency_key="k")["fold_onto"] is None


def test_the_wrapper_sends_foldOnto_only_when_given(monkeypatch):
    sent = []

    async def fake_call(tool, args, **kw):
        sent.append(args)
        return {"eventId": "e"}

    for name in ("_call_tool", "call_tool", "_call"):
        if hasattr(oe, name):
            monkeypatch.setattr(oe, name, fake_call)
            break
    else:
        pytest.skip("no call seam to fake")
    run(oe.record_interaction("c", with_ids=["npc:1"], kind="bonding", fold_onto="evt:mcp:7", user="u"))
    run(oe.record_interaction("c", with_ids=["npc:1"], kind="bonding", user="u"))
    assert sent and sent[0].get("foldOnto") == "evt:mcp:7" and "foldOnto" not in sent[-1]
