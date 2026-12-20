"""ORW-1754 - a held house-entry gate re-asks a straggler on a short bounded cadence, not the 10-minute roster-poll debounce.

One dossier fails the lint twice then passes: the gate opens within a minute (fake clock, no real waiting). Strict policy intact: the bound
ends in a loud held gate, never a floor start. Roles and synthetic ids only.
"""
import asyncio
import pytest
from src import orwell_cast_authoring as ca


@pytest.fixture(autouse=True)
def _clean():
    ca._GATE_STRAGGLER.clear()
    ca._LAST_AUTHORING_BACKFILL_AT.clear()
    yield
    ca._GATE_STRAGGLER.clear()
    ca._LAST_AUTHORING_BACKFILL_AT.clear()


def _clock(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(ca.time, "time", lambda: t[0])
    return t


def _record_kicks(monkeypatch):
    kicks = []
    monkeypatch.setattr(ca, "kickoff_authoring_backfill", lambda ids, owner, force=False: kicks.append((list(ids), force)) or True)
    return kicks


def test_a_held_gate_retries_inside_the_debounce_window(monkeypatch):
    t, kicks = _clock(monkeypatch), _record_kicks(monkeypatch)
    ca._LAST_AUTHORING_BACKFILL_AT["u"] = t[0]  # the initial pass just stamped the 10-minute debounce
    assert ca._gate_straggler_kick("u", ["npc:6"]) is True
    assert kicks == [(["npc:6"], True)]  # forced past the debounce
    assert ca._gate_straggler_kick("u", ["npc:6"]) is False  # the short cadence still holds
    t[0] += ca._GATE_STRAGGLER_RETRY_S + 1
    assert ca._gate_straggler_kick("u", ["npc:6"]) is True
    assert len(kicks) == 2


def test_fails_twice_then_passes_gate_opens_within_a_minute(monkeypatch):
    t, kicks = _clock(monkeypatch), _record_kicks(monkeypatch)
    monkeypatch.setattr(ca, "_GATE_STRAGGLER_RETRY_S", 10.0)
    authored = {"n": 0}

    async def comp(owner):
        done = authored["n"] >= 3  # the third gate retry passes the lint
        return {"authored": 15 if done else 14, "total": 15, "missing": 0 if done else 1}

    async def kick_stragglers(owner):
        if ca._gate_straggler_kick(owner, ["npc:6"]):
            authored["n"] += 1
    monkeypatch.setattr(ca, "authoring_completeness_for", comp)
    monkeypatch.setattr(ca, "_kick_backfill_for_stragglers", kick_stragglers)

    async def fake_sleep(s):
        t[0] += s
    monkeypatch.setattr(ca.asyncio, "sleep", fake_sleep)
    start = t[0]
    out = asyncio.run(ca.await_house_ready("u", timeout=300, poll_interval=2.0))
    assert out["ready"] is True
    assert t[0] - start < 60


def test_exhausted_retries_hold_loudly_and_never_start_on_the_floor(monkeypatch):
    t, kicks = _clock(monkeypatch), _record_kicks(monkeypatch)
    ca._LAST_AUTHORING_FAULT[("u", "npc:6")] = "identity-incoherence:biography"
    for _ in range(ca._GATE_STRAGGLER_MAX_ATTEMPTS + 3):
        ca._gate_straggler_kick("u", ["npc:6"])
        t[0] += ca._GATE_STRAGGLER_RETRY_S + 1
    assert len(kicks) == ca._GATE_STRAGGLER_MAX_ATTEMPTS
    assert ca._GATE_STRAGGLER["u"]["told"] is True


def test_clearing_the_gate_resets_the_retry_state(monkeypatch):
    _clock(monkeypatch), _record_kicks(monkeypatch)
    ca._gate_straggler_kick("u", ["npc:6"])
    ca.clear_house_entry_gate_block("u")
    assert "u" not in ca._GATE_STRAGGLER
