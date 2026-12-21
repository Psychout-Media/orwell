"""ORW-1128: act-first must resolve what the player plainly says (a bedroom by its display name, 'a bed in here', 'go look at the bedrooms'), and a noAction must never
drop a move silently. The model is mocked; no call is made."""
import asyncio
import importlib
import json

import pytest

af = importlib.import_module("src.act_first")
ROOMS = ["kitchen", "living-room", "dining-room", "backyard", "hallway", "bedroom-a", "bedroom-b", "bedroom-c", "bathroom", "lounge", "hoh-room", "storage-room", "diary-room", "landing"]
# the engine's themed names for Ryne's season (bedrooms are Blossom / Press / Barrel)
NAMES = {"kitchen": "Cider Kitchen", "bedroom-a": "Blossom Bedroom", "bedroom-b": "Press Bedroom", "bedroom-c": "Barrel Bedroom", "landing": "Cider Landing"}
BUNK = dict(NAMES, **{"bedroom-b": "the Bunk Room"})
NOACT = [{"name": "noAction", "arguments": {}}]


def MV(*rooms):
    return [{"name": "moveTo", "arguments": {"rooms": list(rooms)}}]


def CB(room, kind="any"):
    return [{"name": "claimBed", "arguments": {"room": room, "kind": kind}}]


def ctx(here="kitchen", names=NAMES):
    return {"here": here, "people": ["Levi Stone"], "room_names": names}


def run(text, calls, **kw):
    async def call(**k):
        return calls
    return asyncio.run(af.decide(text, ROOMS, ctx=ctx(**kw), fence="", call=call))


@pytest.mark.parametrize("text,room", [("Lets check out barrel", "bedroom-c"), ("lets go to the Barrel", "bedroom-c"), ("I will head to Blossom", "bedroom-a"),
                                       ("I am going into Press", "bedroom-b")])
def test_a_room_said_by_its_display_name_moves_when_the_model_calls_it(text, room):
    """ORW-1300: the plain-words floor under a noAction is gone (a pattern no longer commits what the model did not); the model's own call on a themed name is grounded and commits."""
    d = run(text, MV(room), here="kitchen")
    assert d["acts"] == [("moveTo", {"room": room})], d


def test_the_bunk_room_resolves_by_its_display_name_spaced_or_not():
    for text in ("lets check out the bunk room", "lets check out the bunkroom"):
        assert run(text, MV("bedroom-b"), names=BUNK)["acts"] == [("moveTo", {"room": "bedroom-b"})], text


def test_the_model_naming_the_themed_room_is_grounded():
    d = run("Lets check out barrel", [{"name": "moveTo", "arguments": {"rooms": ["bedroom-c"]}}])
    assert d["acts"] == [("moveTo", {"room": "bedroom-c"})]


@pytest.mark.parametrize("text", ["I think I'll chose a bed in here", "I will grab a bed in Barrel"])
def test_a_bed_in_the_room_they_stand_in_or_name_is_claimed(text):
    d = run(text, CB("bedroom-c"), here="bedroom-c")
    assert d["acts"] == [("claimBed", {"room": "bedroom-c", "kind": "any"})], d


def test_a_bed_in_a_named_bedroom_from_elsewhere_moves_then_claims():
    d = run("I will grab a bed in Barrel", MV("bedroom-c") + CB("bedroom-c"), here="kitchen")
    assert d["acts"] == [("moveTo", {"room": "bedroom-c"}), ("claimBed", {"room": "bedroom-c", "kind": "any"})]


@pytest.mark.parametrize("text", ["Lets go look at the different bedrooms", "Im going to go pick a bed. Maybe the bunkroom?"])
def test_going_to_look_at_the_bedrooms_is_not_guessed_into_one_bedroom(text):
    """ORW-1300: 'the bedrooms' names no one room, and no pattern picks one: act-first commits nothing (a room the words do not name is dropped) and the reading, which reads places by meaning, owns it."""
    d = run(text, MV("bedroom-a"), here="kitchen")
    assert d["acts"] == [], d


@pytest.mark.parametrize("text", ["Should I check out barrel?", "I don't want to go to Barrel", "Dana says lets check out barrel", "Nice to meet you all, my name is Ryne."])
def test_questions_refusals_and_talk_still_commit_nothing(text):
    assert run(text, NOACT, here="kitchen")["acts"] == []


# ── defence in depth: a noAction hands the message to the engine's ordinary parser ───────────────────────────────
class _Eng:
    def __init__(self, names=None):
        self.calls, self._names = [], names

    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": "afternoon", "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "kitchen", **({"roomNames": self._names} if self._names else {})}

    async def get_game_state(self, user=None, **k):
        return {"house": [{"name": "Levi Stone", "status": "active"}]}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, bed=None, **_kw):
        self.calls.append((text, key, skip))
        return {"playerMove": None}


class _Sess:
    endpoint_url = "https://api.deepseek.com"
    model = "deepseek-flash"


