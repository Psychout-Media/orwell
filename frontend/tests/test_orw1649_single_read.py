"""ORW-1649: act-first takes its answer from the turn's ONE reading call; the second serial model round before the narrator goes.

On a turn the reading read, `act_first_before_narrator` builds act-first's tool calls from the reading's proposals and checks them on FACTS only (Coordinator ruling, option A: `validate_calls(words=False)`:
a real room of the house, a houseguest on the roster, sleep last, the board), then the same engine commit. The reading's own commits (`reading_dispose.checked_acts`) take the same fact checks. Nothing is
checked against the player's words on either path: what the player meant is the reading's read. Its own forced model round (`act_first.decide`) is not awaited. A turn with no reading, or one whose
reading failed (other than a timeout), keeps today's floor (the forced round); a timed-out reading goes straight to the engine's text parser.

THE GATE for near-misses ("I slept badly", "I'm not going anywhere") is the reading's precision on the dev near-miss set (`reading-nearmiss-requested`): bed wrong commits must be 0. Here the reading reads them
as talk / other and nothing is committed. Stubbed model and engine; roles only; no real model is called."""
import asyncio
import importlib
import inspect
import json
import pathlib

import pytest

importlib.import_module("src.agent_tools")
af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")
rt = importlib.import_module("src.reading_turn")
ti = importlib.import_module("src.tool_implementations")

SRC = pathlib.Path(__file__).resolve().parents[1]
ROSTER = {"hg1": "Kai Lorn", "hg2": "Bravo Reed"}
U = "orw1649-user"


def P(kind, ids=(), room=None, **extra):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": "x", "pressed": [], **extra}


class Eng:
    """A started game with no card open; the player is in the living room."""

    def __init__(self, tod="night", here="living-room"):
        self.calls, self.tod, self.here = [], tod, here

    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": self.tod, "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": self.here, "present": []}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, max_legs=None, bed=None, **_kw):
        self.calls.append((text, key, skip))
        return {"playerMove": None, "whereabouts": {}, "search": {"target": "x", "outcome": "found", "legs": [1]}}


class Sess:
    endpoint_url = "https://api.deepseek.com"
    model = "deepseek-flash"


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ORWELL_ACT_FIRST", "1")
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    rt.clear(U)
    rt.start_turn(U)
    af.take_stash(U)
    pm._DECIDED.discard(U)
    moved = []

    async def fake_move(content, owner=None):
        room = json.loads(content)["room"]
        moved.append(room)
        return {"output": json.dumps({"room": room}), "exit_code": 0}

    monkeypatch.setattr(ti, "do_move_to", fake_move)
    yield moved
    rt.clear(U)
    rt.start_turn(U)
    af.take_stash(U)


class Spy:
    """The act-first model stub: records every call. On a read turn it must never be awaited."""

    def __init__(self, answer=None):
        self.seen, self.answer = [], answer if answer is not None else [{"name": "noAction", "arguments": {}}]

    async def __call__(self, **k):
        self.seen.append(k)
        return self.answer


def _turn(text, props, *, eng=None, outcome="read", spy=None):
    """One read turn: the reading is stored for this message (as `read_before_narrator` would), then act-first's slot runs."""
    eng = eng or Eng()
    spy = spy or Spy()
    if props is not None:
        rt.put(U, "m1", {"proposals": props, "outcome": outcome, "latencyMs": 1.0})
    owned = asyncio.run(pm.act_first_before_narrator(text, U, "m1", sess=Sess(), engine=eng, call=spy))
    return owned, eng, spy


# ── (1) a plain act the reading proposed is committed as the old forced round would have, with NO act-first model call ──────────
def test_a_move_the_reading_proposed_commits_with_no_act_first_model_call(env):
    owned, eng, spy = _turn("I head to the kitchen", [P("move", room="kitchen")])
    assert owned is True and env == ["kitchen"] and spy.seen == []
    assert af.take_stash(U)["done"] == [("moveTo", {"room": "kitchen"}, True)]


def test_a_move_then_a_search_the_reading_proposed_commit_in_order_with_no_model_call(env):
    owned, eng, spy = _turn("I go to the kitchen. I'm looking for Kai", [P("move", room="kitchen"), P("search", ids=["hg1"])])
    assert owned is True and spy.seen == [] and env == ["kitchen"]
    assert any(c[0] == "I look for Kai Lorn." for c in eng.calls)


def test_a_search_by_name_the_reading_proposed_commits_with_no_model_call(env):
    owned, eng, spy = _turn("I go looking for Kai", [P("search", ids=["hg1"])])
    assert owned is True and spy.seen == [] and any(c[0] == "I look for Kai Lorn." for c in eng.calls)


