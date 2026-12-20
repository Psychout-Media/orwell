"""ORW-1224 (PROD, 12-01): the last casting answer took 20-29 s because (1) the cast identity was seeded twice and (2) the inline house-ready grace was spent when authoring had only just started.

Same setup as the ORW-971 gate-ON season start (real `do_create_character`, real gate, a fake engine and model; no author warm ran during the interview, so the no-prewarm fallback runs).
Pinned: (1) when the ORW-480 belt already seeded this cast's identity, the fallback goes straight to authoring and does not seed again (the second seed ran on the engine's arrival-filtered view and re-dealt the
unarrived houseguests' heritage and age); a cast not yet seeded is still seeded exactly once. (2) with no author warm, the holding card returns at once instead of waiting the inline grace. Roles only."""
import asyncio
import importlib
import time

import pytest

from test_orw971_gate_on_season_start import eng, _start  # noqa: F401  (fixtures)

ti = importlib.import_module("src.tool_implementations")
ca = importlib.import_module("src.orwell_cast_authoring")
cid = importlib.import_module("src.orwell_cast_identity")


def _count(monkeypatch):
    calls = {"identity": 0, "authoring": 0}

    def kick_identity(cast, owner=None, then=None, seed=None, **k):
        calls["identity"] += 1
        if then:
            then()
    monkeypatch.setattr(cid, "kickoff_identity", kick_identity)
    monkeypatch.setattr(ca, "kickoff_authoring", lambda *a, **k: calls.__setitem__("authoring", calls["authoring"] + 1))
    return calls


def test_an_identity_the_belt_already_seeded_is_not_seeded_again(eng, run, monkeypatch):
    calls = _count(monkeypatch)
    monkeypatch.setattr(cid, "applied_for", lambda owner, seed: True)
    run(_start())
    assert calls["identity"] == 0, "the fallback seeded a cast whose identity was already applied"
    assert calls["authoring"] == 1, "authoring still starts, once"


def test_a_cast_not_yet_seeded_is_seeded_once(eng, run, monkeypatch):
    calls = _count(monkeypatch)
    monkeypatch.setattr(cid, "applied_for", lambda owner, seed: False)
    run(_start())
    assert calls["identity"] == 1


def test_with_no_author_warm_the_holding_card_does_not_wait_the_inline_grace(eng, run, monkeypatch):
    """ORW-1729: measured by what the turn ASKS to wait (the budget handed to the in-turn readiness poll), not by wall seconds: a loaded machine made the whole turn take longer than a fixed bound without any wait at all."""
    _count(monkeypatch)
    monkeypatch.setattr(cid, "applied_for", lambda owner, seed: False)
    monkeypatch.setattr(ca, "_HOUSE_READY_INLINE_S", 4.0)
    asked = []  # asked[0] is the in-turn poll; later entries belong to the background gate-clear watch
    real_wait = ca.await_house_ready

    async def spy_wait(owner, *a, **k):
        asked.append(k.get("timeout"))
        return await real_wait(owner, *a, **k)

    monkeypatch.setattr(ca, "await_house_ready", spy_wait)
    first = run(_start())
    assert first["started"] is False and first["castingHouse"]["state"] == "authoring"
    assert asked and asked[0] == 0.0, f"the turn asked its inline readiness poll to wait {asked[:1]} for an inline grace that cannot be met"


def test_identity_and_authoring_get_the_whole_cast_not_the_arrived_view(eng, run, monkeypatch):
    """ORW-1224 part 3: the create result's house is arrival-filtered (11 of 15); the fallback seeds identity and kicks authoring over the full 15 from the pipeline read."""
    oe = importlib.import_module("src.orwell_engine")
    seen = {}

    async def create(*a, **k):
        return {"started": True, "house": [{"id": f"npc:{i}", "name": f"Houseguest {i}"} for i in range(1, 12)]}
    monkeypatch.setattr(oe, "create_character", create)
    monkeypatch.setattr(cid, "applied_for", lambda owner, seed: False)
    monkeypatch.setattr(cid, "kickoff_identity", lambda cast, owner=None, then=None, seed=None, **k: (seen.__setitem__("identity", len(cast)), then and then()))
    monkeypatch.setattr(ca, "kickoff_authoring", lambda cast, *a, **k: seen.__setitem__("authoring", len(cast)))
    run(_start())
    assert seen.get("identity") == 15 and seen.get("authoring") == 15, seen
