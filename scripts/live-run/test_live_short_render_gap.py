"""ORW-1773: the rig's send() ends a turn early, with a named failure, when the FE stored a reply that the page never showed."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)


def test_assistant_count_reads_both_body_shapes_and_none_when_unreadable():
    rows = [{"role": "user"}, {"role": "assistant"}, {"role": "assistant"}]
    assert ls.assistant_count({"history": rows}) == 2 and ls.assistant_count(rows) == 2
    assert ls.assistant_count({"unreadable": "x"}) is None and ls.assistant_count(None) is None


def test_gap_names_the_failure_only_after_the_grace_with_no_bubble():
    a, note = ls.render_gap(3, 4, False, None, 6)           # the FE stored a reply at 6 s
    assert a == 6 and note is None                           # inside the grace: not yet
    a, note = ls.render_gap(3, 4, False, a, 6 + ls.RENDER_GRACE_SECS)
    assert note == "reply never rendered after 26 s; the FE answered at 6 s"
    assert ls.render_gap(3, 4, True, None, 99)[1] is None    # a bubble is on screen: fine
    assert ls.render_gap(3, 3, False, None, 99) == (None, None)   # nothing stored yet: still just waiting (the 240 s limit bounds it)
    assert ls.render_gap(None, 4, False, None, 99) == (None, None)  # the first read failed: never guess
