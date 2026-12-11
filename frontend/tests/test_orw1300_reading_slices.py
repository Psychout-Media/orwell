"""ORW-1300 (reading slices): an invitation along, a call-over and a wait are read from MEANING by the reading call and disposed through the engine's doors; the word gates stand down for a message the
reading read, and run unchanged when it did not. The reading is stubbed. Roles only."""
import asyncio
import importlib
import json

import pytest

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
rd = importlib.import_module("src.reading_dispose")
ri = importlib.import_module("src.reading_intents")
pm = importlib.import_module("src.orwell_player_move")
sc = importlib.import_module("src.summon_call")
af = importlib.import_module("src.act_first")
al = importlib.import_module("src.agent_loop")
pc = importlib.import_module("src.plan_commit")
ti = importlib.import_module("src.tool_implementations")
ch = importlib.import_module("routes.chat_helpers")

ROSTER = {"hg1": "Alpha Stone", "hg2": "Bravo Reed"}


def P(kind, ids=(), room=None, words="x", **extra):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": words, "pressed": [], **extra}


def read(*props, outcome="read"):
    return {"proposals": list(props), "outcome": outcome, "latencyMs": 1.0}


class Eng:
    def __init__(self, present=(), summon="comes", talk="accepted"):
        self.present = list(present)
        self.summon = summon
        self.talk = talk
        self.summoned = []
        self.asked = []
        self.resolved = []
        self.joined = []
        self.followed = []
        self.zone_args = {}
        self.open_ask = None

    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": "afternoon", "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "living-room", "zone": "z", "present": [{"id": i, "name": ROSTER[i]} for i in self.present]}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "openTalkAsk": self.open_ask, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, max_legs=None):
        self.resolved.append((text, skip))
        return {"playerMove": None}

    async def ask_to_talk_alone(self, hid, dest, private, user=None, **k):
        self.asked.append((hid, dest, private))
        return {"outcome": self.talk}

    async def search_for_houseguest(self, name, max_legs=None, idempotency_key=None, user=None, follow=False):
        self.followed.append((name, follow))
        return {"search": {"outcome": "found", "reason": "found them", "from": "living-room", "to": "kitchen", "legs": [{"room": "kitchen"}]}}

    async def summon_houseguest(self, hid, mid, user=None):
        self.summoned.append(hid)
        return {"outcome": self.summon, "cue": "x"}

    async def join_conversation(self, mid, user=None, text=None, call_over=None, addressed=None, approach=None):
        self.joined.append(call_over)
        self.zone_args = {"text": text, "addressed": addressed, "approach": approach}
        return {"moved": False}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    ri.clear("u")
    pm._DECIDED.discard("u")
    pm._ESCORT_DECLINED.pop("u", None)
    af.take_stash("u")
    from src import orwell_companions
    orwell_companions.clear("u")
    ch._HANGOUT_STEER.pop(ch._runway_key("u"), None)


def _moves(monkeypatch):
    moved = []

    async def fake_move(content, owner=None):
        room = json.loads(content)["room"]
        moved.append(room)
        return {"output": json.dumps({"room": room}), "exit_code": 0}

    monkeypatch.setattr(ti, "do_move_to", fake_move)
    return moved


def dispose(text, reading, eng):
    return asyncio.run(rd.dispose_before_narrator(text, "u", "m1", engine=eng, reading=reading))


# ── the schema ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_reading_keeps_a_typed_wait_and_private_only_when_they_are_real():
    def v(p):
        return rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": [p]}}], roster=ROSTER, rooms=["kitchen"])[0]

    got = v({"kind": "promise", "words": "x", "wait": {"passesTime": True, "minutes": 180, "clock": 22.5, "event": "nominations", "untilEvent": True}})
    assert got["wait"] == {"minutes": 180, "clock": 22.5, "event": "nominations", "untilEvent": True}
    assert v({"kind": "other", "words": "x", "wait": {"passesTime": True, "minutes": -1, "clock": 40, "event": "party"}})["wait"] == {}
    for bad in ({}, {"passesTime": False, "minutes": 60}, {"passesTime": "yes"}, "later"):
        assert "wait" not in v({"kind": "other", "words": "x", "wait": bad})
    assert v({"kind": "call-over", "words": "x", "private": True})["private"] is True
    assert "private" not in v({"kind": "talk", "words": "x", "private": True})


