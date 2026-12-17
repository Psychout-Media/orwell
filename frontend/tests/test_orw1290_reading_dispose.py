"""ORW-1290 (TC-3.2 slice 1): the engine disposes of the reading call's plain proposals before the narrator, through the one commit routine; the old move slots stand down for that message. Roles only."""
import asyncio
import importlib
import json
import pathlib

import pytest

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
rc = importlib.import_module("src.reading_call")
rt = importlib.import_module("src.reading_turn")
af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")
ti = importlib.import_module("src.tool_implementations")

ROSTER = {"hg1": "Alpha Stone", "hg2": "Bravo Reed"}


def P(kind, ids=(), room=None, words="x"):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": words, "pressed": []}


def read(*props, outcome="read"):
    return {"proposals": list(props), "outcome": outcome, "latencyMs": 1.0}


class Eng:
    def __init__(self, tod="afternoon"):
        self.calls = []
        self.tod = tod

    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": self.tod, "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "living-room"}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, max_legs=None, bed=None, **_kw):
        self.calls.append((text, key, skip))
        return {"playerMove": None, "whereabouts": {}, "search": {"target": "x", "outcome": "found", "legs": [1]}}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    pm._DECIDED.discard("u")
    af.take_stash("u")


def _moves(monkeypatch, refuse=False):
    moved = []

    async def fake_move(content, owner=None):
        room = json.loads(content)["room"]
        moved.append(room)
        if refuse:
            return {"output": json.dumps({"error": "the door is locked"}), "exit_code": 1, "error": "locked"}
        return {"output": json.dumps({"room": room}), "exit_code": 0}

    monkeypatch.setattr(ti, "do_move_to", fake_move)
    return moved


def run(text, reading, eng=None):
    eng = eng or Eng()
    return asyncio.run(rd.dispose_before_narrator(text, "u", "m1", engine=eng, reading=reading)), eng


def test_acts_from_table():
    f = lambda *p, here="living-room": rd.acts_from(list(p), roster=ROSTER, here=here)
    assert f(P("move", room="kitchen")) == [("moveTo", {"room": "kitchen"})]
    assert f(P("move", room="living-room")) == []                       # already there
    assert f(P("move", ids=["hg1"], room="kitchen")) == [("escort", {"id": "hg1", "name": "Alpha Stone", "room": "kitchen"})]  # a walk with one houseguest: the escort commit
    assert f(P("move")) is None                                         # no place named
    assert f(P("search", ids=["hg2"])) == [("search", {"who": "Bravo Reed", "id": "hg2"})]
    assert f(P("search", ids=["hg1", "hg2"])) is None
    assert f(P("bed")) == [("turnIn", {})]
    assert f(P("talk"), P("ask", ids=["hg1"])) == []                   # speech commits nothing here
    assert f(P("talk"), P("move", room="kitchen")) == [("moveTo", {"room": "kitchen"})]
    assert f(P("call-over", ids=["hg1"])) == []                        # ORW-1300: the summon rule's, not an act of the player's


def test_a_plain_move_is_committed_once_and_the_old_parser_runs_with_move_and_bed_off(monkeypatch):
    moved = _moves(monkeypatch)
    ok, eng = run("take me to the kitchen", read(P("move", room="kitchen")))
    assert ok is True and moved == ["kitchen"]
    assert eng.calls == [("take me to the kitchen", "move:m1", ["move", "bed"])]
    st = af.take_stash("u")
    assert st["done"] == [("moveTo", {"room": "kitchen"}, True)] and st["outcome"] == "reading"
    assert pm.engine_decided_this_message("u")


def test_a_refused_move_is_an_outcome_the_narrator_is_told(monkeypatch):
    moved = _moves(monkeypatch, refuse=True)
    ok, _ = run("go to the kitchen", read(P("move", room="kitchen")))
    assert ok is True and moved == ["kitchen"]
    st = af.take_stash("u")
    assert st["blocked"] and any("did NOT get into the kitchen" in n for n in st["notes"])


def test_a_search_goes_to_the_engine_by_name(monkeypatch):
    ok, eng = run("go find Bravo", read(P("search", ids=["hg2"])))
    assert ok is True
    assert any("I look for Bravo Reed" in c[0] for c in eng.calls)


def test_a_failed_or_empty_reading_leaves_the_old_paths_to_run(monkeypatch):
    moved = _moves(monkeypatch)
    for outcome in ("fallback:error", "fallback:timeout", "fallback:empty"):
        ok, eng = run("go to the kitchen", read(P("talk"), outcome=outcome))
        assert ok is False and moved == [] and eng.calls == []
    assert run("hello", None)[0] is False


