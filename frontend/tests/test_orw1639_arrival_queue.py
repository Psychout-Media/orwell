"""ORW-1639: while the premiere entrances run and the player is still outside, the premiere panel shows the player's own place in the arrival queue
("You're next to walk in" / "You walk in 9th of 16 · 3 more before you"), from the engine's entrance view only (playerPosition, index, total); it is gone once the player is inside.

The helper runs in node against the real, unmodified `orwellWhen.js`; the panel wiring is checked in its source. Never a name of who is still to come. Roles only.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

import pytest

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(FE, "static", "js")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _queue(entrance):
    src = ("global.window = {}; require(%s);\n" % json.dumps(os.path.join(JS, "orwellWhen.js"))
           + "console.log(JSON.stringify(window.OrwellWhen.arrivalQueue(%s)));\n" % json.dumps({"premiere": {"entrance": entrance}}))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    try:
        out = subprocess.run(["node", path], capture_output=True, text=True, timeout=20)
    finally:
        os.unlink(path)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def _ent(**over):
    e = {"stage": "entrances", "playerInside": False, "playerPosition": 9, "index": 5, "total": 16, "insideCount": 5, "headcount": "5 of 16 are inside", "arrivedNames": []}
    e.update(over)
    return e


def test_the_player_outside_sees_their_place_and_how_many_go_first():
    assert _queue(_ent()) == "You walk in 9th of 16 · 3 more before you"
    assert _queue(_ent(playerPosition=2, index=0)) == "You walk in 2nd of 16 · 1 more before you"
    assert _queue(_ent(playerPosition=13, index=1)) == "You walk in 13th of 16 · 11 more before you"


def test_the_line_counts_down_to_the_players_own_entrance():
    lines = [_queue(_ent(index=i)) for i in range(0, 9)]
    assert lines[:8] == ["You walk in 9th of 16 · %d more before you" % (8 - i) for i in range(8)]
    assert lines[8] == "You're next to walk in"


def test_no_line_once_the_player_is_inside_after_the_entrances_or_on_a_bad_view():
    assert _queue(_ent(playerInside=True, index=9)) is None
    assert _queue(_ent(stage="toast", index=16)) is None
    assert _queue(_ent(stage="done")) is None
    assert _queue(_ent(playerPosition=None)) is None
    assert _queue(_ent(index=9)) is None  # the engine says the player's slot has passed but not that they are inside: say nothing rather than guess
    assert _queue({}) is None


def test_the_premiere_panel_shows_it_in_its_own_line_and_hides_it_otherwise():
    panel = open(os.path.join(JS, "orwellStatusPanel.js"), encoding="utf-8").read()
    body = panel[panel.index("function renderPremiere("): panel.index("function clearPremiereStrip(")]
    assert "W.arrivalQueue(state)" in body
    assert re.search(r'leftEl\.textContent = queue \|\| ""; leftEl\.hidden = !queue;', body)
    # set before the cast strip's early return, so a stale line can never outlive the entrances
    assert body.index("W.arrivalQueue(state)") < body.index("W.showCastStrip(state)")


def test_it_reads_only_the_entrance_counts_never_a_name_still_to_come():
    when = open(os.path.join(JS, "orwellWhen.js"), encoding="utf-8").read()
    fn = when[when.index("function arrivalQueue("): when.index("const api =")]
    used = set(re.findall(r"\be\.(\w+)", fn))
    assert used <= {"stage", "playerInside", "playerPosition", "index", "total"}, used
