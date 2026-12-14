"""ORW-1248 slice 4 (answers and deals). A player's yes or no to a deal a houseguest has put to them, and every pitch, ends as an engine outcome before the narrator speaks: accepted, declined, or
(for a pitch no rule fits) recorded in the player's own words. Then the after-reply deal executors are gone. Roles only."""
import asyncio
import importlib
import inspect

import pytest

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
rc = importlib.import_module("src.reading_call")
af = importlib.import_module("src.act_first")
al = importlib.import_module("src.agent_loop")
from test_orw1290_reading_dispose import Eng, P, ROSTER, read  # noqa: E402


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    af.take_stash("u")
    rd.pitch_disposed("u")
    rd.other_recorded("u")


class OfferEng(Eng):
    def __init__(self, answer=None, offer=True):
        super().__init__()
        self.answer = {"accepted": True} if answer is None else answer
        self.offer = offer

    async def get_game_state(self, user=None, **k):
        st = await super().get_game_state(user=user)
        if self.offer:
            st["openDealOffer"] = {"from": {"id": "hg1", "name": "the HOH"}, "terms": "a safety deal"}
        return st

    async def submit_decision(self, decision, user=None, **k):
        self.calls.append(("submit", decision.get("kind"), decision.get("vote")))
        self.offer = False  # answered: the engine closes it
        return self.answer

    async def record_interaction(self, content, with_ids=None, initiator="player", user=None, **k):
        self.calls.append(("record", content, tuple(with_ids or ())))
        return {"id": "e1"}

    async def make_deal(self, with_id, kind, terms, user=None, **k):
        self.calls.append(("makeDeal", with_id, kind))
        return {"id": "d1"}


def go(reading, eng):
    return asyncio.run(rd.dispose_before_narrator("yes", "u", "m1", engine=eng, reading=reading))


def yes(answer="accept", kind="pitch"):
    p = P(kind, ("hg1",), None, "yes, deal")
    p["offerAnswer"] = answer
    return p


def test_validate_keeps_a_closed_offer_answer_even_on_a_bare_yes():
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [
        {"kind": "pitch", "targets": {"ids": ["hg1"]}, "words": "yes", "awaitsYes": False, "offerAnswer": "accept"},
        {"kind": "talk", "targets": {"ids": ["hg1"]}, "words": "no thanks", "offerAnswer": "decline"},
        {"kind": "talk", "targets": {"ids": ["hg1"]}, "words": "hmm", "offerAnswer": "maybe"}]}}]
    out = rc.validate(raw, roster=ROSTER, rooms=["living-room"])
    assert [p.get("offerAnswer") for p in out] == ["accept", "decline", None]


def test_a_yes_to_the_standing_offer_is_submitted_and_told():
    eng = OfferEng({"accepted": True})
    assert go(read(yes("accept")), eng) is True
    assert ("submit", "deal-offer", "accept") in eng.calls
    st = af.take_stash("u")
    assert "ACCEPTED" in st["notes"][0] and st["done"]


def test_a_no_to_the_standing_offer_is_submitted_and_told():
    eng = OfferEng({"declined": True})
    assert go(read(yes("decline")), eng) is True
    assert ("submit", "deal-offer", "decline") in eng.calls
    assert "DECLINED" in af.take_stash("u")["notes"][0]


def test_an_engine_refusal_of_the_answer_stands():
    eng = OfferEng({"refused": True, "reason": "wary"})
    assert go(read(yes("accept")), eng) is True
    st = af.take_stash("u")
    assert "DECLINED" in st["notes"][0] and not st["done"]


def test_no_standing_offer_means_nothing_is_submitted():
    eng = OfferEng(offer=False)
    go(read(yes("accept")), eng)
    assert not any(c[0] == "submit" for c in eng.calls)


def test_a_pitch_no_rule_fits_is_recorded_in_the_players_words():
    eng = OfferEng(offer=False)
    p = P("pitch", ("hg1",), None, "I'll cover your back all week if you cover mine")
    assert go(read(p), eng) is True
    assert ("record", "I'll cover your back all week if you cover mine", ("hg1",)) in eng.calls
    assert "recorded in the game in their own words" in af.take_stash("u")["notes"][0]


def test_the_after_reply_deal_executors_are_gone():
    assert not hasattr(al, "_auto_record_deal") and not hasattr(al, "_auto_answer_deal_offer")
    src = inspect.getsource(al)
    assert '"auto-record-deal"' not in src and '"auto-answer-deal-offer"' not in src and "_want_offer_answer" not in src


class CardEng(OfferEng):
    """A card decision (a nomination, say) owns the turn."""

    async def game_status(self, user=None):
        return {"pending": {"kind": "nominations"}, "timeOfDay": "afternoon", "started": True}


def test_a_failed_reading_leaves_the_offer_open_and_the_next_read_resolves_it():
    eng = OfferEng({"accepted": True})
    assert go(read(yes("accept"), outcome="failed"), eng) is False  # the reading did not run: nothing is submitted, nothing is recorded
    assert eng.offer is True and not any(c[0] in ("submit", "record") for c in eng.calls), "the standing offer neither resolved nor expired: it is stalled, not lost"
    assert go(read(yes("accept")), eng) is True  # the next turn the reading does run
    assert ("submit", "deal-offer", "accept") in eng.calls and eng.offer is False