# ── invitation along ────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("props", [
    [P("call-over", ids=["hg1"], room="kitchen")],
    [P("move", room="kitchen"), P("call-over", ids=["hg1"])],
    [P("talk"), P("move", ids=["hg1"], room="kitchen")],
])
def test_an_invitation_along_is_asked_of_the_engine_and_the_word_gate_stands_down(monkeypatch, props):
    moved = _moves(monkeypatch)
    eng = Eng()
    text = "the kitchen, you and I, now - do you want to come with?"  # words the old escort cue matches
    assert dispose(text, read(*props), eng) is True
    assert eng.asked == [("hg1", "kitchen", False)] and moved == ["kitchen"]
    assert asyncio.run(pm.escort_before_narrator(text, "u", "m1", engine=eng)) is None
    assert eng.asked == [("hg1", "kitchen", False)], "asked once: the gate did not run"


def test_a_declined_invitation_is_a_note_and_the_story_may_not_walk_them_in(monkeypatch):
    _moves(monkeypatch)
    text = "bring them along to the kitchen"
    assert dispose(text, read(P("call-over", ids=["hg1"], room="kitchen")), Eng(talk="declined")) is True
    assert any("did NOT come" in n for n in af.take_stash("u")["notes"])
    assert ri.asked("u", text) == set()


def test_several_invitees_are_each_asked_and_the_player_walks_once(monkeypatch):
    """ORW-1520."""
    moved = _moves(monkeypatch)
    for props in ([P("call-over", ids=["hg1", "hg2"], room="kitchen")], [P("move", ids=["hg1", "hg2"], room="kitchen")]):
        eng = Eng()
        del moved[:]
        assert dispose("t", read(*props), eng) is True
        assert eng.asked == [("hg1", "kitchen", False), ("hg2", "kitchen", False)] and moved == ["kitchen"]
        assert ri.verdict("u", "t")["invite_left"] is False
        af.take_stash("u")


def test_several_who_all_decline_may_not_be_walked_in(monkeypatch):
    _moves(monkeypatch)
    assert dispose("t", read(P("call-over", ids=["hg1", "hg2"], room="kitchen")), Eng(talk="declined")) is True
    assert pm.escort_declined_ids("u") == {"hg1", "hg2"} and ri.asked("u", "t") == set()


def test_a_private_invitation_to_a_named_room_is_a_walk_together(monkeypatch):
    moved = _moves(monkeypatch)
    for props in ([P("call-over", ids=["hg1"], room="kitchen", private=True)], [P("move", ids=["hg1"], room="kitchen", private=True)]):
        eng = Eng()
        del moved[:]
        assert dispose("t", read(*props), eng) is True
        assert eng.asked == [("hg1", "kitchen", False)] and moved == ["kitchen"]
        af.take_stash("u")


@pytest.mark.parametrize("kind", ["call-over", "move"])
@pytest.mark.parametrize("talk", ["accepted", "declined"])
def test_a_private_invitation_with_no_place_is_the_engines_private_ask(monkeypatch, kind, talk):
    moved = _moves(monkeypatch)
    eng = Eng(talk=talk)
    text = "somewhere it is only us, if you will"  # no form the word readers know
    assert dispose(text, read(P("talk"), P(kind, ids=["hg1"], private=True)), eng) is True
    assert eng.asked == [("hg1", None, True)] and moved == [] and pm.engine_decided_this_message("u")
    assert pm.escort_declined_ids("u") == (set() if talk == "accepted" else {"hg1"})
    assert any(("AGREED" if talk == "accepted" else "said NO") in n for n in af.take_stash("u")["notes"])


