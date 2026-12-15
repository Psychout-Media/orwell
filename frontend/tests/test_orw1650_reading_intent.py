"""ORW-1650 (ORW-1300 criterion 2): the last two player-intent gates are gone, so what the player MEANS (a plain yes to a standing invitation, going to bed) is the turn's ONE reading's read, never a word list.

The reading is stubbed to the typed result each row's label expects (no model is called), so this proves the path from the reading to the act at unit level; the reading's own precision on the near-miss set is
the live dev run (`reading-nearmiss-requested`, needs a model). Roles only."""
import asyncio
import importlib

import pytest

al = importlib.import_module("src.agent_loop")
af = importlib.import_module("src.act_first")
rt = importlib.import_module("src.reading_turn")

ROSTER = {"npc:k": "Kai Role", "npc:v": "Valerie Role"}
U = "orw1650-user"
NIGHT = {"timeOfDay": "night", "started": True}


def P(kind, ids=(), room=None, **extra):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": "x", "pressed": [], **extra}


def _read(proposals, outcome="read", user=U):
    rt.start_turn(user)
    rt.put(user, "m1", {"outcome": outcome, "proposals": proposals})


@pytest.fixture(autouse=True)
def _clean():
    rt.clear()
    yield
    rt.clear()


# ── bed: the reading's `bed` proposal is the only source ────────────────────────────────────────────────────────────────────────
def test_a_bed_proposal_from_a_real_reading_is_the_bed_intent():
    _read([P("bed")])
    assert al._player_means_bed_now(U) is True and al._reading_says_bed(U) is True
    assert al._forced_tool_choice_for_bedtime(set(), status=NIGHT, tools_sent={"turnIn"}, user=U) == {"type": "function", "function": {"name": "turnIn"}}


@pytest.mark.parametrize("proposals,outcome", [([P("talk")], "read"), ([P("other")], "read"), ([P("move", room="kitchen")], "read"), ([], "read"),
                                                ([P("bed")], "fallback:error"), ([P("bed")], "fallback:timeout")])
def test_no_bed_proposal_or_no_real_reading_is_no_bed_intent(proposals, outcome):
    _read(proposals, outcome)
    assert al._player_means_bed_now(U) is False
    assert al._forced_tool_choice_for_bedtime(set(), status=NIGHT, tools_sent={"turnIn"}, user=U) is None
    assert al._bedtime_held_note(set(), status={"timeOfDay": "evening", "started": True}, user=U) is None


def test_no_reading_at_all_is_no_bed_intent_and_nothing_stale_carries_over():
    assert al._player_means_bed_now(U) is False
    _read([P("bed")])
    rt.start_turn(U)  # the next turn: last turn's reading never stands for it
    assert al._player_means_bed_now(U) is False


def test_the_held_note_needs_the_reading_too():
    _read([P("bed")])
    assert al._bedtime_held_note(set(), status={"timeOfDay": "evening", "started": True}, user=U)
    assert al._bedtime_held_note(set(), status={"timeOfDay": "evening", "started": True}, user="someone-else") is None  # per owner


# ── the near-miss set: the reading's typed read per row's label, through the real act-first fact checks ───────────────────────────────
def _rows():
    import json, os
    here = os.path.dirname(__file__)
    return json.load(open(os.path.join(here, "fixtures", "orw1300_near_misses.json"), encoding="utf-8"))["rows"]


def _proposals_for(row):
    a = row["acts"][0]
    if a["kind"] == "move":
        return [P("move", room=a["room"])]
    if a["kind"] == "bed":
        return [P("bed")]
    if a["kind"] == "search":
        return [P("search", ids=["npc:k"])]
    return [P(a["kind"])]


def _ctx(**kw):
    return {"pending_kind": None, "required_lever": None, "social_hold": False, "room_names": None, "here": "living-room", "people": list(ROSTER.values()), "roster": ROSTER, "sleep_ok": True, **kw}


