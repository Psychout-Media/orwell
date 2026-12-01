"""ORW-1232 (prod 12-01 03:06Z): the "Day 1 in review" card was saved at bedtime (outside the streamed reply) and published as
`message-added`, but the live page never showed it. On the WebSocket the SSE stream is torn down and the server forwards that bus
event only as a `state` edge with reason "message-added"; nothing reconciled history on it. Drives the REAL sessionSync.js in Node
with a stubbed OrwellWs, chat module and session module, and a fake clock. Roles only."""
import os
import shutil
import subprocess

import pytest

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "js")

_HARNESS = r"""
const fs = require("node:fs");
const src = fs.readFileSync(process.argv[1], "utf8");
function assert(c, m) { if (!c) { throw new Error("ASSERT: " + m); } }
let now = 1000, nextId = 1, timers = new Map();
global.setTimeout = (fn, ms) => { const id = nextId++; timers.set(id, { at: now + (ms || 0), fn }); return id; };
global.clearTimeout = (id) => { timers.delete(id); };
global.setInterval = () => 0;
function advance(ms) {
  const end = now + ms;
  for (;;) {
    let nid = null;
    for (const [id, t] of timers) if (t.at <= end && (nid === null || t.at < timers.get(nid).at)) nid = id;
    if (nid === null) break;
    const t = timers.get(nid); timers.delete(nid); now = Math.max(now, t.at); t.fn();
  }
  now = end;
}
const handlers = {};
const reloads = [];
global.window = {
  API_BASE: "",
  addEventListener: () => {},
  dispatchEvent: () => {},
  OrwellWs: {
    flagOn: () => true, kick: () => {}, isActive: () => true,
    onFrame: (ch, fn) => { (handlers[ch] = handlers[ch] || []).push(fn); },
  },
  chatModule: { softReloadHistory: (id) => { reloads.push(id); return Promise.resolve(); } },
  sessionModule: { currentSession: () => "sess-A", getCurrentSession: () => "sess-A", selectSession: () => Promise.resolve() },
  document: { body: { dataset: { gameBuild: "1" } } },
};
global.document = { readyState: "complete", addEventListener: () => {}, body: window.document.body };
global.fetch = () => new Promise(() => {});
global.EventSource = function () { this.addEventListener = () => {}; this.close = () => {}; };
eval(src);
const mode = process.argv[2];
assert((handlers.state || []).length === 1, "sessionSync registers one OrwellWs state handler");
if (mode === "added") {
  handlers.state[0]({ t: "state", ch: "state", d: { beatSeq: 7, reason: "message-added" } });
  advance(500);
  assert(reloads.length === 1 && reloads[0] === "sess-A", "a message-added edge reconciles history once: " + JSON.stringify(reloads));
} else {
  handlers.state[0]({ t: "state", ch: "state", d: { beatSeq: 7, reason: "game-updated" } });
  handlers.state[0]({ t: "state", ch: "state", d: { beatSeq: 8, reason: "run-started" } });
  advance(500);
  assert(reloads.length === 0, "other edges do not reload history: " + JSON.stringify(reloads));
}
console.log("OK");
"""


def _run(mode):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    r = subprocess.run([node, "-e", _HARNESS, os.path.join(STATIC, "sessionSync.js"), mode], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr


def test_a_message_added_edge_on_the_socket_reconciles_history():
    _run("added")


def test_other_state_edges_do_not_reload_history():
    _run("other")
