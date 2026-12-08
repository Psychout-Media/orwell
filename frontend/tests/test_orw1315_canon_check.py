"""ORW-1315 (TC-5.5): new texture that contradicts what is already established is caught by the one check before the player sees it.

The model is stubbed: these pin what the judge is shown (public, player-heard lines only), what its answer may do (a sentence number and a fact number, nothing else), and that a
texture finding asks for ONE rewrite and never turns a reply into the plain line. No names: roles only."""
from __future__ import annotations

import asyncio

import pytest

from src import one_check, one_check_turn, orwell_engine
from src.one_check_rules import canon_judge, fact_judge

BENCHES = "teak benches in the courtyard"
HOH, GUEST = "Role-Hoh", "Role-Guest"
STATE = {"phase": "week", "week": 1, "beatSeq": 3, "ceremony": {}, "whereabouts": {"room": "courtyard", "present": [{"id": "npc:1", "name": HOH}]},
         "house": [{"id": "npc:1", "name": HOH, "status": "active", "age": 34, "hometown": "Duluth, MN", "vocation": "nurse", "hiddenElements": ["SEALED-SECRET"], "soul": "SEALED-SOUL"},
                   {"id": "npc:2", "name": GUEST, "status": "active", "age": 51, "hometown": "Reno, NV", "vocation": "welder"}]}


@pytest.fixture
def world(monkeypatch):
    """A courtyard with one established detail; `calls` collects what the judge was shown, `answer` is what it reports, as {sentence words: fact words}."""
    one_check.reset_registry()
    canon_judge.reset()
    w = {"entries": [{"id": "canon:1", "text": BENCHES}], "said": [], "ledger": [], "answer": {}, "calls": []}

    async def state(owner):
        return STATE

    async def whereabouts(user=None, **kw):
        return STATE["whereabouts"]

    async def room_canon(room_id, user=None):
        return {"entries": w["entries"], "said": w["said"]}

    async def ledger(user=None):
        return w["ledger"]

    async def call(url, model, messages, tools, **kw):
        body = messages[1]["content"]
        w["calls"].append(body)
        facts, reply = body.split("REPLY:\n")
        num = lambda block, words: next((int(ln[1:ln.index(")")]) for ln in block.splitlines() if ln.startswith("(") and words in ln), None)
        found = [{"sentence": num(reply, s), "fact": num(facts, f), "why": "JUDGE-WORDS"} for s, f in w["answer"].items()]
        return [{"name": canon_judge.TOOL_NAME, "arguments": {"contradictions": [x for x in found if x["sentence"] and x["fact"]]}}]

    monkeypatch.setattr(one_check, "_default_reader", state)
    monkeypatch.setattr(orwell_engine, "whereabouts", whereabouts)
    monkeypatch.setattr(orwell_engine, "room_canon_of", room_canon)
    monkeypatch.setattr(orwell_engine, "open_ledger_here", ledger)
    monkeypatch.setattr("src.llm_core.llm_tool_call_async", call)
    monkeypatch.setattr("src.endpoint_resolver.resolve_endpoint", lambda *a, **k: ("http://x", "m", {}))
    monkeypatch.setattr(fact_judge, "enabled", lambda: False)
    yield w
    one_check.reset_registry()
    canon_judge.reset()


def run(draft, rewritten=""):
    notes = []

    async def rewrite(messages):
        notes.append(messages[-1]["content"])
        return rewritten

    v = asyncio.run(one_check_turn.check_turn("owner", draft, messages=[{"role": "user", "content": "I look around."}], rewrite=rewrite))
    return v, notes


def test_a_contradiction_of_recorded_canon_fails_with_the_established_line(world):
    world["answer"] = {"plastic chairs": BENCHES}
    v, notes = run("You drop into one of the courtyard's plastic chairs.", rewritten="You drop onto a teak bench.")
    assert v.result == "rewritten" and v.text == "You drop onto a teak bench."
    assert v.rules == (canon_judge.RULE,)
    assert BENCHES in notes[0] and "plastic chairs" in notes[0]
    assert "JUDGE-WORDS" not in notes[0]  # the correction is the established line, never the judge's words


def test_an_addition_that_fits_passes(world):
    v, notes = run("You drop onto a cracked teak bench.")
    assert v.result == "pass" and v.rewrite == 0 and not notes
    assert BENCHES in world["calls"][0] and "cracked teak bench" in world["calls"][0]
    assert "cracked teak bench" in canon_judge.PROMPT  # the judge is told that new detail which fits is not a contradiction


def test_a_failed_rewrite_leaves_the_reply_and_never_the_plain_line(world):
    world["answer"] = {"plastic chairs": BENCHES}
    v, notes = run("You drop into one of the courtyard's plastic chairs.", rewritten="")
    assert notes and v.result == "pass" and v.text is None


def test_cards_own_life_lines_and_open_entries_are_shown_and_nothing_sealed(world):
    world["said"] = [{"id": "canon:2", "npcId": "npc:1", "text": "I have two sisters"}]
    world["ledger"] = [{"id": "ol:1", "text": "I will not put you up", "speaker": "npc:1", "parties": ["npc:1", "player"], "kind": "promise"}]
    run("The courtyard is quiet.")
    sheet = world["calls"][0].split("REPLY:\n")[0]
    for words in ("Duluth, MN", "nurse", "34", "I have two sisters", "I will not put you up", "promise"):
        assert words in sheet
    assert "SEALED" not in sheet
    assert "welder" not in sheet  # a houseguest who is neither here nor named in the reply


def test_a_houseguest_named_in_the_reply_brings_their_card(world):
    run(f"{GUEST} is out front somewhere.")
    assert "welder" in world["calls"][0]


def test_nothing_established_or_switched_off_makes_no_call(world, monkeypatch):
    world["entries"] = []
    monkeypatch.setitem(STATE, "house", [])
    v, _ = run("The courtyard is quiet.")
    assert v.result == "pass" and not world["calls"]
    world["entries"] = [{"id": "canon:1", "text": BENCHES}]
    monkeypatch.setattr(canon_judge, "enabled", lambda: False)
    run("The courtyard is quiet.")
    assert not world["calls"]


def test_a_judge_error_fails_open(world, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", boom)
    v, notes = run("You drop into one of the courtyard's plastic chairs.")
    assert v.result == "pass" and not notes


def test_the_rewrite_share_is_capped(world):
    world["answer"] = {"plastic chairs": BENCHES}
    results = [run("You drop into one of the courtyard's plastic chairs.", rewritten="A teak bench.")[0].rewrite for _ in range(30)]
    assert sum(results) < 25  # past the allowed share the findings are counted, not acted on


def test_it_is_on_by_default_and_acts_whatever_the_saved_go_live_list_says(monkeypatch):
    from src.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["game_one_check_canon_judge"] is True
    one_check.reset_registry()
    canon_judge.register()
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ())
    assert one_check.rule_mode(canon_judge.RULE) == one_check.MODE_ONCE
    one_check.reset_registry()
