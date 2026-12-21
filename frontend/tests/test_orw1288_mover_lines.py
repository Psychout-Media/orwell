"""ORW-1288 (TC-2.11), the gate's numbers: every houseguest move the web tier commits writes one counted `[presence-mover] mover=<kind>` line (a planned or refused move writes none),
and an unnamed "come with me" takes the people the ENGINE has the player talking with (the private talk, else this message's recorded scene), never who the narration shows. Fake engine; roles only.
The real-engine case is test_orw1288_companions_real_engine.py."""
import asyncio
import importlib
import logging

import pytest

oc = importlib.import_module("src.orwell_companions")
oe = importlib.import_module("src.orwell_engine")
pc = importlib.import_module("src.plan_commit")
pm = importlib.import_module("src.presence_movers")
sr = importlib.import_module("src.scene_reconcile")

USER = "u-orw1288"
CAST = {"npc:a": "Alpha Role", "npc:b": "Bravo Role", "npc:c": "Charlie Role"}


class FakeHouse:
    def __init__(self):
        self.player = "kitchen"
        self.where = {"npc:a": "kitchen", "npc:b": "kitchen", "npc:c": "kitchen"}
        self.private = None
        self.refuse = set()

    async def whereabouts(self, user=None, **kw):
        w = {"room": self.player, "present": [{"id": i, "name": CAST[i]} for i, r in self.where.items() if r == self.player]}
        if self.private:
            w["privateTalk"] = {"with": {"id": self.private, "name": CAST[self.private]}}
        return w

    async def move_houseguest(self, hid, room, user=None):
        if hid in self.refuse:
            return {"status": "illegal"}
        if self.where.get(hid) == room:
            return {"status": "noop"}
        self.where[hid] = room
        return {"status": "moved", "beatSeq": 9}

    async def get_game_state(self, user=None):
        return {"house": [{"id": i, "name": n, "status": "active"} for i, n in CAST.items()]}


@pytest.fixture
def house(monkeypatch):
    h = FakeHouse()
    monkeypatch.setattr(oe, "whereabouts", h.whereabouts)
    monkeypatch.setattr(oe, "move_houseguest", h.move_houseguest)
    oc.clear(USER)
    pc.reset_partner()
    pm.reset()
    yield h
    oc.clear(USER)
    pc.reset_partner()
    pm.reset()


def _run(c):
    return asyncio.run(c)


def _walk(h, line, narration):
    """The player asks, the turn ends (post-turn register), the player walks to the lounge, the next reply's pre-reply seat runs."""
    _run(oc.update(USER, line, narration, reseat=False))
    h.player = "lounge"
    return _run(oc.enforce(USER))


# ---- the unnamed ask: who the engine has the player talking with ----

def test_an_unnamed_ask_never_takes_who_the_narration_shows(house):
    pc.note_turn_scene(USER, "m1", [])   # this message recorded no scene
    assert _walk(house, "Come with me.", "Bravo Role grins and falls into step beside you.") == 0
    assert oc.companions_of(USER) == {} and house.where["npc:b"] == "kitchen"   # nobody: the player goes alone


def test_an_unnamed_ask_takes_this_messages_recorded_scene(house):
    pc.note_turn_scene(USER, "m1", ["npc:a"])
    assert _walk(house, "Come with me.", "Bravo Role grins and falls into step beside you.") == 1
    assert set(oc.companions_of(USER)) == {"npc:a"} and house.where == {"npc:a": "lounge", "npc:b": "kitchen", "npc:c": "kitchen"}


def test_the_private_talk_wins_over_the_scene(house):
    house.private = "npc:c"
    pc.note_turn_scene(USER, "m1", ["npc:a", "npc:b"])
    _walk(house, "Let's go.", "Alpha Role and Bravo Role trail after you.")
    assert set(oc.companions_of(USER)) == {"npc:c"}


def test_an_earlier_messages_scene_never_carries_over_even_when_the_plan_fails_early(house):
    pc.note_turn_scene(USER, "m1", ["npc:a"])   # message 1 talked with one houseguest
    assert _run(pc.commit_before_narrator("", USER, client_msg_id="m2")) is False   # message 2: the plan commit returns before any plan (here: no text)
    _walk(house, "Come with me.", "")
    assert oc.companions_of(USER) == {}


