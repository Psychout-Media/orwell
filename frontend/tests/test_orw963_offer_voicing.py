"""ORW-963: how often an open pitch or offer is voiced. Each standing deal offer, vote pitch and alliance pitch is counted once when it first appears and followed for a few replies:
named with an offer cue in one of them => voiced, never => unvoiced. The count is another kind in the ORW-1273 voiced share. Invented names; roles only."""
import importlib

import pytest

ledger = importlib.import_module("src.orwell_sync_ledger")
report = importlib.import_module("src.orwell_accuracy_report")


@pytest.fixture(autouse=True)
def _tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    ledger.clear("p")
    ch = importlib.import_module("routes.chat_helpers")
    ch._OFFERS_FOLLOWED.clear()
    ch._OFFERS_SEEN.clear()
    yield
    ch._OFFERS_FOLLOWED.clear()
    ch._OFFERS_SEEN.clear()


OFFER = {"openDealOffer": {"from": {"id": "n1", "name": "Alpha Seat"}, "kind": "safety", "terms": "no nominating each other", "madeWeek": 2}}
PITCH = {"alliancePitches": [{"id": "al1", "name": "The Porch", "members": [{"id": "n2", "name": "Bravo Desk"}], "youAreFounder": False}]}


def _ch():
    return importlib.import_module("routes.chat_helpers")


def _turn(text, state=None, status=None):
    _ch().note_offers_for_voicing("p", state or {}, status or {})
    _ch().check_offers_voiced("p", text)
    ledger.record_turn("p", session="s1")


def test_an_offer_voiced_on_a_later_reply_counts_once_as_voiced():
    _turn("The kitchen is quiet tonight.", OFFER)
    _turn("Alpha Seat leans over the counter and asks if the deal still stands.", OFFER)
    _turn("Alpha Seat leans over again with the same offer.", OFFER)  # standing offer: already counted, never counted again
    r = ledger.accuracy_report("p")
    assert (r["offersOpened"], r["offersVoiced"], r["offersUnvoiced"], r["offersVoicedRate"]) == (1, 1, 0, 1.0)


def test_a_pitch_never_voiced_in_the_window_is_unvoiced_by_kind_and_lowers_the_voiced_share():
    for _ in range(_ch().OFFER_VOICE_WINDOW):
        _turn("Bravo Desk eats cereal and says nothing about anything.", None, PITCH)
    r = ledger.accuracy_report("p")
    assert (r["offersOpened"], r["offersVoiced"], r["offersUnvoiced"]) == (1, 0, 1)
    assert r["offersUnvoicedByKind"] == {"deal-offer": 0, "vote-pitch": 0, "alliance-pitch": 1}
    assert r["voicedEventsHanded"] == 1 and r["voicedRate"] == 0.0 and r["voicedUnderGoal"] is True
    assert "pitches and offers voiced 0%" in report.format_line("p", "s1", r)


def test_still_inside_the_window_counts_nothing_yet():
    _turn("Nothing happens.", OFFER)
    r = ledger.accuracy_report("p")
    assert (r["offersOpened"], r["offersVoiced"], r["offersUnvoiced"], r["offersVoicedRate"]) == (1, 0, 0, None)
    assert r["voicedRate"] == "not measured"


def test_a_name_alone_or_a_cue_alone_is_not_voicing():
    v = _ch()._offer_voiced
    assert v("The Porch crew want you in on it.", ["Bravo Desk", "The Porch"]) is True
    assert v("Alpha Seat waves. She wants to talk about a deal.", ["Alpha Seat"]) is True
    assert v("Alpha Seat waves from across the yard.", ["Alpha Seat"]) is False
    assert v("Someone mentions a deal.", ["Alpha Seat"]) is False


def test_a_vote_pitch_and_a_deal_offer_are_two_items_and_no_reads_are_added():
    st = dict(OFFER, openVotePitch={"id": "vp1", "from": {"id": "n3", "name": "Charlie Gate"}, "kind": "vote", "terms": "vote out the nominee", "madeWeek": 2})
    items = _ch()._open_offer_items(st, {})
    assert sorted(k for _, k, _n in items) == ["deal-offer", "vote-pitch"]
    src = open(_ch().__file__, encoding="utf-8").read()
    assert "note_offers_for_voicing(user, game_state, _status_for_offers)" in src and "_status_for_offers = _status" in src
