"""ORW-1541 (second slice): the reading's press to open up, outing, trade and proposed alliance go to the engine, ids only, before the narrator."""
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
    {"id": "k5", "content": "Role Three and Role Two share a secret.", "subject": "npc:3", "pathway": "overheard"},
]


class _Engine:
    def __init__(self, *, present=("npc:1", "npc:2"), answer=None, alliances=()):
        self.calls, self.present, self.answer, self.alliances = [], list(present), answer, list(alliances)

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n} for i, n in ROSTER.items()]}

    async def game_status(self, user=None):
        return {"pending": None, "alliances": self.alliances}

    async def whereabouts(self, user=None):
        return {"room": "kitchen", "present": [{"id": i, "name": ROSTER[i]} for i in self.present]}

    async def get_visible_state(self, user=None):
        return {"knowledge": KNOWN}

    async def confide(self, npc_id, user=None, idempotency_key=None):
        self.calls.append(("confide", npc_id, idempotency_key))
        return self.answer or {"disclosed": True, "tier": "partial", "truthful": False, "content": "a thing about home"}

    async def expose_secret(self, fact_id=None, subject=None, user=None, idempotency_key=None):
        self.calls.append(("exposeSecret", fact_id, subject))
        return self.answer or {"exposed": True, "subjectImpactNarratable": "the house is reeling from it"}

    async def trade_secret(self, to_npc_id, fact_id=None, subject=None, user=None, idempotency_key=None):
        self.calls.append(("tradeSecret", to_npc_id, fact_id, subject))
        return self.answer or {"accepted": True}

    async def form_alliance(self, name, members, user=None):
        self.calls.append(("formAlliance", name, list(members)))
        return self.answer if self.answer is not None else {"id": "a1", "name": name, "members": [{"id": "player"}] + [{"id": m} for m in members]}

    async def resolve_player_move(self, *a, **k):
        return {}


def _picker(number, seen=None):
    async def call(**kw):
        if seen is not None:
            seen.append(kw["messages"][1]["content"])
        return [{"name": ra.TOOL_NAME, "arguments": {"number": number}}]
    return call


def _prop(kind, *ids, **more):
    return {"kind": kind, "targets": {"ids": list(ids), "room": None}, "words": "w", "pressed": [], **more}


def _pitch(*ids, **more):
    return _prop("pitch", *ids, socialKind="form-alliance", **more)


def _run(props, engine, user, *, call=None, msg="m1", text="the words", monkeypatch):
    monkeypatch.setattr(rc, "enabled", lambda: True)
    af.take_stash(user)
    return asyncio.run(rd.dispose_before_narrator(text, user, msg, engine=engine, reading={"outcome": "read", "proposals": props}, call=call))


@pytest.mark.parametrize("kind", ["confide", "expose", "trade"])
def test_the_reading_keeps_the_kind_and_a_guess_is_only_talk(kind):
    p = {"kind": kind, "targets": {"ids": ["npc:1", "npc:9"]}, "words": "w", "secretAbout": "npc:2"}
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{**p, "sure": True}, {**p, "sure": False}]}}]
    sure, guess = rc.validate(raw, roster=ROSTER, rooms=["kitchen"])
    assert sure["kind"] == kind and sure["targets"]["ids"] == ["npc:1"]
    assert sure.get("secretAbout") == ("npc:2" if kind == "trade" else None)
    assert guess["kind"] == "talk" and guess["unsure"] == kind


def test_a_press_goes_to_the_engine_and_never_says_whether_it_was_true(monkeypatch):
    engine = _Engine()
    assert _run([_prop("confide", "npc:1")], engine, "s1", monkeypatch=monkeypatch) is True
    assert engine.calls == [("confide", "npc:1", "confide:m1:0")]
    stash = af.take_stash("s1")
    assert stash["done"] == [("confide", {"npcId": "npc:1"}, True)]
    assert "a thing about home" in stash["notes"][0]
    assert "truthful" not in ra.decided("s1", "confide", ["npc:1"])


def test_a_press_that_gets_nothing_is_voiced_as_holding_back(monkeypatch):
    _run([_prop("confide", "npc:1")], _Engine(answer={"disclosed": False, "tier": "none"}), "s2", monkeypatch=monkeypatch)
    assert "does NOT open up" in af.take_stash("s2")["notes"][0]


def test_an_outing_picks_from_what_the_player_learned_about_that_houseguest(monkeypatch):
    seen, engine = [], _Engine()
    assert _run([_prop("expose", "npc:1")], engine, "s3", call=_picker(2, seen), monkeypatch=monkeypatch) is True
    assert engine.calls == [("exposeSecret", "line:2", "npc:1")]
    assert "hiding something" not in seen[0] and "slippery" not in seen[0]
    assert "side deal" in af.take_stash("s3")["notes"][0]


def test_a_trade_never_offers_a_houseguest_their_own_secret(monkeypatch):
    seen, engine = [], _Engine()
    _run([_prop("trade", "npc:2")], engine, "s4", call=_picker(1, seen), monkeypatch=monkeypatch)
    assert engine.calls == [("tradeSecret", "npc:2", "k1", "npc:1")]
    assert "hiding something" not in seen[0] and "share a secret" not in seen[0]  # about them, or they are a party to it