def test_an_invitation_the_slice_cannot_dispose_stays_with_the_old_paths(monkeypatch):
    moved = _moves(monkeypatch)
    for props in ([P("call-over", ids=["hg1"], room="kitchen"), P("call-over", ids=["hg2"], room="backyard")],
                  [P("call-over", ids=["hg1", "hg2"], private=True), P("bed")]):
        eng = Eng()
        dispose("t", read(*props), eng)
        assert eng.asked == []
    assert moved == []


# ── call-over ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _summon(text, eng):
    return asyncio.run(sc.summon_before_narrator(text, "u", "m1", engine=eng))


def test_a_call_over_worded_any_way_reaches_the_summon_rule_and_owns_the_message(monkeypatch):
    eng = Eng()
    text = "Could somebody drag Alpha in here for me"  # no form the word readers know
    assert sc.called_in_other_room(text, [{"id": "hg1", "name": ROSTER["hg1"]}]) is None
    assert dispose(text, read(P("call-over", ids=["hg1"])), eng) is True
    assert eng.resolved == [(text, ["move", "bed"])] and pm.engine_decided_this_message("u")
    assert _summon(text, eng)["outcome"] == "comes" and eng.summoned == ["hg1"]
    assert ri.asked("u", text) == {"hg1"}


def test_words_the_old_reader_would_take_summon_nobody_when_the_reading_says_talk(monkeypatch):
    eng = Eng()
    text = "Alpha, what do you make of all this?"  # the old address rule summons on this
    assert sc.called_in_other_room(text, [{"id": "hg1", "name": ROSTER["hg1"]}]) == "hg1"
    dispose(text, read(P("ask", ids=["hg1"])), eng)
    assert _summon(text, eng) is None and eng.summoned == []


@pytest.mark.parametrize("outcome", ["not-coming", "on-the-way"])
def test_the_engines_no_keeps_the_story_from_bringing_them(outcome):
    eng = Eng(summon=outcome)
    dispose("here, Alpha", read(P("call-over", ids=["hg1"])), eng)
    _summon("here, Alpha", eng)
    assert ri.asked("u", "here, Alpha") == set()


def test_the_zone_join_takes_the_readings_call_over(monkeypatch):
    monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", "1")
    eng = Eng(present=["hg1", "hg2"])
    dispose("over here you", read(P("call-over", ids=["hg2"])), eng)
    asyncio.run(pm.join_conversation_before_narrator("over here you", "u", "m1", engine=eng))
    assert eng.joined == [["hg2"]]


def test_the_arrival_belt_asks_the_reading_not_the_words(monkeypatch):
    calls = []

    class Oe:
        async def whereabouts(self, user=None, **k):
            return {"room": "living-room", "present": []}

        async def move_houseguest(self, hid, room, user=None):
            calls.append(hid)
            return {"status": "moved"}

    oe = Oe()
    monkeypatch.setattr("src.orwell_engine.whereabouts", oe.whereabouts)
    monkeypatch.setattr("src.orwell_engine.move_houseguest", oe.move_houseguest)
    house = [{"id": i, "name": n} for i, n in ROSTER.items()]
    raw = json.dumps({"moves": [{"id": "hg1", "room": "living-room"}]})
    run = lambda text: asyncio.run(al._auto_move_npc("Someone wanders in.", text, house, "u", "m", {}, "u", raw=raw))
    ri.put("u", "get me Alpha", [P("talk")], roster=ROSTER, here="living-room")
    run("get me Alpha")  # the old summoning verbs would pass this; the reading says nobody was called
    assert calls == []
    ri.put("u", "psst", [P("call-over", ids=["hg1"])], roster=ROSTER, here="living-room")
    run("psst")
    assert calls == ["hg1"]


def test_the_plan_check_takes_the_readings_call_over():
    view = {"present": [{"id": "hg1", "name": ROSTER["hg1"]}], "awake": ["hg1"], "known": [{"id": i, "name": n} for i, n in ROSTER.items()], "rooms": ["living-room"], "here": "living-room"}
    obj = {"moves": [{"id": "hg1", "room": "living-room"}]}
    text = "Alpha Stone, I want you in the living room"
    assert "move-unrequested-arrival" in pc.validate(obj, text, {**view, "asked": set()})["codes"]
    assert "move-unrequested-arrival" not in pc.validate(obj, text, {**view, "asked": {"hg1"}})["codes"]