def test_a_bed_the_reading_proposed_rides_to_the_loop_as_turnIn_with_no_model_call(env, monkeypatch):
    owned, _eng, spy = _turn("ok I'm going to sleep now", [P("bed")], eng=Eng("night"))
    assert owned is True and spy.seen == [] and af.take_stash(U)["pending"] == [("turnIn", {})]


def test_an_advance_the_reading_proposed_takes_the_lever_the_game_waits_on(env, monkeypatch):
    from routes import chat_helpers as ch
    monkeypatch.setitem(ch._LAST_FRAMED_REQUIRED_LEVER, U, "advanceGame")
    owned, _eng, spy = _turn("let's keep going", [P("advance")])
    assert owned is True and spy.seen == [] and af.take_stash(U)["pending"] == [("advance", {"lever": "advanceGame"})]


def test_a_call_over_is_no_act_first_act_the_summon_rule_owns_it(env):
    owned, eng, spy = _turn("Kai, come here", [P("call-over", ids=["hg1"])])
    assert owned is False and spy.seen == [] and env == []


# ── (2) talk / other commit nothing, and no model call is made ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("kind", ["talk", "ask", "other", "pitch", "promise"])
def test_speech_and_other_commit_nothing_and_make_no_model_call(env, kind):
    owned, eng, spy = _turn("we should stick together, you know?", [P(kind, ids=["hg1"])])
    assert owned is False and spy.seen == [] and env == [] and not any(c[2] is None and "look for" in c[0] for c in eng.calls)
    assert af.take_stash(U)["outcome"] == "noAction"


def test_talk_beside_a_move_does_not_cancel_the_move(env):
    owned, _eng, spy = _turn("see you later, I'm off to the kitchen", [P("talk", ids=["hg1"]), P("move", room="kitchen")])
    assert owned is True and env == ["kitchen"] and spy.seen == []


# ── (3) near-misses: the reading reads them as talk / other, and nothing is committed (the precision is the reading's; the dev near-miss set is the gate) ──────────
@pytest.mark.parametrize("text,props", [
    ("I slept badly", [P("talk")]),
    ("I slept badly", [P("other")]),
    ("I'm not going anywhere", [P("talk")]),
    ("I'm not going anywhere", [P("other")]),
])
def test_near_misses_the_reading_reads_as_talk_or_other_commit_nothing(env, text, props):
    owned, eng, spy = _turn(text, props, eng=Eng("night"))
    assert owned is False and spy.seen == [] and env == []
    st = af.take_stash(U)
    assert st is not None and st["done"] == [] and st["pending"] == []


def test_sleep_is_always_the_last_act(env):
    owned, _eng, spy = _turn("bed, then the kitchen", [P("bed"), P("move", room="kitchen")], eng=Eng("night"))
    assert owned is False and spy.seen == [] and env == []


def test_a_bed_the_board_does_not_allow_is_dropped_on_the_act_first_path(env):
    owned, _eng, spy = _turn("ok I'm going to sleep now", [P("bed")], eng=Eng("afternoon"))
    assert owned is False and spy.seen == [] and af.take_stash(U)["pending"] == []


def test_a_search_for_someone_not_on_the_roster_is_dropped(env):
    owned, eng, spy = _turn("find Zed", [P("search", ids=["npc:nobody"])])
    assert owned is False and spy.seen == [] and eng.calls == []


# ── (4) the floor: no reading, or one that did not come back, keeps today's forced round ─────────────────────────────────────────
def test_a_reading_that_timed_out_is_never_followed_by_the_forced_round(env):
    spy = Spy([{"name": "moveTo", "arguments": {"rooms": ["kitchen"]}}])
    owned, eng, spy = _turn("I go to the kitchen", [P("talk")], outcome="fallback:timeout", spy=spy)
    assert spy.seen == [] and owned is False and env == []  # False: the caller's engine text parser reads the message, with no second 6 s round


@pytest.mark.parametrize("outcome", ["fallback:error", "fallback:empty", "fallback:unsupported"])
def test_a_reading_that_did_not_come_back_keeps_the_forced_round(env, outcome):
    spy = Spy([{"name": "moveTo", "arguments": {"rooms": ["kitchen"]}}])
    owned, _eng, spy = _turn("I go to the kitchen", [P("talk")], outcome=outcome, spy=spy)
    assert len(spy.seen) == 1 and owned is True and env == ["kitchen"]


def test_no_reading_this_turn_keeps_the_forced_round(env):
    spy = Spy([{"name": "moveTo", "arguments": {"rooms": ["kitchen"]}}])
    owned, _eng, spy = _turn("I go to the kitchen", None, spy=spy)
    assert len(spy.seen) == 1 and owned is True and env == ["kitchen"]


