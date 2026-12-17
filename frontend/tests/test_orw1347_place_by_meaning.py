"""ORW-1347 (Coordinator under Ryne's meaning-not-wording rule): a place is read by meaning and context by the reading call, never by phrase rows; when the words fit more than one room the player is
asked in the scene and nothing moves. No model calls. Roles only."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
rc = importlib.import_module("src.reading_call")
ri = importlib.import_module("src.reading_intents")
rt = importlib.import_module("src.reading_turn")
af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")

ROSTER = {"hg1": "Alpha Stone", "hg2": "Bravo Reed"}
ROOMS = ["living-room", "bedroom-a", "bedroom-b", "backyard", "bathroom"]
NAMES = {"bedroom-a": "the reef bedroom", "bedroom-b": "the tide bedroom"}


def call_of(*props):
    return [{"name": rc.TOOL_NAME, "arguments": {"proposals": list(props)}}]


def raw(kind="move", ids=(), room=None, options=None, sure=True):
    t = {"ids": list(ids)}
    if room:
        t["room"] = room
    if options is not None:
        t["roomOptions"] = options
    return {"kind": kind, "targets": t, "words": "x", "sure": sure}


def valid(p):
    return rc.validate(call_of(p), roster=ROSTER, rooms=ROOMS)[0]


def test_the_call_is_told_the_season_names_and_the_players_own_bed_room():
    sys_txt = rc.build_messages("x", roster=ROSTER, rooms=ROOMS, room_names=NAMES, own_bed_room="bedroom-b", here="living-room")[0]["content"]
    assert "bedroom-a (this season: the reef bedroom)" in sys_txt
    assert "own bed is in bedroom-b" in sys_txt
    assert "own bed is in" not in rc.build_messages("x", roster=ROSTER, rooms=ROOMS, own_bed_room="attic")[0]["content"]


def test_the_rules_are_meanings_and_no_phrase_is_listed():
    sys_txt = rc.build_messages("x", roster=ROSTER, rooms=ROOMS)[0]["content"].lower()
    assert "roomoptions" in sys_txt and "someone else wants" in sys_txt
    assert "pool house" not in sys_txt
    assert "roomOptions" in rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["targets"]["properties"]


def test_options_are_kept_only_for_real_rooms_and_never_with_a_room():
    assert valid(raw(options=["bedroom-a", "bedroom-b", "attic"]))["targets"]["roomOptions"] == ["bedroom-a", "bedroom-b"]
    assert "roomOptions" not in valid(raw(room="bathroom", options=["bedroom-a", "bedroom-b"]))["targets"]
    one = valid(raw(options=["backyard"]))["targets"]
    assert one["room"] == "backyard" and "roomOptions" not in one
    assert "roomOptions" not in valid(raw(kind="talk", options=["bedroom-a", "bedroom-b"]))["targets"]


def test_an_unsure_move_with_two_possible_rooms_is_still_a_question_not_talk():
    p = valid(raw(options=["bedroom-a", "bedroom-b"], sure=False))
    assert p["kind"] == "move" and p["targets"]["roomOptions"] == ["bedroom-a", "bedroom-b"]


def test_a_call_over_to_an_unsettled_room_summons_nobody():
    p = valid(raw(kind="call-over", ids=["hg1"], options=["bedroom-a", "bedroom-b"]))
    assert ri.split_invites([p], roster=ROSTER, here="living-room") == {"invites": [], "called": []}


class Eng:
    def __init__(self, pending=None):
        self.calls, self.pending = [], pending or {}

    async def game_status(self, user=None):
        return {"pending": self.pending, "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "living-room", "roomNames": NAMES, "playerBed": True, "playerBedRoom": "bedroom-b"}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, max_legs=None, bed=None, **_kw):
        self.calls.append(("resolve", tuple(skip or ())))
        return {}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    pm._DECIDED.discard("u")
    af.take_stash("u")
    rt.clear("u")


def dispose(prop, eng):
    return asyncio.run(rd.dispose_before_narrator("x", "u", "m1", engine=eng, reading={"proposals": [prop], "outcome": "read"}))


@pytest.mark.parametrize("prop", [raw(options=["bedroom-a", "bedroom-b"]), raw(ids=["hg1"], options=["bedroom-a", "bedroom-b"]), raw(kind="call-over", ids=["hg1"], options=["bedroom-a", "bedroom-b"])])
def test_two_possible_rooms_move_nothing_and_the_player_is_asked_in_the_scene(prop):
    eng = Eng()
    assert dispose(valid(prop), eng) is True
    st = af.take_stash("u")
    assert st["done"] == []
    note = " ".join(st["notes"])
    assert "the reef bedroom or the tide bedroom" in note and "nobody moved" in note
    assert eng.calls == [("resolve", ("move", "bed"))]  # the engine's text parser may not guess the room either
    assert "u" in pm._DECIDED


def test_an_open_card_keeps_the_turn():
    assert dispose(valid(raw(options=["bedroom-a", "bedroom-b"])), Eng(pending={"kind": "nominations"})) is False


def test_the_turn_hands_the_season_names_and_own_bed_to_the_call():
    seen = {}

    async def stub(messages, tools, tool_choice, temperature, **k):
        seen["sys"] = messages[0]["content"]
        return call_of(raw(room="backyard"))

    asyncio.run(rt.read_before_narrator("x", "u", "m9", call=stub, engine=Eng()))
    assert "the reef bedroom" in seen["sys"] and "own bed is in bedroom-b" in seen["sys"]
