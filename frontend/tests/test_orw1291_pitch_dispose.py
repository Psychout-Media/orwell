"""ORW-1291 (TC-3.3 criteria 1 and 2): a pitch the reading found is put to the engine BEFORE the narrator; the engine's refusal stands and the narrator is told. Roles only."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
rc = importlib.import_module("src.reading_call")
af = importlib.import_module("src.act_first")
from test_orw1290_reading_dispose import Eng, P, ROSTER, read  # noqa: E402


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    af.take_stash("u")


def pitch(ids=("hg1",), kind="final-two", words="we take each other to the end"):
    p = P("pitch", ids, None, words)
    if kind:
        p["dealKind"] = kind
    return p


class DealEng(Eng):
    def __init__(self, answer):
        super().__init__()
        self.answer = answer

    async def make_deal(self, with_id, kind, terms, user=None, **k):
        self.calls.append(("makeDeal", with_id, kind))
        return self.answer


def go(reading, eng):
    return asyncio.run(rd.dispose_before_narrator("pitch", "u", "m1", engine=eng, reading=reading))


def test_pitch_from_table():
    f = lambda *p: rd.pitch_from(list(p), roster=ROSTER)
    assert f(pitch())["kind"] == "final-two" and f(pitch())["id"] == "hg1"
    assert f(pitch(kind=None)) is None, "no deal kind: the old paths"
    assert f(pitch(kind="vote", ids=("hg1", "hg2"))) is None, "two counterparties: the old paths"
    assert f(pitch(ids=("nobody",))) is None
    assert f(pitch(), pitch(ids=("hg2",))) is None, "two pitches: the old paths"


def test_validate_keeps_only_a_closed_deal_kind():
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [
        {"kind": "pitch", "targets": {"ids": ["hg1"]}, "words": "x", "dealKind": "final-two"},
        {"kind": "pitch", "targets": {"ids": ["hg1"]}, "words": "x", "dealKind": "blood-oath"},
        {"kind": "talk", "targets": {"ids": ["hg1"]}, "words": "x", "dealKind": "safety"}]}}]
    out = rc.validate(raw, roster=ROSTER, rooms=["living-room"])
    assert out[0]["dealKind"] == "final-two" and "dealKind" not in out[1] and "dealKind" not in out[2]


def test_a_refusal_stands_and_the_narrator_is_told():
    eng = DealEng({"refused": True, "reason": "wary"})
    assert go(read(pitch()), eng) is True
    st = af.take_stash("u")
    assert st["done"] == [] and st["blocked"] and "DECLINED" in st["notes"][0] and "never accept" in st["notes"][0]
    assert ("makeDeal", "hg1", "final-two") in eng.calls


def test_an_accept_is_recorded_and_told():
    eng = DealEng({"id": "d1", "kind": "final-two"})
    assert go(read(pitch()), eng) is True
    st = af.take_stash("u")
    assert st["done"] and not st["blocked"] and "ACCEPTED" in st["notes"][0]


def test_unclear_pitch_or_open_card_leaves_the_old_paths():
    eng = DealEng({"id": "d1"})
    assert go(read(pitch(kind=None)), eng) is False and not any(c[0] == "makeDeal" for c in eng.calls)
    card = DealEng({"id": "d1"})

    async def st(user=None):
        return {"pending": {"kind": "veto-use"}, "timeOfDay": "afternoon", "started": True}
    card.game_status = st
    assert go(read(pitch()), card) is False and not any(c[0] == "makeDeal" for c in card.calls)


def test_an_engine_error_leaves_the_old_paths():
    assert go(read(pitch()), DealEng({"error": "boom"})) is False


def test_the_post_reply_deal_belt_stands_down_once_for_a_disposed_pitch():
    go(read(pitch()), DealEng({"refused": True}))
    assert rd.pitch_disposed("u") is True and rd.pitch_disposed("u") is False, "one-shot per message"


# ORW-1292 (TC-3.4): join an alliance a houseguest offered, or call in a favour owed; one counterparty; the engine's answer stands.
def social(kind, ids=("hg1",)):
    p = P("pitch", ids, None, "yes, I'm in")
    p["socialKind"] = kind
    return p


class SocEng(Eng):
    def __init__(self, join=None, favour=None):
        super().__init__()
        self.join, self.favour = join, favour

    async def join_alliance(self, alliance_id, user=None, inviter=None, **k):
        self.calls.append(("join", inviter))
        return self.join

    async def call_in_favor(self, npc_id, user=None, **k):
        self.calls.append(("favour", npc_id))
        return self.favour


def test_social_validate_keeps_only_closed_kinds():
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [
        {"kind": "pitch", "targets": {"ids": ["hg1"]}, "words": "x", "socialKind": "join-alliance"},
        {"kind": "pitch", "targets": {"ids": ["hg1"]}, "words": "x", "socialKind": "marry"}]}}]
    out = rc.validate(raw, roster=ROSTER, rooms=["living-room"])
    assert out[0]["socialKind"] == "join-alliance" and "socialKind" not in out[1]


def test_join_admitted_and_not_admitted():
    eng = SocEng(join={"id": "a1", "name": "x"})
    assert go(read(social("join-alliance")), eng) is True and ("join", "hg1") in eng.calls
    st = af.take_stash("u")
    assert "JOINED" in st["notes"][0] and st["done"]
    eng = SocEng(join=None)
    assert go(read(social("join-alliance")), eng) is True
    st = af.take_stash("u")
    assert "NOT ADMITTED" in st["notes"][0] and st["blocked"] and not st["done"]


def test_favour_honored_declined_and_none_owed():
    assert go(read(social("favour")), SocEng(favour={"honored": True, "kind": "vote"})) is True and "HONORED" in af.take_stash("u")["notes"][0]
    assert go(read(social("favour")), SocEng(favour={"honored": False})) is True and "NOT HONORED" in af.take_stash("u")["notes"][0]
    assert go(read(social("favour")), SocEng(favour=None)) is False, "no favour owed: the old paths"


def test_two_counterparties_or_none_leave_the_old_paths():
    assert rd.pitch_from([social("favour", ids=("hg1", "hg2"))], roster=ROSTER) is None
    assert rd.pitch_from([social("favour", ids=())], roster=ROSTER) is None


class RoomEng(DealEng):
    def __init__(self, present):
        super().__init__({"id": "d1", "kind": "final-two"})
        self.present = present

    async def whereabouts(self, user=None, **k):
        return {"room": "backyard", "present": self.present}


def test_nothing_is_struck_with_someone_who_has_gone():
    """ORW-1583 (dev week): the Head of Household had walked indoors; the player asked for their word anyway and a deal was filed."""
    for present in ([{"id": "hg2"}], [{"id": "hg1", "outOfEarshot": True}], []):
        eng = RoomEng(present)
        assert go(read(pitch()), eng) is True, "the later makeDeal paths stand down too"
        st = af.take_stash("u")
        assert not any(c[0] == "makeDeal" for c in eng.calls), present
        assert st["done"] == [] and st["blocked"] and "not here" in st["notes"][0] and "no deal exists" in st["notes"][0]


def test_with_them_there_the_pitch_is_put_to_the_engine():
    eng = RoomEng([{"id": "hg1"}])
    assert go(read(pitch()), eng) is True and ("makeDeal", "hg1", "final-two") in eng.calls
    af.take_stash("u")


class TermEng(RoomEng):
    async def make_deal(self, with_id, kind, terms, user=None, **k):
        self.calls.append(("term", k.get("term")))
        return self.answer


def test_a_named_length_reaches_the_engine():
    """ORW-1583 (dev week): "this week" deals still read open after the eviction, because no length was ever sent."""
    for weeks, want in ((1, {"weeks": 1}), (None, None)):
        raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "pitch", "targets": {"ids": ["hg1"]}, "words": "x", "dealKind": "safety", **({"weeks": weeks} if weeks else {})}]}}]
        eng = TermEng([{"id": "hg1"}])
        assert go(read(*rc.validate(raw, roster=ROSTER, rooms=["living-room"])), eng) is True
        assert ("term", want) in eng.calls
        af.take_stash("u")
