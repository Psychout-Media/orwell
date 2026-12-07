"""ORW-1287 (TC-2.10) acceptance 4, the played probe, through the REAL loop: real engine (dist/main.js, defaults) + real FE turn route + a scripted stub as the fake narrator (no paid model).
The player types "<houseguest>, come here a sec" to a houseguest who is in another room; the engine decides; what the narrator is handed carries that one answer; a "comes" is a real walk-in
in the engine, a "not coming" names no room unless the engine added a lead. Roles only (names are read from the seeded game, never written here). Needs the built engine bundle."""
from __future__ import annotations

import json
import pathlib
import re

import pytest

from test_a40_due_ceremony_real_loop import _fresh
from test_m0_3_midgen_join import STUB, _stack  # noqa: F401  (the shared real-stack fixture)
from test_p0h_day1_clock_e2e import _engine, _send, _session

pytestmark = pytest.mark.browser


def _present(stack):
    return {p["id"] for p in (_engine(stack, "whereabouts").get("present") or [])}


def _absent(stack):
    here = _present(stack)
    return [h for h in _engine(stack, "getGameState").get("house") or [] if h.get("id") != "player" and h.get("status") in (None, "active") and h["id"] not in here]


def _narrator_lines(prompts, start):
    """The distinct world-block lines starting with `start` that the NARRATOR's request carried (the request with tools; the utility calls are not the narrator)."""
    return {m for p in prompts if '"tools"' in p for m in re.findall(re.escape(start) + r"[^\\\"]*", p)}


def _past_the_entrances(stack, sid, cmid):
    _send(stack, sid, "Hello house, settling in.", cmid)
    for i in range(400):  # the premiere's staged entrances and toast: until they end the whole house is one gathering and nobody is "in another room"
        entrance = (_engine(stack, "premiereIntros") or {}).get("entrance")
        if not entrance or entrance.get("stage") == "done":
            return
        _engine(stack, "noteMessage", {"messageId": f"{cmid}-wait-{i}"})  # ORW-1524: arrivals come on game time, which messages spend
        _engine(stack, "advanceGame")
    raise AssertionError("the premiere entrances never ended")


def _turn(stack, sid, text, cmid):
    """One real message; returns (the FE log written by this turn, every request the fake model saw in it)."""
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.script.append({"deltas": ["The house goes on around the player."], "delay": 0})
    log = pathlib.Path(stack["fe_log"])
    before, seen = len(log.read_text(errors="replace")), len(STUB.requests)
    _send(stack, sid, text, cmid)
    return log.read_text(errors="replace")[before:], [json.dumps(q) for q in STUB.requests[seen:]]


def _call(stack, sid, who, cmid, outcomes):
    """Type the card's own sentence to `who` and check everything the one answer promises. Returns the outcome."""
    first = who["name"].split()[0]
    log, prompts = _turn(stack, sid, f"{first}, come here a sec", cmid)
    decided = re.findall(r"\[orwell\] summon user=\S+ outcome=([\w-]+) lead=(\w+)", log)
    assert len(decided) == 1, f"{cmid}: the engine was asked exactly once and answered, saw {decided}"
    outcome, lead = decided[0]
    outcomes[outcome] = outcomes.get(outcome, 0) + 1
    lines = _narrator_lines(prompts, "Your call: ")
    assert len(lines) == 1, f"{cmid} ({outcome}): the narrator is handed exactly one answer, saw {lines}"
    line = lines.pop()
    arrivals = " ".join(_narrator_lines(prompts, "Arrived this turn (must voice): "))
    walk_in = f"{who['name']} comes over when you call"
    if outcome == "comes":
        assert line == f"Your call: {who['name']} comes, comes over when you call."
        assert walk_in in arrivals, f"{cmid}: no walk-in item for the narrator: {arrivals!r}"
        assert who["id"] in _present(stack), f"{cmid}: told they come, but the engine does not have them in the player's room"
    else:
        assert walk_in not in arrivals and who["id"] not in _present(stack), f"{cmid} ({outcome}): they must not be in the room yet"
        if outcome == "on-the-way":
            assert line == f"Your call: {who['name']} is on the way, calls back that they are on their way."
        else:  # a refusal says only what the player could perceive: one of the fixed cues, and a room only as the lead the engine added
            tail = r" \(last seen heading for [^)]+\)" if lead == "True" else ""
            assert re.fullmatch(rf"Your call: {re.escape(who['name'])} is not coming, (no answer comes|stays where they are|is asleep and does not stir|does not come after all){tail}\.", line), f"{cmid}: {line!r}"
    if outcome == "on-the-way":
        _log, after = _turn(stack, sid, "I wait.", f"{cmid}-arrive")
        arrived = who["id"] in _present(stack)
        if arrived:
            assert walk_in in " ".join(_narrator_lines(after, "Arrived this turn (must voice): ")), f"{cmid}: they arrived with no walk-in item"
        else:
            assert _narrator_lines(after, f"Your call: {who['name']} is not coming, does not come after all"), f"{cmid}: on the way, then neither arrived nor was called off"
    return outcome


def test_calling_a_houseguest_in_another_room_brings_a_walk_in_or_a_perceivable_refusal(_stack):  # noqa: F811
    _fresh(_stack, seed=1)
    sid = _session(_stack, "orw1287")
    _past_the_entrances(_stack, sid, "orw1287-first")
    outcomes: dict = {}
    for i in range(40):
        absent = _absent(_stack)
        if not absent:
            _turn(_stack, sid, f"I take a look around, line {i}.", f"orw1287-wait-{i}")
            continue
        if i == 0:
            _engine(_stack, "moveTo", {"room": "backyard"})
            continue
        _call(_stack, sid, absent[i % len(absent)], f"orw1287-call-{i}", outcomes)
        if outcomes.get("comes", 0) >= 1 and outcomes.get("on-the-way", 0) >= 1:  # both ways played (how many calls that takes follows where the house is standing)
            break
        _engine(_stack, "moveTo", {"room": ("backyard", "bedroom-c", "lounge", "bathroom")[i % 4]})  # stand at the far ends, so some are across the house
    assert outcomes.get("comes", 0) >= 1 and outcomes.get("on-the-way", 0) >= 1, f"both ways of coming must have been played: {outcomes}"
    # late at night the house sleeps: the same sentence now gets a refusal
    for _ in range(60):
        if _engine(_stack, "getGameState").get("timeOfDay") == "late-night":
            break
        _engine(_stack, "hangOut")
    refusals: dict = {}
    for i in range(20):
        absent = _absent(_stack)
        if not absent:
            _engine(_stack, "hangOut")
            continue
        if _call(_stack, sid, absent[i % len(absent)], f"orw1287-night-{i}", refusals) == "not-coming":
            break
    assert refusals.get("not-coming", 0) >= 1, f"no refusal was ever played: {refusals}, timeOfDay={_engine(_stack, 'getGameState').get('timeOfDay')}"
    print("ORW1287-OUTCOMES", outcomes, "night", refusals)
