"""ORW-1203: a turn runs on the chat the window shows, never on the chat the socket was bound to before a switch.

Live casting interview, new season (12-01): the page booted on the previous season's chat and the socket's hello bound to it
(pre-game, the server's canonical is strictly the per-tab id the hello names). The new-season flow then armed a New Chat, and the
first send materialized a fresh session - but nothing re-bound the socket, so the `turn` frame ran on (persisted into, and bound
as the game chat) the OLD chat while the window rendered the new one: the reply never showed, the next view converged on the old
chat (the order broke), and the next turn landed in the empty new chat (the producer introduced itself again).

Drives the REAL orwellWs.js in Node with a stubbed WebSocket and a fake clock. Roles only."""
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
const RealDate = Date;
global.Date = class extends RealDate { static now() { return now; } };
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

let lastSock = null, listeners = {}, current = "sess_old";
function boot(first) {
  listeners = {}; timers = new Map(); current = first || "sess_old";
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
  delete global.window.OrwellWs;
  (0, eval)(src);
  return global.window.OrwellWs;
}
function down(f) { lastSock.onmessage({ data: JSON.stringify(f) }); }
async function handshake(canonical, adopted) {
  lastSock.readyState = 1; lastSock.onopen();
  const hello = lastSock.sent.find((f) => f.t === "hello");
  down({ t: "ack", cid: hello.cid, d: { canonicalId: canonical, adopted: !!adopted, live: true, beatSeq: 3 } });
  await tick();
  const subs = lastSock.sent.filter((f) => f.t === "subscribe" && f.ch === "chat");
  down({ t: "ack", ch: "chat", cid: subs[subs.length - 1].cid, d: { fromSeq: 0, headSeq: 0, hasRun: false } });
  await tick();
}
const kinds = () => lastSock.sent.map((f) => f.t + (f.ch ? ":" + f.ch : ""));

(async function main() {
  // A: the window moved to a fresh chat after the hello (the casting New Chat materialized on the first send). The turn must
  //    re-bind to the new chat FIRST and only then go up - never run on the chat the window left.
  {
    const ws = boot(); await tick();
    await handshake("sess_old");
    assert(ws.canonicalId() === "sess_old", "bound to the chat the page booted on");
    current = "sess_new";                                    // materializePendingSession()
    let accepted = null;
    ws.sendTurn({ message: "hello?", clientMsgId: "c-1" }).then((a) => { accepted = a; });
    await tick();
    assert(!lastSock.sent.some((f) => f.t === "turn"), "no turn goes up on the stale binding: " + JSON.stringify(kinds()));
    const bind = lastSock.sent.find((f) => f.t === "bind");
    assert(bind && bind.d.perTabId === "sess_new", "re-binds to the window's chat: " + JSON.stringify(kinds()));
    down({ t: "ack", cid: bind.cid, d: { canonicalId: "sess_new", adopted: false, live: true, beatSeq: 3 } });
    await tick();
    const subs = lastSock.sent.filter((f) => f.t === "subscribe" && f.ch === "chat");
    down({ t: "ack", ch: "chat", cid: subs[subs.length - 1].cid, d: { fromSeq: 0, headSeq: 0, hasRun: false } });
    await tick();
    assert(ws.canonicalId() === "sess_new", "the socket now serves the window's chat");
    const ks = kinds();
    const turnAt = ks.indexOf("turn:chat"), bindAt = ks.indexOf("bind");
    assert(turnAt > bindAt && bindAt >= 0, "the turn goes up after the re-bind: " + JSON.stringify(ks));
    const turn = lastSock.sent[turnAt];
    assert(turn.d.clientMsgId === "c-1" && turn.d.message === "hello?", "the same turn, unchanged");
    down({ t: "ack", ch: "chat", cid: turn.cid, d: { accepted: true, beatSeq: 3 } });
    await tick();
    assert(accepted && accepted.d && accepted.d.accepted === true, "the caller gets the turn's ack");
    assert(typeof ws.needsSessionRebind === "function" && ws.needsSessionRebind() === false, "the hook says bound to the window's chat now");
    current = "sess_other";
    assert(ws.needsSessionRebind() === true, "the hook reports a move (a status component can ask it)");
  }
  // B: no move -> the turn goes up at once (no extra bind, the common path stays synchronous).
  {
    const ws = boot(); await tick();
    await handshake("sess_old");
    ws.sendTurn({ message: "hi", clientMsgId: "c-2" });
    assert(kinds().includes("turn:chat"), "sent synchronously");
    assert(!kinds().includes("bind"), "no re-bind when the window did not move");
  }
  // C: a started game where this tab ADOPTED the bound game chat (canonical != per-tab by design) is not a move: no re-bind.
  {
    const ws = boot("sess_tab"); await tick();
    await handshake("sess_game", true);
    ws.sendTurn({ message: "hi", clientMsgId: "c-3" });
    assert(kinds().includes("turn:chat") && !kinds().includes("bind"), "turn goes straight up: " + JSON.stringify(kinds()));
  }
  // D: the re-bind never answers (the socket died under it) -> the turn is refused as never-sent (`ws-not-open`, which
  //    sendTurnWhenLive retries through a fresh hello) and nothing went up on the stale binding.
  {
    const ws = boot(); await tick();
    await handshake("sess_old");
    current = "sess_new";
    let err = null;
    ws.sendTurn({ message: "hello?", clientMsgId: "c-4" }).catch((e) => { err = e; });
    await tick();
    await advance(3500);
    assert(err && err.code === "ws-not-open", "bounded: refused as never-sent, got " + (err && err.code));
    assert(!lastSock.sent.some((f) => f.t === "turn"), "nothing ran on the chat the window left");
  }
  console.log("OK");
  process.exit(0);
})();
"""


def test_a_turn_rebinds_to_the_window_chat_before_it_goes_up():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    proc = subprocess.run([node, "-e", _HARNESS, os.path.join(STATIC, "orwellWs.js")], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"node failed: {proc.stdout}\n{proc.stderr}"
    assert "OK" in proc.stdout