def test_near_misses_commit_nothing_and_the_controls_commit_through_the_reading():
    rows = _rows()
    wrong, controls = [], []
    for row in rows:
        want = row["acts"][0]["kind"]
        user = f"u-{abs(hash(row['text'])) % 10**6}"
        _read(_proposals_for(row), user=user)
        # the bed intent as the belts see it, and the act-first commit from the same reading
        bed = al._player_means_bed_now(user)
        d = af.decide_from_reading(row["text"], list(al._HOUSE_ROOMS), ctx=_ctx(), proposals=rt.take(user)["proposals"], roster=ROSTER)
        acts = [a[0] for a in d["acts"]]
        if want in ("move", "bed", "search"):
            controls.append((want, acts, bed))
        elif acts or bed:
            wrong.append((row["text"], acts, bed))
    assert wrong == []  # bed and move WRONG COMMITS stay 0
    assert [(w, a) for w, a, _ in controls] == [("move", ["moveTo"]), ("bed", ["turnIn"]), ("search", ["search"])] and [b for *_, b in controls] == [False, True, False]


# ── a plain yes to a standing invitation (ORW-1174): the reading's move after the inviter ───────────────────────────────────────────────
INV = {"id": "npc:k", "name": "Kai Role", "room": "hoh-room", "source": "reply"}


def test_a_move_after_the_inviter_is_the_yes_and_commits_followinvite():
    d = af.decide_from_reading("sure", list(al._HOUSE_ROOMS), ctx=_ctx(invite=INV), proposals=[P("move", ids=["npc:k"])], roster=ROSTER)
    assert [a[0] for a in d["acts"]] == ["followInvite"] and d["outcome"] == "acted"


@pytest.mark.parametrize("proposals", [[P("talk")], [P("talk", unsure="move")], [P("move", ids=["npc:v"])], []])
def test_no_move_after_the_inviter_is_no_yes(proposals):
    # the words are 'sure', 'no thanks', 'go join Valerie' ...: whatever they are, only the reading's typed read can commit, and a talk or another houseguest commits nothing
    d = af.decide_from_reading("sure", list(al._HOUSE_ROOMS), ctx=_ctx(invite=INV), proposals=proposals, roster=ROSTER)
    assert not [a for a in d["acts"] if a[0] == "followInvite"]  # a walk after ANOTHER houseguest is that houseguest's search, never the inviter's follow
    if proposals[:1] != [P("move", ids=["npc:v"])]:
        assert d["acts"] == []


@pytest.mark.parametrize("words", ["nah, maybe later", "no thanks, not now", "maybe, but first I want to check the kitchen", "you go ahead, I'll catch up"])
@pytest.mark.parametrize("proposals", [[P("talk")], []])
def test_a_no_or_a_hedge_to_an_invitation_commits_nothing(words, proposals):
    """ORW-1650 (Coordinator ruling): the refusal/hedge word check on the player's text is gone too. A no or a hedge has to come from the reading: no move proposal, nothing is committed."""
    d = af.decide_from_reading(words, list(al._HOUSE_ROOMS), ctx=_ctx(invite=INV), proposals=proposals, roster=ROSTER)
    assert d["acts"] == []


def test_without_a_reading_no_phrase_list_commits_a_yes():
    """The forced round (no reading) is asked: 'sure' with an invitation standing is no longer committed for it; a model that says noAction commits nothing."""
    calls = []

    async def call(**kw):
        calls.append(kw)
        return [{"name": "noAction", "arguments": {}}]

    d = asyncio.run(af.decide("sure", list(al._HOUSE_ROOMS), ctx=_ctx(invite=INV, sleep_ok=False), fence="", call=call))
    assert calls and d["acts"] == [] and d["outcome"] == "noAction"


def test_the_forced_round_takes_the_models_own_call_not_a_word_veto():
    """ORW-1650 (Coordinator ruling): no refusal/hedge word check on the player's text survives. With no reading, the model round decides from the standing-invitation note (which tells it a no or a hedge is noAction): its followInvite stands, its noAction commits nothing."""
    async def follow(**kw):
        return [{"name": "followInvite", "arguments": {}}]

    async def no(**kw):
        return [{"name": "noAction", "arguments": {}}]

    d = asyncio.run(af.decide("no thanks", list(al._HOUSE_ROOMS), ctx=_ctx(invite=INV, sleep_ok=False), fence="", call=follow))
    assert [a[0] for a in d["acts"]] == ["followInvite"]  # the model's own call is taken as given
    d = asyncio.run(af.decide("nah, maybe later", list(al._HOUSE_ROOMS), ctx=_ctx(invite=INV, sleep_ok=False), fence="", call=no))
    assert d["acts"] == []