def test_last_turns_reading_never_stands_for_this_one(env):
    rt.put(U, "m0", {"proposals": [P("move", room="kitchen")], "outcome": "read", "latencyMs": 1.0})
    rt.start_turn(U)  # a new message: nothing read for it yet
    spy = Spy()
    owned = asyncio.run(pm.act_first_before_narrator("I go to the kitchen", U, "m1", sess=Sess(), engine=Eng(), call=spy))
    assert len(spy.seen) == 1 and owned is False and env == []


def test_a_failed_forced_round_on_the_floor_still_commits_nothing(env):
    async def boom(**k):
        raise RuntimeError("down")

    eng = Eng("afternoon")
    assert asyncio.run(pm.act_first_before_narrator("I go to the kitchen", U, "m1", sess=Sess(), engine=eng, call=boom)) is False
    assert eng.calls == [] and env == []


# ── (5) structural: on a read turn act_first.decide's model call is not awaited; the baseline keeps using decide ─────────────────
def test_a_read_turn_never_awaits_act_first_decide(env, monkeypatch):
    hits = []

    async def no_decide(*a, **k):
        hits.append(1)
        raise AssertionError("act_first.decide must not run on a read turn")

    monkeypatch.setattr(af, "decide", no_decide)
    owned, _eng, _spy = _turn("I head to the kitchen", [P("move", room="kitchen")])
    assert owned is True and hits == []


def test_the_slot_source_takes_the_reading_before_the_forced_round():
    src = inspect.getsource(pm.act_first_before_narrator)
    i_read, i_from, i_decide = src.index("turn_was_read"), src.index("af.decide_from_reading("), src.index("await af.decide(")
    assert i_read < i_from < i_decide
    assert "if reading is not None:" in src[:i_decide]  # the forced round sits in the else branch: it runs only with no reading


def test_decide_from_reading_is_not_a_coroutine_and_calls_no_model():
    assert not inspect.iscoroutinefunction(af.decide_from_reading)
    assert "call" not in inspect.signature(af.decide_from_reading).parameters


def test_reading_baseline_still_measures_through_decide():
    rb = importlib.import_module("src.reading_baseline")
    spy = Spy([{"name": "moveTo", "arguments": {"rooms": ["kitchen"]}}])
    out = asyncio.run(rb.read("I go to the kitchen", call=spy, names=["Role One"], rooms=["kitchen", "living-room"], here="living-room", fence=""))
    assert len(spy.seen) == 1 and out["proposals"][0]["kind"] == "move" and out["proposals"][0]["targets"]["room"] == "kitchen"


# ── calls_from_reading, pure ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_calls_from_reading_maps_each_kind():
    ctx = {"pending_kind": None, "people": list(ROSTER.values()), "sleep_ok": True, "required_lever": "advanceGame"}
    calls = af.calls_from_reading([P("move", room="kitchen"), P("search", ids=["hg1"]), P("talk"), P("bed")], ctx=ctx, roster=ROSTER)
    assert [c["name"] for c in calls] == ["moveTo", "search", "turnIn"]
    assert af.calls_from_reading([P("advance")], ctx=ctx, roster=ROSTER) == [{"name": "advance", "arguments": {"lever": "advanceGame"}}]
    assert af.calls_from_reading([P("advance")], ctx={**ctx, "required_lever": None}, roster=ROSTER) == []
    assert af.calls_from_reading([P("search", ids=["hg1", "hg2"])], ctx=ctx, roster=ROSTER) == []  # two people: no single search


def test_calls_from_reading_follows_a_standing_invitation():
    inv = {"id": "hg1", "name": "Kai Lorn", "room": "backyard", "source": "ask"}
    ctx = {"pending_kind": None, "people": list(ROSTER.values()), "invite": inv, "roster": ROSTER}
    assert af.calls_from_reading([P("move", ids=["hg1"])], ctx=ctx, roster=ROSTER) == [{"name": "followInvite", "arguments": {}}]
    d = af.decide_from_reading("I trail Kai out the door", ["backyard", "living-room"], ctx={**ctx, "here": "living-room"}, proposals=[P("move", ids=["hg1"])], roster=ROSTER)
    assert d["acts"] == [("followInvite", {"id": "hg1", "room": "backyard", "source": "ask"})]


# ── the reading's OWN commits (reading_dispose) go through the same validators: one rule on both paths ─────────────────────────────
rd = importlib.import_module("src.reading_dispose")


