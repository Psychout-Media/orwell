"""ORW-1639: the player's place in the premiere arrival queue.

The engine reports how many houseguests walk in before the player (`premiere.entrance.beforeYou`; 0 = next). The browser's closed state shape lets only counts through (never the arrival names),
and the premiere card module shows one cue while the player is outside and removes it once they are inside. The cue is run under node with a stub DOM (the FE pytest lane has no browser here)."""
import importlib
import json
import os
import shutil
import subprocess
import tempfile

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
routes = importlib.import_module("routes.orwell_routes")


def _entrance(**kw):
    e = {"stage": "entrances", "index": 5, "total": 16, "playerPosition": 8, "insideCount": 5, "playerInside": False, "beforeYou": 2,
         "arrivedNames": ["Someone"], "justArrived": {"id": "npc:1", "name": "Someone"}, "headcount": "5 of 16 are inside"}
    e.update(kw)
    return e


def test_the_browser_gets_the_counts_and_no_arrival_names():
    out = routes._browser_state_projection({"started": True, "premiere": {"entrance": _entrance()}})
    ent = out["premiere"]["entrance"]
    assert ent == {"stage": "entrances", "playerInside": False, "beforeYou": 2, "insideCount": 5, "total": 16}
    assert "Someone" not in json.dumps(out)


_NODE = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const cards = {};
const mk = (id) => { const body = { textContent: '' }; const el = { id, remove() { delete cards[id]; }, querySelector: () => body, _body: body }; return el; };
global.document = { readyState: 'complete', body: { hasAttribute: () => true }, head: { appendChild() {} },
  getElementById: (id) => cards[id] || null, querySelector: () => ({ parentNode: {} }), addEventListener() {} };
global.window = global; window.addEventListener = () => {}; window.dispatchEvent = () => {}; window.CustomEvent = function () {};
window.OrwellNoticeKit = { create: (o) => { const el = mk(o.id); const n = { el, ensure() { cards[o.id] = el; return el; }, hide() { delete cards[o.id]; } }; return n; } };
global.fetch = () => Promise.resolve({ ok: false, json: () => ({}) });
eval(src);
const t = window._orwellPremiereTutorial;
const st = (e) => ({ premiere: { entrance: e } });
const out = [];
const shown = () => (cards['orwell-arrival-place'] ? cards['orwell-arrival-place']._body.textContent : null);
t.updateArrivalCue(st({ stage: 'entrances', playerInside: false, beforeYou: 2, insideCount: 5, total: 16 })); out.push(shown());
t.updateArrivalCue(st({ stage: 'entrances', playerInside: false, beforeYou: 1, insideCount: 6, total: 16 })); out.push(shown());
t.updateArrivalCue(st({ stage: 'entrances', playerInside: false, beforeYou: 0, insideCount: 7, total: 16 })); out.push(shown());
t.updateArrivalCue(st({ stage: 'entrances', playerInside: true, insideCount: 8, total: 16 })); out.push(shown());
t.updateArrivalCue(st({ stage: 'toast', playerInside: true, total: 16 })); out.push(shown());
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_cue_counts_down_and_goes_once_the_player_is_inside():
    js = os.path.join(FRONTEND, "static", "js", "orwellPremiereTutorial.js")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(_NODE)
        runner = f.name
    try:
        r = subprocess.run(["node", runner, js], capture_output=True, text=True, timeout=30)
    finally:
        os.unlink(runner)
    assert r.returncode == 0, r.stderr
    seen = json.loads(r.stdout.strip().splitlines()[-1])
    assert seen[0].startswith("2 more houseguests walk in before you.") and "5 of 16 are already inside" in seen[0]
    assert seen[1].startswith("One more houseguest walks in before you.")
    assert seen[2].startswith("You're next through the door.")
    assert seen[3] is None and seen[4] is None
