"""ORW-1241 (D10): a replay harness for the pure deciding code that changed in the 2026-12 audit.

Each fixture in fixtures/replay_turns.json is an invented turn (an invented sentence, an invented engine summary) shaped like a real failure:
an idiom that tripped a guard, or a true claim that must still trip. The test feeds the input through the real deciding function and compares
the verdict with the one the fixture pins. A guard or rule change then shows up as a failing fixture with its card number and reason.

A fixture with `"xfail": "<card>"` pins the verdict we WANT where current main still gets it wrong (a harmless sentence a guard deletes).
The xfail is not strict, so a guard fix in another pull request is never blocked by this file: when a fix lands the fixture reports XPASS, which is the signal to delete its `xfail` line.
Roles and invented names only; no model, no network, no engine.
"""
import asyncio
import importlib
import json
import pathlib

import pytest

FIXTURES = json.loads((pathlib.Path(__file__).parent / "fixtures" / "replay_turns.json").read_text())

ch = importlib.import_module("routes.chat_helpers")
ov = importlib.import_module("src.overseer")
af = importlib.import_module("src.act_first")
zc = importlib.import_module("src.zero_clocks")
al = importlib.import_module("src.agent_loop")
oe = importlib.import_module("src.orwell_engine")


def _overseer(inp, monkeypatch):
    v = ov.DeterministicOverseer().assess(ov.Signals(**inp))
    return None if v is None else {"lever": v.lever, "kind": v.kind}


def _clock_misstated(inp, monkeypatch):
    return ch._clock_misstated(inp["text"], {"clockLabel": inp["clockLabel"]}) is not None


def _zero_clock(inp, monkeypatch):
    return zc.sentence_states_zero_clock_time_raw(inp["text"])


def _empty_room(inp, monkeypatch):
    return sorted(r for c in ch._empty_room_claims(inp["text"]) for r in c.rooms)


def _vote_pattern(inp, monkeypatch):
    return ch._committed_claim(ch._CLAIM_EVICT_RESULT_RE, inp["text"]) or ch._committed_claim(ch._CLAIM_TALLY_RE, inp["text"])


def _headcount(inp, monkeypatch):
    ent = ch._headcount_entrance({"entrance": inp["entrance"]}) if inp["entrance"] else None
    return ch._headcount_mismatch(inp["text"], ent) is not None


def _gender_heal(inp, monkeypatch):
    cleared = []
    player = {"genderPresentation": inp["saved"]} if inp["saved"] else {}

    async def _state(user=None):
        return {"started": inp["started"], "player": player}

    async def _update(fields, user=None):
        cleared.append(fields)

    monkeypatch.setattr(oe, "get_game_state", _state)
    monkeypatch.setattr(oe, "update_casting", _update)
    monkeypatch.setattr(al, "_GENDER_HEAL_DONE", set())
    done = asyncio.run(al._heal_unstated_player_gender("replay-owner", inp["own_words"], whole_season=inp["whole_season"]))
    assert done == bool(cleared), "the return value and the engine write disagree"
    return done


def _accept(inp, monkeypatch):
    ctx = {"roster": {"npc:k": "Kai Role", "npc:v": "Valerie Role"}, "present": ["npc:k", "npc:v"], "here": "kitchen", "room_names": {},
           "hoh_id": "npc:k", "open_ask": None, "reply_lines": [], "invite": inp["invite"]}
    return af.accept_intent(inp["text"], ctx) is not None


DECIDERS = {"overseer": _overseer, "clock_misstated": _clock_misstated, "zero_clock": _zero_clock, "empty_room": _empty_room,
            "vote_pattern": _vote_pattern, "headcount": _headcount, "gender_heal": _gender_heal, "accept": _accept}


def _params():
    for fx in FIXTURES:
        marks = [pytest.mark.xfail(strict=False, reason=f"{fx['xfail']}: {fx['why']}")] if fx.get("xfail") else []
        yield pytest.param(fx, id=f"{fx['id']}-{fx['card']}", marks=marks)


@pytest.mark.parametrize("fx", _params())
def test_recorded_turn_keeps_its_verdict(fx, monkeypatch):
    got = DECIDERS[fx["kind"]](fx["input"], monkeypatch)
    assert got == fx["expect"], f"{fx['card']} {fx['id']}: {fx['why']}"


def test_every_fixture_is_well_formed():
    ids = [f["id"] for f in FIXTURES]
    assert len(ids) == len(set(ids)) and 30 <= len(ids) <= 60
    for f in FIXTURES:
        assert set(f) >= {"id", "kind", "card", "why", "input", "expect"} and f["kind"] in DECIDERS and f["card"].startswith("ORW-") and f["why"]
        assert f.get("xfail") is None or str(f["xfail"]).startswith("ORW-")
