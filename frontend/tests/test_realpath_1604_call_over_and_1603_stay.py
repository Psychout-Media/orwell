"""REAL-PATH (ORW-1604 #4456/#4475/#4480/#4487/#4509, ORW-1603 #4431/#4535/#4538/#4594): a private word and a stay plea, read by the stubbed model, validated by the real `reading_call`, disposed by the
real `reading_dispose` and answered by a REAL engine. Roles only. Needs `npm run build`."""
import pytest

pytestmark = pytest.mark.browser  # needs the BUILT engine (dist/main.js): runs in the fe-browser-tests lane, where a missing bundle is red, not a silent skip

import _realpath_reading as rp
from _realpath_reading import prop


@pytest.fixture(scope="module")
def base():
    yield from rp.boot_engine()


def _calls_over_until_accepted(p, make):
    """The houseguest decides (trust, mood: seeded); ask them one at a time until one comes. Returns (partner, the engine's args, its answer)."""
    for partner in p.present():
        p.turn("can I borrow you a minute", make(partner))
        sent = p.sent("askToTalkAlone")
        if sent and sent[0][1]["outcome"] == "accepted":
            return partner, sent[0][0], sent[0][1]
    pytest.fail("positive control: some houseguest comes when asked")


def test_a_private_call_over_takes_the_houseguest_to_a_room_alone_and_names_who_it_is_about(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "co").new_game()
    about = p.present()[0]
    start = p.room()
    partner, args, ans = _calls_over_until_accepted(p, lambda who: [prop("call-over", [who], private=True, privateAbout=about)] if who != about else [prop("talk", [who])])
    assert partner != about and args["private"] is True and args["about"] == [about]  # the typed subject reached the engine as sent
    wa = p.call("whereabouts")
    assert wa["room"] == ans["room"] != start  # the engine moved the two of them
    assert wa["privateTalk"]["with"]["id"] == partner  # and holds the talk as private
    assert about not in [h["id"] for h in wa["present"]]  # the one it is about is not in the room


def test_who_the_word_is_about_is_dropped_when_it_names_the_houseguest_being_called_over(base, monkeypatch):
    """The real validator: an `about` that is the partner themself is not a subject, so the engine is never told one."""
    p = rp.Player(base, monkeypatch, "cx").new_game()
    partner, args, ans = _calls_over_until_accepted(p, lambda who: [prop("call-over", [who], private=True, privateAbout=who)])
    assert "about" not in args and args["private"] is True


def test_a_stay_plea_reaches_the_engine_with_the_houseguests_it_was_made_to_and_a_plea_with_nobody_taking_anyone_away_changes_nothing(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "st").new_game()
    partner = p.present()[2]
    room = p.room()
    p.turn("please stay with me", [prop("talk", [partner], asksToStay=True)])
    args, ans = p.sent("askForPrivacy")[0]
    assert args["npcIds"] == [partner] and args["stay"] is True
    assert ans["outcome"] == "nobody"  # nobody is taking the partner away: the plea moves no one (the engine, not the front end, says so)
    assert p.room() == room and not p.call("whereabouts").get("privateTalk")


def test_an_unsure_stay_plea_never_reaches_the_engine(base, monkeypatch):
    p = rp.Player(base, monkeypatch, "su").new_game()
    p.turn("maybe stay", [prop("talk", [p.present()[2]], asksToStay=True, sure=False)])
    assert p.sent("askForPrivacy") == []