def test_the_readings_record_and_the_plans_scene_for_one_message_add_up(house):
    pc.note_turn_scene(USER, "m1", [])          # the plan commit starts the message
    pc.note_turn_scene(USER, "m1", ["npc:a"])   # the reading recorded the act with one houseguest
    pc.note_turn_scene(USER, "m1", ["npc:b"])   # the plan's scene names another
    assert pc.turn_scene(USER) == ["npc:a", "npc:b"]
    pc.note_turn_scene(USER, "m2", [])
    assert pc.turn_scene(USER) == []


def test_the_reading_record_notes_who_the_message_talks_with(monkeypatch):
    rd = importlib.import_module("src.reading_dispose")

    class Eng:
        async def record_interaction(self, *a, **k):
            return {"ok": True}
    pc.note_turn_scene(USER, "m9", [])
    assert _run(rd._record_other({"ids": ["npc:c"], "words": "hands over a towel"}, text="x", user=USER, client_msg_id="m9", engine=Eng(), roster=CAST))
    assert pc.turn_scene(USER) == ["npc:c"]
    pc.reset_partner()


def test_a_player_who_walked_during_the_turn_still_takes_their_partner(house):
    pc.note_turn_scene(USER, "m1", ["npc:a"])   # recorded in the kitchen; the companion check reads it wherever the player now stands
    house.where["npc:a"] = "lounge"
    house.player = "lounge"
    _run(oc.update(USER, "Come with me.", "", reseat=False))
    assert set(oc.companions_of(USER)) == {"npc:a"}


def test_a_named_ask_is_unchanged(house):
    pc.note_turn_scene(USER, "m1", ["npc:a"])
    _walk(house, "Bravo, come with me.", "")
    assert set(oc.companions_of(USER)) == {"npc:b"}


def test_a_refusal_in_the_narration_still_keeps_them_home(house):
    pc.note_turn_scene(USER, "m1", ["npc:a"])
    _walk(house, "Come with me.", "Alpha Role shakes her head and stays put.")
    assert oc.companions_of(USER) == {}


def test_a_houseguest_out_of_earshot_is_not_in_the_conversation(house, monkeypatch):
    async def far(user=None, **kw):
        return {"room": "kitchen", "present": [{"id": "npc:a", "name": CAST["npc:a"], "outOfEarshot": True}]}
    monkeypatch.setattr(oe, "whereabouts", far)
    pc.note_turn_scene(USER, "m1", ["npc:a"])
    _run(oc.update(USER, "Come with me.", "", reseat=False))
    assert oc.companions_of(USER) == {}


# ---- one counted line per committed move ----

def test_a_committed_companion_seat_writes_one_counted_line_and_a_refused_one_none(house, caplog):
    caplog.set_level(logging.INFO)
    pc.note_turn_scene(USER, "m1", ["npc:a", "npc:b"])
    house.refuse = {"npc:b"}
    _walk(house, "Come with me.", "")
    lines = [r.getMessage() for r in caplog.records if "[presence-mover]" in r.getMessage()]
    assert lines == ["[presence-mover] mover=companion-seat n=1"]


def test_the_count_runs_per_kind():
    pm.reset()
    assert [pm.note("plan-move"), pm.note("plan-move"), pm.note("ops-regroup")] == [1, 2, 1]
    assert pm.counts() == {"plan-move": 2, "ops-regroup": 1}
    assert pm.note("narrated") == 0 and "narrated" not in pm.counts()   # an unknown kind is never counted


def test_an_ops_regroup_counts_moved_people_only(house, caplog, tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "_ops_log_path", lambda: str(tmp_path / "ops.jsonl"))
    caplog.set_level(logging.INFO)
    house.player = "kitchen"
    house.where["npc:c"] = "lounge"
    rep = _run(sr.regroup(USER, "kitchen", ["npc:a", "npc:c"], house, reason="test", apply=True))
    assert [p["result"] for p in rep["people"]] == ["noop", "moved"]
    assert [r.getMessage() for r in caplog.records if "[presence-mover]" in r.getMessage()] == ["[presence-mover] mover=ops-regroup n=1"]


def test_the_plan_commit_counts_what_was_committed_not_what_was_planned():
    src = open(pc.__file__, encoding="utf-8").read()
    i = src.index('res = await engine.move_houseguest(hid, room, user=user)')
    block = src[i:i + 900]
    assert block.index('res.get("status") == "moved"') < block.index('_pm.note("plan-move")')
