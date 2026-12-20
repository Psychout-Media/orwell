"""ORW-1773: the rig's send() ends a turn early, with a named failure, when the FE stored a reply to THIS send that the page never showed."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)

U = lambda t: {"role": "user", "content": t}
A = lambda t: {"role": "assistant", "content": t}


def test_only_replies_after_this_sends_user_row_count():
    h = [U("a"), A("old reply"), U("b")]
    assert ls.replies_after_send({"history": h}, "b") == 0                       # an earlier turn's reply never counts
    assert ls.replies_after_send({"history": h + [A("  "), {"role": "tool", "content": "x"}]}, "b") == 0   # empty / other-role rows never count
    assert ls.replies_after_send(h + [A("new")], "b") == 1
    assert ls.replies_after_send({"history": h}, "zzz") is None and ls.replies_after_send({"unreadable": "x"}, "b") is None   # unknown: detector off


def test_gap_waits_for_the_grace_an_idle_page_and_no_bubble():
    a, note = ls.render_gap(1, False, False, None, 6)        # stored at 6 s
    assert a == 6 and note is None
    assert ls.render_gap(1, False, True, a, 6 + ls.RENDER_GRACE_SECS)[1] is None    # the page still streams: never a gap
    assert ls.render_gap(1, True, False, a, 999)[1] is None                          # a bubble is on screen
    a2, note = ls.render_gap(1, False, False, a, 6 + ls.RENDER_GRACE_SECS)
    assert note == "reply never rendered after %d s; the FE answered at 6 s" % (6 + ls.RENDER_GRACE_SECS)
    assert ls.render_gap(0, False, False, None, 999) == (None, None)                 # nothing stored: just the 240 s wait, as before
    assert ls.render_gap(None, False, False, None, 999) == (None, None)              # unreadable: never guess
