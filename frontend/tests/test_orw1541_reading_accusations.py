"""ORW-1541 (first slice): the reading's confrontation and accused tie go to the engine, ids only, before the narrator."""
import asyncio

import pytest

from src import act_first as af
from src import reading_accusations as ra
from src import reading_call as rc
from src import reading_dispose as rd

ROSTER = {"npc:1": "Role One", "npc:2": "Role Two", "npc:3": "Role Three"}
KNOWN = [
    {"id": "k1", "content": "Role One wants the player nominated.", "subject": "npc:1", "pathway": "told-by:npc:2"},
    {"id": "k2", "factId": "line:2", "content": "Role One struck a side deal.", "subject": "npc:1", "pathway": "overheard"},
    {"id": "k3", "content": "Role Two is hiding something.", "subject": "npc:2", "pathway": "overheard"},
    {"id": "k4", "content": "The player thinks Role One is slippery.", "subject": "npc:1", "pathway": "diary-room"},
    {"id": "k5", "content": "Somebody saw Role One in the storeroom.", "pathway": "witnessed"},
]


class _Engine:
    def __init__(self, *, present=("npc:1", "npc:2"), landed=True, known=KNOWN):
        self.calls, self.present, self.landed, self.known = [], list(present), landed, known

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n} for i, n in ROSTER.items()]}

    async def game_status(self, user=None):
        return {"pending": None}

    async def whereabouts(self, user=None):
        return {"room": "kitchen", "present": [{"id": i, "name": ROSTER[i]} for i in self.present]}

    async def get_visible_state(self, user=None):
        return {"knowledge": self.known}

    async def confront(self, npc_id, fact_id, user=None):
        self.calls.append(("confront", npc_id, fact_id))
        return {"landed": self.landed}

    async def accuse_tie(self, a_id, b_id, user=None):
        self.calls.append(("accuseTie", a_id, b_id))
        return {"landed": self.landed}

    async def resolve_player_move(self, *a, **k):
        return {}


def _picker(number, seen=None):
    async def call(**kw):
        if seen is not None:
            seen.append(kw["messages"][1]["content"])
        return [{"name": ra.TOOL_NAME, "arguments": {"number": number}}]
    return call


def _prop(kind, *ids):
    return {"kind": kind, "targets": {"ids": list(ids), "room": None}, "words": "w", "pressed": []}


def _run(props, engine, user, *, call=None, msg="m1", monkeypatch):
    monkeypatch.setattr(rc, "enabled", lambda: True)
    af.take_stash(user)
    return asyncio.run(rd.dispose_before_narrator("the words", user, msg, engine=engine, reading={"outcome": "read", "proposals": props}, call=call))


@pytest.mark.parametrize("kind", ["confront", "accuse-tie"])
def test_the_reading_keeps_the_kind_and_a_guess_is_only_talk(kind):
    p = {"kind": kind, "targets": {"ids": ["npc:1", "npc:9"]}, "words": "w"}
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{**p, "sure": True}, {**p, "sure": False}]}}]
    sure, guess = rc.validate(raw, roster=ROSTER, rooms=["kitchen"])
    assert sure["kind"] == kind and sure["targets"]["ids"] == ["npc:1"]
    assert guess["kind"] == "talk" and guess["unsure"] == kind


def test_the_choice_is_made_from_the_players_own_knowledge_about_that_houseguest(monkeypatch):
    seen, engine = [], _Engine()
    assert _run([_prop("confront", "npc:1")], engine, "c1", call=_picker(2, seen), monkeypatch=monkeypatch) is True
    assert engine.calls == [("confront", "npc:1", "line:2")]  # ids only
    assert "storeroom" in seen[0] and "hiding something" not in seen[0] and "slippery" not in seen[0]
    stash = af.take_stash("c1")
    assert stash["done"] == [("confront", {"npcId": "npc:1", "factId": "line:2"}, True)]
    assert "LANDS" in stash["notes"][0] and "side deal" in stash["notes"][0]