def test_a_card_decision_owning_the_turn_leaves_the_offer_open_and_the_next_read_resolves_it():
    eng = CardEng({"accepted": True})
    go(read(yes("accept")), eng)
    assert eng.offer is True and not any(c[0] in ("submit", "record", "makeDeal") for c in eng.calls), "the card owns the turn: the offer is stalled, not resolved and not recorded as a scene"
    eng2 = OfferEng({"accepted": True})  # the card is done: the same player's next read answers it
    eng2.offer = eng.offer
    assert go(read(yes("accept")), eng2) is True
    assert ("submit", "deal-offer", "accept") in eng2.calls and eng2.offer is False


def test_a_walk_and_a_new_deal_pitch_in_one_message_records_both():
    """ORW-1629: the move used to swallow the pitch (the pitch path ran only with no move)."""
    eng = OfferEng(offer=False)
    pitch = P("pitch", ("hg1",), None, "a safety deal till the jury")
    pitch["dealKind"] = "safety"
    assert go(read(P("move", room="kitchen"), pitch), eng) is True
    assert ("makeDeal", "hg1", "safety") in eng.calls


def test_the_pitch_beside_a_walk_keeps_the_walks_queued_acts_and_notes():
    """ORW-1629: the pitch's answer used to replace the stash, losing a queued nap, the move result and its notes."""
    eng = OfferEng(offer=False)
    pitch = P("pitch", ("hg1",), None, "a safety deal")
    pitch["dealKind"] = "safety"
    assert go(read(P("move", room="kitchen"), pitch), eng) is True
    st = af.take_stash("u")
    assert any(d[0] == "moveTo" for d in st["done"]) and any(d[0] == "makeDeal" for d in st["done"])
    assert len(st["notes"]) >= 2


def test_a_pitch_to_one_who_was_not_in_earshot_before_the_walk_is_not_struck():
    eng = OfferEng(offer=False)

    async def where(user=None, **k):
        return {"room": "living-room", "present": [{"id": "hg2", "name": "x"}]}
    eng.whereabouts = where
    pitch = P("pitch", ("hg1",), None, "a safety deal")
    pitch["dealKind"] = "safety"
    go(read(P("move", room="kitchen"), pitch), eng)
    assert not [c for c in eng.calls if c[0] == "makeDeal"]


def test_a_pitch_said_after_the_walk_is_heard_by_who_is_there_now():
    eng = OfferEng(offer=False)
    pitch = P("pitch", ("hg1",), None, "a safety deal")
    pitch["dealKind"] = "safety"
    seen = []

    async def where(user=None, **k):
        seen.append(1)
        who = [{"id": "hg2", "name": "x"}] if len(seen) == 1 else [{"id": "hg1", "name": "y"}]  # the old room first; after the walk, hg1 is the one there
        return {"room": "living-room", "present": who}
    eng.whereabouts = where
    go(read(P("move", room="kitchen"), pitch), eng)
    assert [c for c in eng.calls if c[0] == "makeDeal"], "the pitch after the walk reaches the engine"


def test_an_alliance_pitch_beside_a_walk_does_not_raise():
    eng = OfferEng(offer=False)
    pitch = P("pitch", ("hg1", "hg2"), None, "an alliance of us three")
    pitch["socialKind"] = "form-alliance"
    assert go(read(P("move", room="kitchen"), pitch), eng) is True


def test_a_pitch_before_a_search_is_heard_by_who_was_there_when_it_was_said():
    eng = OfferEng(offer=False)
    pitch = P("pitch", ("hg1",), None, "a safety deal")
    pitch["dealKind"] = "safety"
    seen = []

    async def where(user=None, **k):
        seen.append(1)
        return {"room": "living-room", "present": [{"id": "hg1", "name": "x"}] if len(seen) == 1 else [{"id": "hg2", "name": "y"}]}  # hg1 stays behind
    eng.whereabouts = where
    go(read(pitch, P("search", ("hg2",))), eng)
    assert [c for c in eng.calls if c[0] == "makeDeal"], "heard before the search, so it is struck"


def test_a_pitch_said_after_a_search_is_heard_by_who_is_there_after_it():
    """ORW-1629: the order check reads a search as the act that moves the player, not only a move."""
    eng = OfferEng(offer=False)
    pitch = P("pitch", ("hg1",), None, "a safety deal")
    pitch["dealKind"] = "safety"
    seen = []

    async def where(user=None, **k):
        seen.append(1)
        return {"room": "living-room", "present": [{"id": "hg2", "name": "x"}] if len(seen) == 1 else [{"id": "hg1", "name": "y"}]}
    eng.whereabouts = where
    go(read(P("search", ("hg2",)), pitch), eng)
    assert [c for c in eng.calls if c[0] == "makeDeal"], "said after the search: heard by who is there then"
