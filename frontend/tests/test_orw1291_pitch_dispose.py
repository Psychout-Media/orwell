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