def test_a_trade_narrows_to_the_one_the_player_says_it_is_about(monkeypatch):
    seen, engine = [], _Engine()
    _run([_prop("trade", "npc:1", "npc:2", secretAbout="npc:2")], engine, "s5", call=_picker(1, seen), monkeypatch=monkeypatch)
    assert engine.calls == [("tradeSecret", "npc:1", "k3", "npc:2")]
    assert "side deal" not in seen[0]


@pytest.mark.parametrize("kind", ["expose", "trade"])
def test_an_unclear_matter_commits_nothing(kind, monkeypatch):
    engine = _Engine()
    _run([_prop(kind, "npc:1")], engine, "s6", call=_picker(0), monkeypatch=monkeypatch)
    assert engine.calls == [] and af.take_stash("s6") is None


@pytest.mark.parametrize("props,present", [
    ([_prop("confide", "npc:1")], ("npc:2",)),  # not there
    ([_prop("confide", "npc:1", "npc:2")], ("npc:1", "npc:2")),  # two named
    ([_prop("expose", "npc:1")], ("npc:2",)),  # one listener is not a room
    ([_prop("trade", "npc:2")], ("npc:1",)),  # not there to take it
    ([_pitch("npc:3")], ("npc:1",)),  # not there to hear it
])
def test_nothing_is_committed_when_the_act_cannot_be_made(props, present, monkeypatch):
    engine = _Engine(present=present)
    _run(props, engine, "s7", call=_picker(1), monkeypatch=monkeypatch)
    assert engine.calls == []


def test_a_proposed_alliance_is_formed_once_under_the_players_own_name(monkeypatch):
    engine = _Engine()
    assert _run([_pitch("npc:1", "npc:2", allianceName="Night Shift")], engine, "s8", text="we are the Night Shift", monkeypatch=monkeypatch) is True
    assert engine.calls == [("formAlliance", "Night Shift", ["npc:1", "npc:2"])]
    assert "FORMED" in af.take_stash("s8")["notes"][0]


def test_a_name_the_player_never_wrote_is_not_used_and_a_refusal_is_voiced(monkeypatch):
    engine = _Engine(answer={})
    _run([_pitch("npc:1", allianceName="Invented")], engine, "s9", monkeypatch=monkeypatch)
    assert engine.calls == [("formAlliance", "our alliance", ["npc:1"])]
    assert "NO ALLIANCE" in af.take_stash("s9")["notes"][0]


def test_an_alliance_they_are_already_in_is_not_made_again(monkeypatch):
    engine = _Engine(alliances=[{"id": "a1", "name": "Held", "members": [{"id": "player"}, {"id": "npc:1"}]}])
    _run([_pitch("npc:1")], engine, "s10", monkeypatch=monkeypatch)
    assert engine.calls == [] and "already in one" in af.take_stash("s10")["notes"][0]


def test_the_narrators_and_the_belts_repeat_of_an_act_folds_nothing(monkeypatch):
    from src import agent_loop, orwell_engine, plan_commit
    from src import tool_implementations as ti
    engine = _Engine()
    _run([_prop("confide", "npc:1"), _prop("expose", "npc:1"), _prop("trade", "npc:2"), _pitch("npc:1")], engine, "n-secrets", call=_picker(1), monkeypatch=monkeypatch)
    assert [c[0] for c in engine.calls] == ["confide", "exposeSecret", "tradeSecret", "formAlliance"]

    async def boom(*a, **k):
        raise AssertionError("folded twice")
    for lever in ("confide", "expose_secret", "trade_secret", "form_alliance", "join_alliance"):
        monkeypatch.setattr(orwell_engine, lever, boom)
    for do, args in ((ti.do_confide, '{"npcId":"npc:1"}'), (ti.do_expose_secret, '{"factId":"line:2"}'), (ti.do_trade_secret, '{"toNpcId":"npc:2","factId":"k1"}'),
                     (ti.do_form_alliance, '{"name":"x","members":["npc:1"]}'), (ti.do_join_alliance, '{"inviter":"npc:1"}')):
        assert asyncio.run(do(args, owner="n-secrets"))["exit_code"] == 0
    assert asyncio.run(plan_commit.commit_confide(engine, "n-secrets", "npc:1", "the words")) is None
    assert asyncio.run(agent_loop._auto_alliance("", "", [{"id": "npc:1", "name": "Role One"}], "", "", {}, "n-secrets")) is False
    assert agent_loop._reading_decided("n-secrets", "exposeSecret", ["k1"]) and not agent_loop._reading_decided("n-secrets", "confide", ["npc:2"])
    assert len(engine.calls) == 4
    _run([_prop("talk")], engine, "n-secrets", msg="m2", monkeypatch=monkeypatch)
    assert not agent_loop._reading_decided("n-secrets", "confide", ["npc:1"])  # a new message starts clean
