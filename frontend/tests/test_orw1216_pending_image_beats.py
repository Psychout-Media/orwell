"""ORW-1216 — a shown-beat the engine's per-turn image budget refuses is PENDING, not lost.

Roles only. In production 24 portrait beats were refused in 9 minutes after a second cast: the front end fired every beat of a 15-houseguest burst
into the engine's per-turn cap (3) and each refusal was a portrait whose player-witnessed beat was never recorded. Now the first refusal parks that
beat and the rest of the burst (the cap holds for the rest of the turn, so firing on would only be refused again), and the reconcile sweep drains
at most the per-turn cap per pass. A fake engine here enforces the cap exactly as `recordImageBeat` does and resets it per "turn".
"""

import asyncio
import importlib

import pytest

orwell_portraits = importlib.import_module("src.orwell_portraits")
orwell_engine = importlib.import_module("src.orwell_engine")
log_rings = importlib.import_module("src.log_rings")

CAP = 3


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture
def engine(monkeypatch):
    state = {"turn_count": 0, "recorded": [], "refusals": 0}
    soft = []

    async def fake_record_image_beat(hid, ref, user=None):
        if state["turn_count"] >= CAP:
            state["refusals"] += 1
            raise RuntimeError(f"image budget exhausted for this turn (max {CAP} generations)")
        state["turn_count"] += 1
        state["recorded"].append(str(hid))
        return {"eventId": f"evt:{hid}"}

    def fake_soft_failure(anomaly_class, exc, *, corrected=None, **ctx):
        soft.append((str(anomaly_class), corrected))

    monkeypatch.setattr(orwell_engine, "record_image_beat", fake_record_image_beat)
    monkeypatch.setattr(log_rings, "record_soft_failure", fake_soft_failure)
    monkeypatch.setattr(orwell_portraits, "IMAGE_BEAT_SPACING_S", 0)
    orwell_portraits._PENDING_BEATS.clear()
    yield state, soft
    orwell_portraits._PENDING_BEATS.clear()


def _burst(n):
    return [(f"npc:{i}", f"/api/orwell/portrait/npc_{i}") for i in range(1, n + 1)]


def test_a_cast_of_fifteen_is_all_recorded_over_the_following_turns_with_one_refusal_per_pass(engine):
    state, soft = engine
    cast = _burst(15)
    _run(orwell_portraits._record_image_beats(cast, "u"))
    # the first pass: the cap's worth recorded, ONE refusal, the rest parked (not fired into the cap)
    assert len(state["recorded"]) == CAP
    assert state["refusals"] == 1
    assert orwell_portraits.pending_image_beats("u") == [h for h, _ in cast[CAP:]]
    # later turns: each sweep drains at most the cap; nothing is refused once the turn's budget is fresh
    for _ in range(10):
        if not orwell_portraits.pending_image_beats("u"):
            break
        state["turn_count"] = 0  # a new turn: the engine's per-turn tally resets
        _run(orwell_portraits.drain_pending_image_beats("u"))
    assert sorted(state["recorded"]) == sorted(h for h, _ in cast)  # all 15 recorded
    assert len(state["recorded"]) == len(set(state["recorded"]))    # each exactly once
    assert state["refusals"] == 1                                    # no further refusal after the first
    assert orwell_portraits.pending_image_beats("u") == []


def test_a_drain_in_the_same_turn_costs_one_refusal_and_loses_nothing(engine):
    state, soft = engine
    cast = _burst(6)
    _run(orwell_portraits._record_image_beats(cast, "u"))        # 3 recorded, the 4th refused, 3 parked
    before = list(orwell_portraits.pending_image_beats("u"))
    _run(orwell_portraits.drain_pending_image_beats("u"))        # same turn: refused again
    assert orwell_portraits.pending_image_beats("u") == before    # same beats, same order
    assert state["refusals"] == 2


def test_a_budget_refusal_is_logged_as_pending_not_skipped(engine):
    state, soft = engine
    _run(orwell_portraits._record_image_beats(_burst(5), "u"))
    assert soft == [("portraits:image-budget-refused", "portrait-shown-beat-pending")]


def test_a_new_season_drops_the_parked_beats(engine, tmp_path, monkeypatch):
    state, soft = engine
    _run(orwell_portraits._record_image_beats(_burst(5), "u"))
    assert orwell_portraits.pending_image_beats("u")
    orwell_portraits.scrub_user("u")
    assert orwell_portraits.pending_image_beats("u") == []
