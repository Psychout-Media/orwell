"""ORW-1760 / ORW-1761: the kit scores the reply the player just got, never the scrollback again.

A kit week (12-20) failed T13 twice for one "past midnight" sentence and failed C5 on an eviction-night turn for the pre-veto nominees: that turn's capture
had taken in the whole chat (27 bubbles, 29k characters) after the last bubble seen before the send was gone from the screen, so earlier replies were judged
again. Two fixes, each pinned here: the capture anchors on the last bubble still on screen from before the send, and the scorer removes earlier turns'
recorded replies from a turn's text. Also pinned: "past/after midnight" is a part of the day (Ryne's 12-06 ruling on ORW-1530), fine in the small hours and a
T13b finding at any other game time; "at midnight" stays a clock point. Roles only.
"""
import importlib.util
import pathlib
import sys

import pytest

_p = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "live-run" / "live_short.py"
if str(_p.parent) not in sys.path:
    sys.path.insert(0, str(_p.parent))   # score() reads the clock through live_compare, which sits beside live_short
_spec = importlib.util.spec_from_file_location("live_short_orw1760", _p)
ls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ls)

PAD = " The room is quiet and the evening goes on around the player, with the usual small talk drifting between the couches and the kitchen."


def _turn(label, text, **kw):
    t = {"label": label, "msg": "x", "secs": 10, "phase": "eviction", "clock": "8:00pm, Day 6", "ds": None, "text": text, "settled": True, "timed_out": False,
         "new_bubbles": 1, "nominees": [], "room_start": [], "room_end": [], "inside": None}
    t.update(kw)
    return t


def _score(turns):
    checks = []
    ls.score(turns, checks, lambda cid, ok, detail, severity="fail": checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail}), 120)
    return {c["id"]: c for c in checks}


@pytest.mark.parametrize("pre,now,want", [
    (["a", "b", "card"], ["a2", "b", "r"], ["r"]),          # the last bubble before the send cleared and the first was re-rendered: after the last one still here
    (["x", "a", "b", "card"], ["a", "b", "r1", "r2"], ["r1", "r2"]),  # the window also dropped its oldest bubble
    (["a", "b"], ["x", "y"], ["x", "y"]),                  # a new week chapter: nothing from before is on screen, all of it is new (unchanged)
    (["a", "b", "c"], ["b", "c", "d"], ["d"]),             # unchanged: after the last bubble seen before
    (["x", "a", "L", "card"], ["a", "L", "r", "L"], ["r", "L"]),  # review 12-20: a recurring line among the new bubbles is not the anchor
    (["x", "a", "L", "card"], ["a", "L", "r", "a", "L"], ["r", "a", "L"]),  # nor is a repeated pair after the reply
])
def test_the_capture_anchors_on_the_last_bubble_still_on_screen(pre, now, want):
    got = ls.bubbles_since(pre, [{"txt": t, "done": True} for t in now])
    assert [x["txt"] for x in got] == want


def test_a_turn_that_carries_the_scrollback_is_not_failed_for_the_old_board():
    noms = _turn("noms-1", "The nominees are First Nominee and Second Nominee, and the room goes still." + PAD, phase="nominations", nominees=["First Nominee", "Second Nominee"])
    later = "Second Nominee and Replacement Nominee are on the block now, and the whole room knows it." + PAD
    evict = _turn("evict-5", noms["text"] + "\n" + later, nominees=["Second Nominee", "Replacement Nominee"], new_bubbles=27)
    got = _score([noms, evict])
    assert got["C5-nominee-names[noms-1]"]["ok"]
    assert got["C5-nominee-names[evict-5]"]["ok"], got["C5-nominee-names[evict-5]"]["detail"]


def test_a_wrong_board_in_the_newest_reply_still_fails():
    noms = _turn("noms-1", "The nominees are First Nominee and Second Nominee, and the room goes still." + PAD, phase="nominations", nominees=["First Nominee", "Second Nominee"])
    evict = _turn("evict-5", noms["text"] + "\nFirst Nominee and Second Nominee are on the block tonight." + PAD, nominees=["Second Nominee", "Replacement Nominee"])
    assert not _score([noms, evict])["C5-nominee-names[evict-5]"]["ok"]