def _both(text, props, *, tod="night"):
    """(dispose_owned, act_first_owned, moved rooms, engine calls, the turn's stash) for one read message: the dispose path first, then (only when it did not own it) act-first's slot, as the turn runs them."""
    eng = Eng(tod)
    spy = Spy()
    reading = {"proposals": props, "outcome": "read", "latencyMs": 1.0}
    rt.put(U, "m1", reading)
    owned = asyncio.run(rd.dispose_before_narrator(text, U, "m1", engine=eng, reading=reading))
    af_owned = None
    if not owned:
        af_owned = asyncio.run(pm.act_first_before_narrator(text, U, "m1", sess=Sess(), engine=eng, call=spy))
    assert spy.seen == []
    return owned, af_owned, eng, af.take_stash(U)


@pytest.mark.parametrize("text,props", [
    ("I slept badly", [P("talk")]),          # row 118: how they slept is no bed; the reading reads it so (the dev near-miss set is the gate)
    ("I'm not going anywhere", [P("other")]),
])
def test_near_misses_read_as_talk_or_other_commit_nothing_on_either_path(env, text, props):
    owned, af_owned, eng, st = _both(text, props)
    assert owned is False and af_owned is False and env == []
    assert not (st and (st.get("done") or st.get("pending")))


def test_checked_acts_checks_facts_never_the_players_words():
    kw = dict(here="living-room", names=None, roster=ROSTER)
    assert rd.checked_acts([("moveTo", {"room": "kitchen"})], text="I go grab a snack from the fridge", **kw) is True  # ORW-1347: a room by meaning stands
    assert rd.checked_acts([("search", {"who": "Kai Lorn"})], text="somebody get me Kai", **kw) is True  # ORW-1186
    assert rd.checked_acts([("turnIn", {})], text="shutting my eyes until morning", **kw) is True  # ORW-1187 (the board was applied before)
    assert rd.checked_acts([("moveTo", {"room": "kitchen"}), ("turnIn", {})], text="x", **kw) is True
    assert rd.checked_acts([("turnIn", {}), ("moveTo", {"room": "kitchen"})], text="x", **kw) is False  # sleep is last
    assert rd.checked_acts([("moveTo", {"room": "the-moon"})], text="x", **kw) is False  # not a room of the house
    assert rd.checked_acts([("search", {"who": "Nobody Known"})], text="x", **kw) is False  # not on the roster
    assert rd.checked_acts([("moveTo", {"room": "backyard"})], text="x", company="backyard", **kw) is True
    assert rd.checked_acts([("nap", {"hours": 2.0})], text="x", **kw) is True


def test_a_room_by_meaning_commits_on_the_dispose_path(env):
    owned, _af_owned, _eng, _st = _both("I go grab a snack from the fridge", [P("move", room="kitchen")])
    assert owned is True and env == ["kitchen"]


def test_a_room_by_meaning_commits_on_the_act_first_path(env):
    owned, af_owned, _eng, _st = _both("the fridge, then out by the pool", [P("move", room="kitchen"), P("move", room="lounge")])
    assert owned is False and af_owned is True and env == ["kitchen", "lounge"]


@pytest.mark.parametrize("text,props,check", [
    ("I head to the kitchen", [P("move", room="kitchen")], "move"),
    ("ok, I'm going to sleep now", [P("bed")], "bed"),
    ("I'm off looking for Kai", [P("search", ids=["hg1"])], "search"),
])
def test_plain_controls_still_commit_on_the_dispose_path(env, text, props, check):
    owned, af_owned, eng, st = _both(text, props)
    assert owned is True and af_owned is None
    if check == "move":
        assert env == ["kitchen"]
    elif check == "bed":
        assert st["pending"] == [("turnIn", {})]
    else:
        assert any(c[0] == "I look for Kai Lorn." for c in eng.calls)


@pytest.mark.parametrize("text,props,check", [
    ("I head to the kitchen and then the backyard", [P("move", room="kitchen"), P("move", room="backyard")], "moves"),  # two moves: dispose leaves it, act-first commits
    ("ok, I'm going to sleep now", [P("bed"), P("call-over", ids=["hg1"], room="backyard")], "bed"),
    ("I go to the kitchen. I'm looking for Kai", [P("move", room="kitchen"), P("search", ids=["hg1"])], "search"),
])
def test_plain_controls_still_commit_on_the_act_first_path(env, text, props, check):
    owned, af_owned, eng, st = _both(text, props)
    assert owned is False and af_owned is True
    if check == "moves":
        assert env == ["kitchen", "backyard"]
    elif check == "bed":
        assert st["pending"] == [("turnIn", {})]
    else:
        assert env == ["kitchen"] and any(c[0] == "I look for Kai Lorn." for c in eng.calls)
