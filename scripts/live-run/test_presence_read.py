"""ORW-1288: the presence-wall share and the movers, read from a run's front-end log (presence_read), and the same numbers in the L3 report (l3_read.log_gates)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import presence_read as pr  # noqa: E402
import l3_read as l3  # noqa: E402


def _oc(rules="-", result="pass"):
    return "INFO src.x: [one-check] findings=1 rules=%s rewrite=0 result=%s check_ms=40 rewrite_ms=0\n" % (rules, result)


def _log(tmp_path, lines):
    p = tmp_path / "fe.log"
    p.write_text("".join(lines))
    return str(p)


def test_the_share_the_shown_count_and_the_movers(tmp_path):
    lines = [_oc()] * 95 + [_oc("presence-wall", "rewritten")] * 3 + [_oc("finale-crown,presence-wall", "plain")] + [_oc("presence-wallish")]
    lines += ["INFO src.presence_movers: [presence-mover] mover=plan-move n=1\n", "[presence-mover] mover=plan-move n=2\n", "[presence-mover] mover=companion-seat n=1\n", "[presence-mover] count failed: X\n"]
    r = pr.read(_log(tmp_path, lines))
    assert (r["checked"], r["presenceWall"], r["presenceWallShown"]) == (100, 4, 1)   # a rule whose name only starts with presence-wall is not counted
    assert r["movers"] == {"companion-seat": 1, "plan-move": 2}
    assert r["judged"] and r["pass"] is False   # 4% is under the bar, but one was shown as the plain line
    assert "4 of 100" in pr.line(r) and "plan-move 2" in pr.line(r)


def test_under_the_bar_and_nothing_shown_passes(tmp_path):
    r = pr.read(_log(tmp_path, [_oc()] * 48 + [_oc("presence-wall", "rewritten")] * 2))
    assert r["rate"] == 0.04 and r["pass"] is True and r["movers"] == {}
    assert "movers: none" in pr.line(r)


def test_at_the_bar_fails(tmp_path):
    assert pr.read(_log(tmp_path, [_oc()] * 38 + [_oc("presence-wall", "rewritten")] * 2))["pass"] is False   # 2 of 40 = 5%: the bar is under 5%


def test_too_few_checked_replies_are_reported_not_judged(tmp_path):
    r = pr.read(_log(tmp_path, [_oc("presence-wall", "rewritten")] * 10))
    assert r["judged"] is False and r["pass"] is None and "reported, not judged" in pr.line(r)


def test_the_l3_report_carries_the_row(tmp_path):
    p = _log(tmp_path, [_oc()] * 60 + ["[presence-mover] mover=ops-regroup n=1\n"])
    rows = [g for g in l3.log_gates(p, {"turns": 60, "sentencesCut": 0}, []) if g["card"] == "ORW-1288"]
    assert len(rows) == 1 and rows[0]["status"] == "pass" and "ops-regroup 1" in rows[0]["value"]


def test_the_one_check_line_shape_is_the_one_the_front_end_writes():
    here = os.path.dirname(os.path.abspath(__file__))
    src = open(os.path.join(here, "..", "..", "frontend", "src", "one_check_turn.py"), encoding="utf-8").read()
    assert '"[one-check] findings=%d rules=%s rewrite=%d result=%s check_ms=%d rewrite_ms=%d"' in src
    src = open(os.path.join(here, "..", "..", "frontend", "src", "presence_movers.py"), encoding="utf-8").read()
    assert '"[presence-mover] mover=%s n=%d"' in src
