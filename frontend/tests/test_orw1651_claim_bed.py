"""ORW-1651: the turn's reading has a claim-bed kind, so a bed claim lands on a turn the reading read.

The reading names the bedroom by meaning (targets.room); the code only checks FACTS (a real bedroom of the house, nothing a card holds, sleep last) and maps it to the engine's `claimBed` lever through
the one commit routine. Whether a bed is free is the engine's own answer at the claim door (it refuses and the narrator voices the refusal); nothing is checked against the player's words. Stubbed model
and engine; roles only; no real model is called."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")
rt = importlib.import_module("src.reading_turn")
rc = importlib.import_module("src.reading_call")
rd = importlib.import_module("src.reading_dispose")

ROSTER = {"hg1": "Kai Lorn", "hg2": "Bravo Reed"}
ROOMS = ["living-room", "kitchen", "bedroom-a", "bedroom-b", "bedroom-c", "bathroom"]
U = "orw1651-user"


def P(kind, ids=(), room=None, **extra):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": "x", "pressed": [], **extra}


def test_the_kind_is_in_the_schema_and_the_game_changing_set():
    enum = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["kind"]["enum"]
    assert "claim-bed" in enum and "claim-bed" in rc.GAME_CHANGING and "claim-bed" in rc.KINDS


def test_the_prompt_defines_it_with_the_near_miss_warning():
    sysmsg = rc.build_messages("x", roster=ROSTER, rooms=ROOMS, here="bedroom-a")[0]["content"]
    assert "claim-bed:" in sysmsg and "who sleeps where" in sysmsg


def test_validate_keeps_the_room_and_drops_a_made_up_one():
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [
        {"kind": "claim-bed", "words": "dibs", "sure": True, "targets": {"room": "bedroom-b"}},
        {"kind": "claim-bed", "words": "dibs", "sure": True, "targets": {"room": "the-moon"}}]}}]
    got = rc.validate(raw, roster=ROSTER, rooms=ROOMS)
    assert [p["targets"]["room"] for p in got] == ["bedroom-b", None]


def test_an_unsure_claim_is_read_as_talk():
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "claim-bed", "words": "this one", "sure": False, "targets": {"room": "bedroom-b"}}]}}]
    got = rc.validate(raw, roster=ROSTER, rooms=ROOMS)
    assert got[0]["kind"] == "talk" and got[0]["unsure"] == "claim-bed"


def _ctx(**k):
    return {"pending_kind": None, "here": "bedroom-a", "people": list(ROSTER.values()), "room_names": None, **k}


def test_calls_from_reading_maps_a_claim_with_a_room_to_the_claimBed_lever():
    got = af.calls_from_reading([P("claim-bed", room="bedroom-b")], ctx=_ctx(), roster=ROSTER)
    assert got == [{"name": "claimBed", "arguments": {"room": "bedroom-b", "kind": "any"}}]
    assert af.calls_from_reading([P("claim-bed")], ctx=_ctx(), roster=ROSTER) == []  # no room named: nothing to claim


def test_the_fact_checks_keep_a_real_bedroom_and_drop_anything_else():
    ok = af.decide_from_reading("dibs on this one", ROOMS, ctx=_ctx(), proposals=[P("claim-bed", room="bedroom-a")], roster=ROSTER)
    assert ok["acts"] == [("claimBed", {"room": "bedroom-a", "kind": "any"})]
    for room in ("kitchen", "bathroom"):  # not a bedroom
        d = af.decide_from_reading("dibs on this one", ROOMS, ctx=_ctx(), proposals=[P("claim-bed", room=room)], roster=ROSTER)
        assert d["acts"] == [] and d["outcome"] == "noAction"
    d = af.decide_from_reading("dibs", ["kitchen"], ctx=_ctx(), proposals=[P("claim-bed", room="bedroom-a")], roster=ROSTER)  # a room this house does not have
    assert d["acts"] == []


def test_a_claim_is_dropped_while_a_card_holds_the_turn():
    d = af.decide_from_reading("dibs on this one", ROOMS, ctx=_ctx(pending_kind="nominate"), proposals=[P("claim-bed", room="bedroom-a")], roster=ROSTER)
    assert d["acts"] == []


def test_the_dispose_path_maps_and_checks_the_claim():
    acts = rd.acts_from([P("claim-bed", room="bedroom-b")], roster=ROSTER, here="bedroom-a")
    assert acts == [("claimBed", {"room": "bedroom-b", "kind": "any"})]
    assert rd.acts_from([P("claim-bed")], roster=ROSTER, here="bedroom-a") is None  # no room: the old paths own the message
    kw = dict(text="dibs", here="bedroom-a", names=None, roster=ROSTER)
    assert rd.checked_acts(acts, **kw) is True
    assert rd.checked_acts([("claimBed", {"room": "kitchen", "kind": "any"})], **kw) is False
    assert rd.checked_acts(acts, pending_kind="nominate", **kw) is False


class Eng:
    def __init__(self):
        self.calls = []
        self.beds = []  # ORW-1659: the structured claim each bed commit carried

    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": "evening", "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "bedroom-a", "present": []}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, max_legs=None, bed=None, **_kw):
        self.calls.append((text, key, skip))
        if bed:
            self.beds.append(bed)
        return {"playerMove": None, "whereabouts": {}}


class Sess:
    endpoint_url = "https://api.deepseek.com"
    model = "deepseek-flash"


class Spy:
    def __init__(self):
        self.seen = []

    async def __call__(self, **k):
        self.seen.append(k)
        return [{"name": "noAction", "arguments": {}}]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ORWELL_ACT_FIRST", "1")
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    rt.clear(U)
    rt.start_turn(U)
    af.take_stash(U)
    pm._DECIDED.discard(U)
    yield
    rt.clear(U)
    rt.start_turn(U)
    af.take_stash(U)


def test_a_read_turn_commits_the_claim_through_the_bed_door_with_no_second_model_round(env):
    rt.put(U, "m1", {"proposals": [P("claim-bed", room="bedroom-b")], "outcome": "read", "latencyMs": 1.0})
    eng, spy = Eng(), Spy()
    owned = asyncio.run(pm.act_first_before_narrator("I'll take the bed by the window", U, "m1", sess=Sess(), engine=eng, call=spy))
    assert owned is True and spy.seen == []
    assert [c[0] for c in eng.calls if c[0].startswith("I take")] == ["I take a bed in bedroom b."]
    assert eng.beds == [{"room": "bedroom-b", "prefer": "any"}]  # ORW-1659: the engine is handed the reading's claim as a claim, not left to read the sentence
    assert af.take_stash(U)["done"][0][0] == "claimBed"


def test_a_claim_in_a_non_bedroom_commits_nothing(env):
    rt.put(U, "m1", {"proposals": [P("claim-bed", room="kitchen")], "outcome": "read", "latencyMs": 1.0})
    eng, spy = Eng(), Spy()
    owned = asyncio.run(pm.act_first_before_narrator("dibs on this one", U, "m1", sess=Sess(), engine=eng, call=spy))
    assert owned is False and spy.seen == [] and not any(c[0].startswith("I take") for c in eng.calls)


# ── the labelled rows (tests/fixtures/orw1651_claim_bed.json): real claims and near misses, roles only ───────────────────────

def _corp():
    import tests._reading_corpus as c
    return c


def test_the_claim_bed_rows_are_labelled_and_role_only():
    rs = _corp().claim_bed_rows()
    claims = [r for r in rs if r["acts"][0]["kind"] == "claim-bed"]
    assert len(claims) >= 8 and len(rs) - len(claims) >= 8
    assert all(r["acts"][0]["room"].startswith("bedroom-") for r in claims)
    assert all(r["acts"][0]["kind"] in ("claim-bed", "swap-bed", "bed-near", "talk", "bed") for r in rs)


def _perfect(rs):
    return [[{"kind": r["acts"][0]["kind"], "targets": {"ids": [], "room": r["acts"][0].get("room")}}] for r in rs]


def test_a_perfect_reading_scores_all_with_no_wrong_claim():
    c = _corp()
    rs = c.claim_bed_rows()
    got = c.claim_bed_score_rows(rs, _perfect(rs))
    assert got["rate"] == 1.0 and got["wrongClaims"] == 0


def test_a_claim_on_a_near_miss_or_in_the_wrong_room_is_a_wrong_claim():
    c = _corp()
    rs = c.claim_bed_rows()
    props = _perfect(rs)
    near = next(i for i, r in enumerate(rs) if r["acts"][0]["kind"] == "talk")
    claim = next(i for i, r in enumerate(rs) if r["acts"][0]["kind"] == "claim-bed")
    props[near] = [{"kind": "claim-bed", "targets": {"ids": [], "room": "bedroom-a"}}]
    props[claim] = [{"kind": "claim-bed", "targets": {"ids": [], "room": "bedroom-x"}}]
    got = c.claim_bed_score_rows(rs, props)
    assert got["wrongClaims"] == 2 and got["wrong"] == [near, claim] or sorted(got["wrong"]) == sorted([near, claim])


def test_the_engine_call_carries_only_a_single_or_double_preference(monkeypatch):
    """ORW-1659: `any` (or anything else) is no preference; the structured claim names the room and, when said, single or double."""
    import asyncio
    from src import orwell_engine as oe
    sent = []

    async def fake_call(name, args, user=None):
        sent.append((name, args))
        return {}
    monkeypatch.setattr(oe, "_call", fake_call)
    asyncio.run(oe.resolve_player_move("x", "k", user="u", bed={"room": "bedroom-a", "prefer": "any"}))
    asyncio.run(oe.resolve_player_move("x", "k", user="u", bed={"room": "bedroom-c", "prefer": "double"}))
    asyncio.run(oe.resolve_player_move("x", "k", user="u"))
    assert sent[0][1]["bed"] == {"kind": "claim", "room": "bedroom-a"}
    assert sent[1][1]["bed"] == {"kind": "claim", "room": "bedroom-c", "prefer": "double"}
    assert "bed" not in sent[2][1]


# ── ORW-1666 (slice 2a): a swap ask and a bed near a houseguest ride the reading as structured asks ─────────────────────────

def test_the_swap_and_near_kinds_are_in_the_schema_and_prompt():
    enum = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["kind"]["enum"]
    sysmsg = rc.build_messages("x", roster=ROSTER, rooms=ROOMS, here="bedroom-a")[0]["content"]
    for k in ("swap-bed", "bed-near"):
        assert k in enum and k in rc.GAME_CHANGING and f"{k}:" in sysmsg


def test_the_dispose_path_maps_a_swap_and_a_near_to_one_houseguest_only():
    assert rd.acts_from([P("swap-bed", ids=["hg1"])], roster=ROSTER, here="bedroom-a") == [("bedAsk", {"who": "hg1", "ask": "swap", "name": "Kai Lorn"})]
    assert rd.acts_from([P("bed-near", ids=["hg2"])], roster=ROSTER, here="bedroom-a") == [("bedAsk", {"who": "hg2", "ask": "near", "name": "Bravo Reed"})]
    assert rd.acts_from([P("swap-bed")], roster=ROSTER, here="bedroom-a") is None  # nobody named
    assert rd.acts_from([P("swap-bed", ids=["hg1", "hg2"])], roster=ROSTER, here="bedroom-a") is None  # two people
    assert rd.acts_from([P("swap-bed", ids=["nobody"])], roster=ROSTER, here="bedroom-a") is None  # not in the house


def test_a_read_swap_turn_hands_the_engine_the_ask_as_a_structured_ask(env):
    rt.put(U, "m1", {"proposals": [P("swap-bed", ids=["hg1"])], "outcome": "read", "latencyMs": 1.0})
    eng, spy = Eng(), Spy()
    owned = asyncio.run(pm.act_first_before_narrator("Kai, can we swap beds?", U, "m1", sess=Sess(), engine=eng, call=spy))
    assert owned is True and spy.seen == []
    assert eng.beds == [{"ask": "swap", "who": "hg1"}]


def test_the_engine_call_sends_the_swap_and_near_kinds(monkeypatch):
    from src import orwell_engine as oe
    sent = []

    async def fake_call(name, args, user=None):
        sent.append((name, args))
        return {}
    monkeypatch.setattr(oe, "_call", fake_call)
    for ask in ("swap", "near"):
        asyncio.run(oe.resolve_player_move("x", None, user=U, bed={"ask": ask, "who": "hg1"}))
    assert [a["bed"] for _n, a in sent] == [{"kind": "swap", "who": "hg1"}, {"kind": "near", "who": "hg1"}]