def test_a_misfire_is_voiced_without_saying_the_information_was_wrong(monkeypatch):
    engine = _Engine(landed=False)
    _run([_prop("confront", "npc:1")], engine, "c2", call=_picker(1), monkeypatch=monkeypatch)
    note = af.take_stash("c2")["notes"][0]
    assert "MISFIRES" in note and "Never say or hint" in note


@pytest.mark.parametrize("number", [0, 9, None])
def test_an_unclear_matter_commits_nothing(number, monkeypatch):
    engine = _Engine()
    _run([_prop("confront", "npc:1")], engine, "c3", call=_picker(number), monkeypatch=monkeypatch)
    assert engine.calls == [] and af.take_stash("c3") is None


@pytest.mark.parametrize("props,present,known", [
    ([_prop("confront", "npc:1")], ("npc:2",), KNOWN),  # not there to hear it
    ([_prop("confront", "npc:1", "npc:2")], ("npc:1", "npc:2"), KNOWN),  # two named
    ([_prop("confront", "npc:3")], ("npc:3",), KNOWN),  # nothing learned about them
    ([_prop("accuse-tie", "npc:1")], ("npc:1",), KNOWN),  # one is not a tie
    ([_prop("accuse-tie", "npc:1", "npc:2")], ("npc:3",), KNOWN),  # neither is there
])
def test_nothing_is_committed_when_the_act_cannot_be_made(props, present, known, monkeypatch):
    engine = _Engine(present=present, known=known)
    _run(props, engine, "c4", call=_picker(1), monkeypatch=monkeypatch)
    assert engine.calls == []


@pytest.mark.parametrize("landed,word", [(True, "TRUE"), (False, "wrong guess")])
def test_an_accused_tie_goes_to_the_engine_once_per_message(landed, word, monkeypatch):
    engine, user = _Engine(landed=landed), f"a-{landed}"
    assert _run([_prop("accuse-tie", "npc:1", "npc:2")], engine, user, monkeypatch=monkeypatch) is True
    assert word in af.take_stash(user)["notes"][0]
    _run([_prop("accuse-tie", "npc:1", "npc:2")], engine, user, monkeypatch=monkeypatch)  # the same message, driven again
    assert engine.calls == [("accuseTie", "npc:1", "npc:2")]


def test_the_narrators_second_call_for_the_same_act_gets_the_first_answer(monkeypatch):
    from src import orwell_engine
    from src.tool_implementations import do_accuse_tie, do_confront
    engine = _Engine()
    _run([_prop("confront", "npc:1"), _prop("accuse-tie", "npc:1", "npc:2")], engine, "n1", call=_picker(1), monkeypatch=monkeypatch)

    async def boom(*a, **k):
        raise AssertionError("folded twice")
    monkeypatch.setattr(orwell_engine, "confront", boom)
    monkeypatch.setattr(orwell_engine, "accuse_tie", boom)
    assert asyncio.run(do_confront('{"npcId":"npc:1","factId":"k1"}', owner="n1"))["exit_code"] == 0
    assert asyncio.run(do_accuse_tie('{"aId":"npc:2","bId":"npc:1"}', owner="n1"))["exit_code"] == 0
    assert ra.decided("n1", "confront", ["npc:2"]) is None
    _run([_prop("talk")], engine, "n1", msg="m2", monkeypatch=monkeypatch)
    assert ra.decided("n1", "confront", ["npc:1"]) is None  # a new message starts clean


def test_one_said_after_the_players_walk_is_put_where_the_walk_leaves_them():
    first, later = ra.split([_prop("accuse-tie", "npc:1", "npc:2"), _prop("move"), _prop("confront", "npc:1")], rd._NO_ACT)
    assert [i for i, _p in first] == [0] and [i for i, _p in later] == [2]