def test_several_called_at_once_each_get_the_engines_answer():
    """ORW-1520."""
    eng = Eng(summon="not-coming")
    dispose("you two", read(P("call-over", ids=["hg1", "hg2"])), eng)
    _summon("you two", eng)
    assert eng.summoned == ["hg1", "hg2"] and ri.asked("u", "you two") == set()


# ── follow, address, approach (ORW-1520) ────────────────────────────────────────────────────────────────────────────────
def test_a_follow_with_no_place_is_the_engines_walk_after_them(monkeypatch):
    eng = Eng()
    text = "right behind you"  # no form the word readers know
    assert dispose(text, read(P("talk"), P("move", ids=["hg1"])), eng) is True
    assert eng.followed == [("hg1", True)] and eng.asked == [] and pm.engine_decided_this_message("u")
    stash = af.take_stash("u")
    assert ("moveTo", {"room": "kitchen"}, True) in stash["done"] and any("went after" in n for n in stash["notes"])
    assert ri.verdict("u", text)["invite_left"] is False and ri.asked("u", text) == set()


def test_following_the_one_who_asked_for_a_word_accepts_their_ask(monkeypatch):
    eng = Eng()
    eng.open_ask = {"from": {"id": "hg1"}, "room": "kitchen"}
    assert dispose("lead on", read(P("move", ids=["hg1"])), eng) is True
    assert eng.followed == [] and eng.asked == [("hg1", "kitchen", True)]


def test_a_follow_beside_another_walk_stays_with_the_old_paths():
    eng = Eng()
    assert dispose("t", read(P("move", ids=["hg1"]), P("bed")), eng) is False and eng.followed == []


def test_the_zone_join_takes_the_readings_address_and_approach_never_the_words(monkeypatch):
    monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", "1")
    join = lambda text, eng: asyncio.run(pm.join_conversation_before_narrator(text, "u", "m1", engine=eng))
    eng = Eng(present=["hg1", "hg2"])
    text = "Alpha, I go over to Bravo."  # the old address and approach rules both read this
    dispose(text, read(P("talk")), eng)
    join(text, eng)
    assert eng.zone_args == {"text": None, "addressed": None, "approach": None}
    dispose("so", read(P("ask", ids=["hg2"], addressed="hg2")), eng)
    join("so", eng)
    assert eng.zone_args == {"text": None, "addressed": "hg2", "approach": None}
    dispose("there", read(P("move", ids=["hg1"])), eng)
    join("there", eng)
    assert eng.zone_args["approach"] == "hg1"


def test_the_reading_keeps_an_address_only_for_someone_on_the_roster():
    def v(who):
        return rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "talk", "words": "x", "addressed": who}]}}], roster=ROSTER, rooms=["kitchen"])[0]

    assert v("hg1")["addressed"] == "hg1" and "addressed" not in v("nobody")


# ── wait ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
BOARD = {"started": True, "daySchedule": {"due": False, "next": "veto competition"}}


def _hang(monkeypatch, res=None):
    seen = []

    async def hang_out(**kw):
        seen.append({k: v for k, v in kw.items() if k not in ("expected_beat_seq", "user") and v})
        return res or {"ok": True, "stopReason": "max-beats", "minutes": 60}

    monkeypatch.setattr("src.orwell_engine.hang_out", hang_out)
    return seen


@pytest.mark.parametrize("wait,args", [
    ({"minutes": 600}, {"max_minutes": ch.HANGOUT_STATED_CAP_MINUTES}),
    ({"clock": 22.0}, {"until_clock": 22.0}),
    ({"restOfPartOfDay": True, "minutes": 90}, {"until_band_end": True}),
    ({"event": "nominations"}, {"until_event": True}),
    ({}, {}),
])
def test_a_wait_worded_any_way_goes_to_the_engines_hang_out(monkeypatch, wait, args):
    seen = _hang(monkeypatch)
    text = "let the afternoon drift by"
    assert not ch.hang_out_intent(text)
    ri.put("u", text, [P("other", wait=wait)], roster=ROSTER, here="living-room")
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, text)) is True
    assert seen == [args]


