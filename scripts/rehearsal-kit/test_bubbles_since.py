"""ORW-1747: the kit drivers (daemon.py, a9drive.py, a21_sync_drive.py) found a turn's reply by COUNTING bubbles ("more than before"), which misses a real reply when the
chat switches week chapter and the visible list shrinks (ORW-1744 fixed the same in scripts/live-run/live_short.py). They now use sync_lib.bubbles_since.
Run: python3 -m pytest scripts/rehearsal-kit/test_bubbles_since.py"""
import os, re, sys
import pytest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sync_lib  # noqa: E402


def _b(*t): return [{"txt": x, "done": True} for x in t]


def _old_count_rule(pre, now):
    """What the drivers did before: bs[before:] if len(bs) >= before else bs, and `fresh` = len(bs) > before."""
    before = len(pre)
    return (now[before:] if len(now) >= before else now), len(now) > before


def test_probe_the_old_count_rule_misses_a_reply_at_a_chapter_switch():
    pre = [f"scene {i}" for i in range(40)]
    now = _b("week two opens", "the reply")      # the new chapter shows 2 bubbles where 40 were
    _, fresh = _old_count_rule(pre, now)
    assert fresh is False                          # the old rule never saw a reply arrive (a 240 s timeout)
    assert [x["txt"] for x in sync_lib.bubbles_since(pre, now)] == ["week two opens", "the reply"]


@pytest.mark.parametrize("pre,now,want", [
    ([], ["a"], ["a"]),
    (["a", "b"], ["a", "b", "c"], ["c"]),
    (["a", "b"], ["a", "b"], []),
    (["a", "b"], ["x", "y"], ["x", "y"]),
    (["a", "b", "c"], ["b", "c", "d"], ["d"]),
    (["a", "b"], ["a", "b2", "c"], ["c"]),
])
def test_the_new_bubbles_of_a_turn(pre, now, want):
    assert [x["txt"] for x in sync_lib.bubbles_since(pre, _b(*now))] == want


@pytest.mark.parametrize("f", ["daemon.py", "a9drive.py", "a21_sync_drive.py"])
def test_no_driver_counts_bubbles_any_more(f):
    src = open(os.path.join(HERE, f)).read()
    assert "sync_lib.bubbles_since" in src
    assert not re.search(r"len\(page\.evaluate\(BUB\)\)|bs\[before:\]|len\(bs\) [>=]+ before", src)
