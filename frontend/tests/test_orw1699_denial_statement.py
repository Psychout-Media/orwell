"""ORW-1699: the engine wrapper forwards the player's DENIAL (`{to, denies: true, kind?}`) on the statement door, and only that well-formed shape. The reading that produces it is the next PR (ORW-1699 part 2). Roles only."""
import asyncio
import importlib

oe = importlib.import_module("src.orwell_engine")


def test_wrapper_forwards_only_the_well_formed_denial(monkeypatch):
    seen = []

    async def fake_call(name, args=None, user=None, timeout=None):
        seen.append(args)
        return {"eventId": "e"}

    monkeypatch.setattr(oe, "_call", fake_call)
    run = lambda st: asyncio.run(oe.record_interaction("c", with_ids=["npc:1"], statement=st))
    run({"to": "npc:1", "denies": True, "kind": "lying-about", "claimId": "claim:1"}); run({"to": "npc:1", "denies": True}); run({"to": "", "denies": True}); run({"denies": True})
    assert seen[0]["statement"] == {"to": "npc:1", "denies": True, "kind": "lying-about"}
    assert seen[1]["statement"] == {"to": "npc:1", "denies": True}
    assert all("statement" not in s for s in seen[2:])