def test_words_the_old_gate_takes_pass_no_time_when_the_reading_found_no_wait(monkeypatch):
    seen = _hang(monkeypatch)
    text = "I wait for a couple of hours"
    assert ch.hang_out_intent(text)
    ri.put("u", text, [P("talk")], roster=ROSTER, here="living-room")
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, text)) is False and seen == []


def test_a_bare_advance_passes_time_only_when_nothing_is_due_and_never_for_the_apps_resume_line(monkeypatch):
    seen = _hang(monkeypatch)
    ri.put("u", "onward", [P("advance")], roster=ROSTER, here="living-room")
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, "onward")) is True and seen == [{"bare_next": True}]
    assert asyncio.run(ch.maybe_hang_out("u", {**BOARD, "daySchedule": {"due": True}}, "onward")) is False
    ri.put("u", ri.UI_RESUME_LINE, [P("advance")], roster=ROSTER, here="living-room")
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, ri.UI_RESUME_LINE)) is False and len(seen) == 1


def test_a_wait_the_engine_refuses_is_a_note_for_the_narrator(monkeypatch):
    _hang(monkeypatch, res={"ok": False, "reason": "clock-off"})
    ri.put("u", "t", [P("other", wait={"minutes": 60})], roster=ROSTER, here="living-room")
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, "t")) is False
    assert "WAIT NOT TAKEN" in ch._HANGOUT_STEER[ch._runway_key("u")]


def test_a_wait_that_stops_at_an_earlier_event_says_so_from_the_readings_event(monkeypatch):
    _hang(monkeypatch, res={"ok": True, "stopReason": "event-due", "minutes": 30})
    ri.put("u", "t", [P("other", wait={"event": "veto-ceremony"})], roster=ROSTER, here="living-room")
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, "t")) is True
    assert "NOT at the veto ceremony" in ch._HANGOUT_STEER[ch._runway_key("u")]


# ── off, failed, retried ────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_failed_reading_or_the_setting_off_leaves_every_word_gate_as_it_was(monkeypatch):
    seen = _hang(monkeypatch)
    eng = Eng()
    text = "I wait for a couple of hours"
    for outcome in ("fallback:error", "fallback:timeout", "fallback:empty"):
        assert dispose(text, read(P("talk"), outcome=outcome), eng) is False and ri.verdict("u") is None
    monkeypatch.setenv("ORWELL_READING_CALL", "0")
    assert dispose(text, read(P("talk")), eng) is False and ri.verdict("u") is None
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, text)) is True and seen == [{"max_minutes": 120}]
    assert _summon("Alpha, come here", eng)["outcome"] == "comes" and eng.summoned == ["hg1"]


def test_a_retry_of_a_committed_message_passes_no_second_wait(monkeypatch):
    seen = _hang(monkeypatch)
    af.put_commit_memo("u", "m1", ["done"])
    af.mark_turn_failed("u")
    assert dispose("t", read(P("other", wait={"minutes": 60})), Eng()) is True
    assert asyncio.run(ch.maybe_hang_out("u", BOARD, "t")) is False and seen == []


def test_orw1300_a_toast_in_the_players_own_words_is_talk_not_advance():
    """ORW-1300 (corpus row 131, talk read as advance in both valid dev runs): the advance meaning keeps a cheer, gesture or word in passing while the player sits through the others' turns, and says a toast in the player's own words is talk. The gesture-and-listen rows stay advance."""
    from src import reading_call as rc
    text = rc.SYSTEM_PROMPT if hasattr(rc, "SYSTEM_PROMPT") else ""
    if not text:
        import inspect
        text = inspect.getsource(rc)
    assert "a toast the player gives in words of their own is talk" in text
    assert "A toast, cheer, gesture or word in passing" not in text