def test_one_clock_phrase_is_scored_once_not_again_on_every_later_turn():
    cer = _turn("cer-3", "The house at 2:15 is fifteen people breathing and nobody talking." + PAD, phase="veto-ceremony", clock="4:14am, Day 5")
    evict = _turn("evict-5", cer["text"] + "\nThe living room fills up for the vote." + PAD)
    got = _score([cer, evict])
    assert not got["T13-zero-clocks[cer-3]"]["ok"]
    assert got["T13-zero-clocks[evict-5]"]["ok"], got["T13-zero-clocks[evict-5]"]["detail"]


def test_past_midnight_is_a_part_of_the_day_that_must_fit_the_game_clock():
    night = _score([_turn("cer-3", "The house past midnight is fifteen people breathing." + PAD, clock="4:14am, Day 5")])
    assert night["T13-zero-clocks[cer-3]"]["ok"] and "T13b-part-of-day[cer-3]" not in night
    evening = _score([_turn("e-1", "It is well past midnight and the house is asleep." + PAD, clock="8:30pm, Day 5")])
    assert evening["T13-zero-clocks[e-1]"]["ok"] and not evening["T13b-part-of-day[e-1]"]["ok"]
    point = _score([_turn("e-2", "We meet in the yard at midnight, nobody else." + PAD, clock="4:14am, Day 5")])
    assert not point["T13-zero-clocks[e-2]"]["ok"], "a clock point stays a finding"


def test_short_card_texts_are_not_stripped():
    assert ls.newest_reply("Locked in. The room waits.", ["Locked in."]) == "Locked in. The room waits."


def test_three_turns_of_scrollback_strip_every_earlier_reply():
    """Review 12-20: with three turns that each carry the scrollback, the middle turn's reply must not be judged again on the third."""
    a = _turn("cer-3", "The ceremony room is quiet and the chairs are set out in a row." + PAD, clock="4:14am, Day 5")
    b_own = "Later the house hears the result at 2:15 and goes to bed." + PAD
    b = _turn("evict-4", a["text"] + "\n" + b_own, clock="4:14am, Day 5")
    c = _turn("evict-5", b["text"] + "\nThe living room fills up for the vote." + PAD)
    got = _score([a, b, c])
    assert not got["T13-zero-clocks[evict-4]"]["ok"]
    assert got["T13-zero-clocks[evict-5]"]["ok"], got["T13-zero-clocks[evict-5]"]["detail"]


def test_a_reply_that_is_only_an_earlier_reply_is_kept_not_emptied():
    first = "The whole house gathers in the kitchen and the talk turns to the vote." + PAD
    turns = ls.own_replies([_turn("t-1", first), _turn("t-2", first)])
    assert turns[1]["text"] == first
    card = ls.own_replies([_turn("t-1", first), _turn("t-2-card", first, new_bubbles=0)])
    assert card[1]["text"] == "", "a card that drew no narration is not scored on the scrollback"


def test_a_short_own_reply_goes_with_its_turn_and_a_rerendered_neighbour_keeps_the_last_anchor():
    a = _turn("t-1", "The ceremony room is quiet and the chairs are set out in a row." + PAD)
    b = _turn("t-2", a["text"] + "\nIt is 2:15am, lights out.")
    c = _turn("t-3", b["text"] + "\nThe living room fills up for the vote." + PAD)
    got = ls.own_replies([a, b, c])
    assert "2:15" not in got[2]["text"]
    short = _turn("t-2b", "It is 2:15am, lights out.")
    d = _turn("t-3b", short["text"] + "\nThe living room fills up for the vote." + PAD)
    got = ls.own_replies([a, short, d])
    assert "2:15" not in got[2]["text"], "a short reply captured alone is stripped from the start of the next turn"
    # a recurring line among the new bubbles never swallows the reply (old bubbles captured too are stripped by content instead)
    got = ls.bubbles_since(["x", "a", "L", "card"], [{"txt": t, "done": True} for t in ["a2", "L", "r", "L"]])
    assert [x["txt"] for x in got] == ["r", "L"]


def test_a_card_on_a_new_view_with_nothing_new_is_not_scored_on_the_scrollback():
    first = "The nominees are on the block and the whole house is watching them." + PAD
    second = "The veto meeting is called and the house files into the living room." + PAD
    card = _turn("cer-card", first + "\n" + second, new_bubbles=27)
    got = ls.own_replies([_turn("t-1", first), _turn("t-2", second), card])
    assert got[2]["text"] == ""
