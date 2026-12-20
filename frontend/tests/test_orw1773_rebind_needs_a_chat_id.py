"""ORW-1773: a rebind never sends a bind without a chat id.

A live rehearsal logged `[ws] refused frame=bind code=bad-request` one second after page load, and that run's casting replies did
not render in the driving browser for ~4 minutes a turn. `rebind()` (run on every `orwell:gamechanged`) sent `perTabId: null`
while the window had no chat id yet, and cleared the socket's bound id. Now it sends nothing and keeps the binding; the next
send or gamechanged with an id re-binds.

Drives the REAL orwellWs.js in Node with a stubbed WebSocket. Roles only."""
import os
import shutil
import subprocess

import pytest

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "js")

_HARNESS = r"""
const fs = require("node:fs");
const src = fs.readFileSync(process.argv[1], "utf8");
function assert(c, m) { if (!c) { throw new Error("ASSERT: " + m); } }
process.on("unhandledRejection", (e) => { console.error(e); process.exit(1); });
const tick = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r)); };
let now = 1000000, nextId = 1, timers = new Map();
global.setTimeout = (fn, ms) => { const id = nextId++; timers.set(id, { at: now + (ms || 0), fn }); return id; };
global.clearTimeout = (id) => { timers.delete(id); };
async function advance(ms) {
  const end = now + ms;
  for (;;) {
    let nextT = null;
    for (const [id, t] of timers) if (t.at <= end && (nextT === null || t.at < timers.get(nextT).at)) nextT = id;
    if (nextT === null) break;
    const t = timers.get(nextT); timers.delete(nextT); now = Math.max(now, t.at); t.fn(); await tick();
  }
  now = end;
}
let lastSock = null, listeners = {}, current = "sess_a";
global.CustomEvent = function (t, i) { this.type = t; this.detail = i && i.detail; };
global.WebSocket = function (url) {
  this.url = url; this.readyState = 0; this.sent = [];
  this.send = (s) => { if (this.readyState !== 1) throw new Error("not open"); this.sent.push(JSON.parse(s)); };
  this.close = () => { this.readyState = 3; };
  lastSock = this;
};
global.window = {
  API_BASE: "", ORWELL_WS_TRANSPORT: true,
  addEventListener(n, fn) { (listeners[n] = listeners[n] || []).push(fn); },
  removeEventListener() {},
  dispatchEvent(e) { (listeners[e.type] || []).forEach((fn) => { try { fn(e); } catch (_) {} }); return true; },
  location: { protocol: "https:", host: "example.test" },
  sessionModule: { getCurrentSessionId() { return current; } },
  OrwellReport: { fail() {} },
};
global.document = { readyState: "complete", visibilityState: "visible", body: { dataset: { gameBuild: "1" } }, addEventListener() {} };
global.window.document = global.document;
(0, eval)(src);
const ws = global.window.OrwellWs;
function down(f) { lastSock.onmessage({ data: JSON.stringify(f) }); }
const binds = () => lastSock.sent.filter((f) => f.t === "bind");
(async function main() {
  await tick();
  lastSock.readyState = 1; lastSock.onopen();
  const hello = lastSock.sent.find((f) => f.t === "hello");
  down({ t: "ack", cid: hello.cid, d: { canonicalId: "sess_a", adopted: false, live: true, beatSeq: 1 } });
  await tick();
  const subs = lastSock.sent.filter((f) => f.t === "subscribe" && f.ch === "chat");
  down({ t: "ack", ch: "chat", cid: subs[subs.length - 1].cid, d: { fromSeq: 0, headSeq: 0, hasRun: false } });
  await tick();
  // The window has no chat id for a moment, and a game change fires: no bind frame at all.
  current = null;
  window.dispatchEvent(new CustomEvent("orwell:gamechanged")); await tick();
  assert(binds().length === 0, "no bind without a chat id: " + JSON.stringify(binds()));
  assert(ws.canonicalId() === "sess_a", "the binding is kept");
  // The id lands (the first send's session) with NO further game change or send: the tab binds to it on its own, with that id.
  current = "sess_b";
  assert(ws.needsSessionRebind() === true, "a bind is still owed once the id exists");
  await advance(400); await tick();
  assert(binds().length === 1 && binds()[0].d.perTabId === "sess_b", "re-binds with the id: " + JSON.stringify(binds()));
  console.log("OK");
  process.exit(0);
})();
"""


def test_a_rebind_without_a_chat_id_sends_nothing():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    proc = subprocess.run([node, "-e", _HARNESS, os.path.join(STATIC, "orwellWs.js")], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"node failed: {proc.stdout}\n{proc.stderr}"
    assert "OK" in proc.stdout