def test_what_the_slice_does_not_dispose_is_left_to_the_old_paths(monkeypatch):
    moved = _moves(monkeypatch)
    assert run("walk with Alpha to the kitchen", read(P("move", ids=["hg1"], room="kitchen")))[0] is False
    assert run("pitch Alpha a deal", read(P("pitch", ids=["hg1"])))[0] is False
    assert moved == []


def test_a_bed_the_board_does_not_allow_is_not_committed_and_one_that_does_rides_the_stash(monkeypatch):
    ok, _ = run("I'm going to bed", read(P("bed")), Eng("evening"))
    assert ok is False
    ok, _ = run("I take a nap for a couple of hours", read(P("bed")), Eng("afternoon"))  # ORW-1552: a daytime lie-down is a nap, for the length they said
    assert ok is True and af.take_stash("u")["pending"] == [("nap", {"hours": 2.0})]
    ok, _ = run("I'm going to bed", read(P("bed")), Eng("night"))
    if ok:  # the board allows a night's sleep at night: turnIn goes to the agent loop through the stash
        assert af.take_stash("u")["pending"] == [("turnIn", {})]


def test_off_means_off(monkeypatch):
    moved = _moves(monkeypatch)
    monkeypatch.setenv("ORWELL_READING_CALL", "0")
    assert run("go to the kitchen", read(P("move", room="kitchen")))[0] is False and moved == []
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")  # world first is on by default now: off means set off
    assert run("go to the kitchen", read(P("move", room="kitchen")))[0] is False and moved == []


def test_the_turn_reads_once_then_commits_through_the_stub_model(monkeypatch):
    moved = _moves(monkeypatch)
    rt.clear()
    seen = []

    async def call(**k):
        seen.append(k.get("tool_choice"))
        return [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "move", "targets": {"ids": [], "room": "kitchen"}, "words": "the kitchen"}]}}]

    class S:
        endpoint_url = "https://api.deepseek.com"
        model = "deepseek-flash"

    ok = asyncio.run(rd.dispose_before_narrator("let's go to the kitchen", "u", "m9", sess=S(), engine=Eng(), call=call))
    assert ok is True and moved == ["kitchen"] and len(seen) == 1
    # a second window re-driving the same message reads nothing again
    assert rt.take("u", "m9") is not None


def test_the_chat_route_runs_the_reading_first_and_the_old_move_slots_stand_down():
    ch = (pathlib.Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text()
    i = ch.index("dispose_before_narrator(message")
    assert i < ch.index("escort_before_narrator(message", i) and "_reading_owned" in ch[i:i + 1200]
    assert "if _reading_owned:\n                pass\n            # ORW-1201" in ch and "follow_before_narrator" not in ch  # ORW-1650: the phrase-list follow slot is gone


# ── a walk WITH one houseguest: the engine asks them and walks the player (shared commit with the text escort) ──
def test_a_move_with_one_houseguest_becomes_an_escort():
    from src import reading_dispose as rd
    acts = rd.acts_from([{"kind": "move", "targets": {"ids": ["npc:1"], "room": "kitchen"}}], roster={"npc:1": "Role1"}, here="lounge")
    assert acts == [("escort", {"id": "npc:1", "name": "Role1", "room": "kitchen"})]


def test_a_move_with_someone_not_in_the_house_or_mixed_with_other_acts_stays_with_the_old_paths():
    from src import reading_dispose as rd
    r = {"npc:1": "Role1", "npc:2": "Role2"}
    assert [a[1]["id"] for a in rd.acts_from([{"kind": "move", "targets": {"ids": ["npc:1", "npc:2"], "room": "kitchen"}}], roster=r, here="lounge")] == ["npc:1", "npc:2"]  # ORW-1520
    assert rd.acts_from([{"kind": "move", "targets": {"ids": ["npc:1"], "room": "kitchen"}}, {"kind": "bed", "targets": {}}], roster=r, here="lounge") is None
    assert rd.acts_from([{"kind": "move", "targets": {"ids": ["npc:9"], "room": "kitchen"}}], roster=r, here="lounge") is None


def test_an_empty_reading_is_asked_once_more_and_the_second_answer_is_used():
    answers = [[], [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "bed", "targets": {}, "words": "bed", "pressed": []}]}}]]
    calls = []

    async def call(**k):
        calls.append(1)
        return answers.pop(0)
    r = asyncio.run(rc.read("I go to bed.", call=call, roster=ROSTER, rooms=["kitchen"], here="living-room"))
    assert r["outcome"] == "read" and r["proposals"][0]["kind"] == "bed" and len(calls) == 2


def test_two_empty_answers_fall_back_to_talk_after_exactly_two_calls():
    calls = []

    async def call(**k):
        calls.append(1)
        return []
    r = asyncio.run(rc.read("I go to bed.", call=call, roster=ROSTER, rooms=["kitchen"], here="living-room"))
    assert r["outcome"] == "fallback:empty" and len(calls) == 2