def _slot(text, calls, monkeypatch, eng):
    pm = importlib.import_module("src.orwell_player_move")
    ti = importlib.import_module("src.tool_implementations")
    moved = []

    async def fake_move(content, owner=None):
        room = json.loads(content)["room"]
        moved.append(room)
        return {"output": json.dumps({"room": room}), "exit_code": 0}

    monkeypatch.setattr(ti, "do_move_to", fake_move)
    monkeypatch.setenv("ORWELL_ACT_FIRST", "1")
    af.take_stash("u")

    async def call(**k):
        return calls
    return asyncio.run(pm.act_first_before_narrator(text, "u", "m1", sess=_Sess(), engine=eng, call=call)), moved


def test_noAction_hands_the_message_to_the_ordinary_parser(monkeypatch):
    ok, moved = _slot("Hmm, something about the ceiling", NOACT, monkeypatch, _Eng())
    assert ok is False and moved == []  # not owned: the caller runs the engine's own move + bed parse
    assert af.take_stash("u")["outcome"] in ("noAction", "skipped")


def test_the_slot_reads_the_themed_names_from_this_turns_whereabouts(monkeypatch):
    """The turn's framing has not pinned the names yet when this slot runs: they come from the whereabouts it just read."""
    eng = _Eng(names=NAMES)
    ok, moved = _slot("Lets check out barrel", MV("bedroom-c"), monkeypatch, eng)
    assert ok is True and moved == ["bedroom-c"]
    assert eng.calls[0][2] == ["move", "bed"]


def test_move_tool_is_restored_when_act_first_committed_nothing(monkeypatch):
    al = importlib.import_module("src.agent_loop")
    monkeypatch.setenv("ORWELL_ACT_FIRST", "1")
    af.take_stash("u")
    narrowed = [t for t in al.FUNCTION_TOOL_SCHEMAS if t["function"]["name"] in ("getGameState", "advanceGame")]
    out = al._restore_move_tools_for_act_first(narrowed, "u")
    assert "moveTo" in [t["function"]["name"] for t in out]
    af.put_stash("u", {"outcome": "acted"})
    assert al._restore_move_tools_for_act_first(narrowed, "u") == narrowed  # act-first moved them: nothing to restore
    af.take_stash("u")
    assert al._restore_move_tools_for_act_first(narrowed, "u", {"moveTo"}) == narrowed  # a deliberate disable is respected


def test_a_themed_bedroom_said_in_full_moves_on_noAction():
    # ORW-1081: the engine's names read "the mirage bedroom"; the word "bedroom" in it is not a plain name of bedroom C
    full = dict(NAMES, **{"bedroom-c": "the mirage bedroom"})
    assert run("Let's check out the mirage bedroom.", MV("bedroom-c"), names=full)["acts"] == [("moveTo", {"room": "bedroom-c"})]


def test_orw1300_a_message_with_no_cue_still_reaches_the_model():
    """ORW-1300: the cue check is gone: a message that names no room, person or act word is still read by the model round (its noAction commits nothing)."""
    seen = []

    async def call(**k):
        seen.append(1)
        return NOACT

    d = asyncio.run(af.decide("right then, time I got some rest", ROOMS, ctx=ctx(), fence="", call=call))
    assert seen and d["outcome"] == "noAction", d


def test_orw1300_a_sleep_offered_is_committed_from_the_model_round_with_the_gates_off():
    """ORW-1300: with the sleep offered, the model round's turnIn is committed on a read turn (gates off)."""
    async def call(**k):
        return [{"name": "turnIn", "arguments": {}}]

    d = asyncio.run(af.decide("I am going to bed now, goodnight", ROOMS, ctx=dict(ctx(), sleep_ok=True), fence="", call=call))
    assert d["acts"] and d["acts"][0][0] == "turnIn", d


def test_a_card_turn_keeps_moveto_off_unless_act_first_failed(monkeypatch):
    """ORW-1777: on a turn a card owns (ORW-1491 dropped the reading-owned tools) the restore keeps moveTo off after noAction or the binding card's
    deliberate skip, and still restores it after a FAILED act-first round (error, timeout), so a typed move is not lost to a failed round."""
    al = importlib.import_module("src.agent_loop")
    monkeypatch.setenv("ORWELL_ACT_FIRST", "1")
    monkeypatch.setattr(al, "_card_turn_dropped_tools", lambda owner: frozenset({"moveTo", "advanceGame"}))
    monkeypatch.setattr(al, "_prose_toolless_this_turn", lambda owner: False)
    narrowed = [t for t in al.FUNCTION_TOOL_SCHEMAS if t["function"]["name"] in ("getGameState", "submitDecision")]
    for outcome, restored in (("noAction", False), ("skipped:pending", False), ("error", True), ("timeout", True)):
        af.put_stash("u", {"outcome": outcome})
        names = [t["function"]["name"] for t in al._restore_move_tools_for_act_first(narrowed, "u")]
        assert ("moveTo" in names) is restored, outcome
    af.take_stash("u")
