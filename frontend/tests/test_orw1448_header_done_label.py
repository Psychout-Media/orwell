"""ORW-1448: once today's event is over and the next one waits behind its night, the header says so and names what is next ("Veto competition done · veto ceremony tomorrow").

Found in the dev practice season (the header read "Veto competition" on the evening after it, which can read as still running). The header deliberately names TODAY's event (ORW-258, "every event gets its
own day"); only the words change. The two renderers, the status panel row (node, the real sources) and the reply stamp (`_format_game_moment`), must say the same thing. Roles only.
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import tempfile

import pytest

ch = importlib.import_module("routes.chat_helpers")

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(FE, "static", "js")


def _ds(today=None, nxt="veto-ceremony", tomorrow=True, header=None):
    ds = {"headerPhase": header or today or nxt, "next": nxt, "phase": "evening", "due": False, "minutesUntil": 700}
    if today:
        ds["todaysEvent"] = today
    if tomorrow:
        ds["tomorrow"] = True
    return ds


def _stamp(ds, tod="evening", phase="veto-ceremony"):
    return ch._format_game_moment({"started": True, "week": 1, "phase": phase, "timeOfDay": tod, "daySchedule": ds})


def test_the_stamp_says_the_event_is_done_and_names_the_next_one():
    assert _stamp(_ds(today="veto-competition")) == "Week 1 · Veto competition done · veto ceremony tomorrow · Evening"
    assert _stamp(_ds(today="veto-ceremony", nxt="eviction"), phase="eviction") == "Week 1 · Veto ceremony done · eviction night tomorrow · Evening"


def test_the_stamp_is_unchanged_on_the_event_s_own_day_and_without_tomorrow():
    # the next morning: the ceremony's own day, no todaysEvent, no tomorrow flag
    assert _stamp(_ds(today=None, tomorrow=False), tod="morning") == "Week 1 · Veto ceremony · Morning"
    # the ORW-258 day header with no `tomorrow` flag keeps its plain words
    assert _stamp(_ds(today="hoh-competition", nxt="nominations", tomorrow=False), phase="nominations") == "Week 1 · HOH competition · Evening"


def test_the_stamp_needs_the_header_to_name_that_event():
    # the header names something other than today's event (an ORW-705 style override): no "done" claim
    assert "done" not in _stamp(_ds(today="veto-competition", header="premiere"))


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_the_status_panel_row_says_the_same_in_the_real_sources():
    panel = open(os.path.join(JS, "orwellStatusPanel.js"), encoding="utf-8").read()
    labels = panel[panel.index("const PHASE_LABELS"): panel.index("};", panel.index("const PHASE_LABELS")) + 2]

    def fn(name):
        start = panel.index("function " + name + "(")
        i = panel.index("{", start)
        depth = 0
        for j in range(i, len(panel)):
            depth += {"{": 1, "}": -1}.get(panel[j], 0)
            if depth == 0:
                return panel[start:j + 1]
        raise AssertionError(name)

    def run(ds, phase="veto-ceremony"):
        st = {"phase": phase, "_state": {"daySchedule": ds}}
        src = (
            "global.window = {}; require(%s);\n" % json.dumps(os.path.join(JS, "orwellWhen.js"))
            + labels + "\nconst phaseLabel = (p) => PHASE_LABELS[p] || String(p || '').replace(/-/g, ' ');\n"
            + fn("headerPhase") + "\n" + fn("phaseHeaderLabel") + "\n"
            + "console.log(JSON.stringify(phaseHeaderLabel(%s)));\n" % json.dumps(st)
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(src)
            path = f.name
        try:
            out = subprocess.run(["node", path], capture_output=True, text=True, timeout=20)
        finally:
            os.unlink(path)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout.strip().splitlines()[-1])

    assert run(_ds(today="veto-competition")) == "Veto competition done · veto ceremony tomorrow"
    assert run(_ds(today="veto-ceremony", nxt="eviction"), phase="eviction") == "Veto ceremony done · eviction night tomorrow"
    assert run(_ds(today=None, tomorrow=False)) == "Veto ceremony"          # the event's own day: plain
    assert run(_ds(today="hoh-competition", nxt="nominations", tomorrow=False), phase="nominations") == "HOH competition"
