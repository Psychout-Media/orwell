"""ORW-1587 - when a send cannot use the live connection, the page says what actually happened.

`OrwellWs.lastFallback()` gives the send its verdict, and chat.js picks the refusal wording from `kind`:
  - blocked:   the socket never opened (a network or proxy that blocks the connection);
  - no-answer: the socket opened but the server never answered (60 s with no frame at all), or closed or refused it;
  - not-ready: the server answered that the game is not live yet, or the first connect is still under way.
The real orwellWs.js runs in Node against a stub WebSocket and a fake clock (no wall-clock waits). Roles only.
"""

import os
import re
import shutil
import subprocess

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS_JS = os.path.join(FRONTEND, "static", "js", "orwellWs.js")
CHAT_JS = os.path.join(FRONTEND, "static", "js", "chat.js")

_HARNESS = r"""
const fs = require("node:fs");
const src = fs.readFileSync(process.argv[1], "utf8");
function assert(c, m) { if (!c) { throw new Error("ASSERT: " + m); } }
process.on("unhandledRejection", (e) => { console.error(e); process.exit(1); });
const tick = () => new Promise((r) => setImmediate(r));

// A fake clock: orwellWs.js schedules with setTimeout and reads Date.now.
let now = 1e12, nextId = 1, timers = [];
global.setTimeout = (fn, ms) => { const id = nextId++; timers.push({ id, at: now + (ms || 0), fn }); return id; };
global.clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
Date.now = () => now;
function advance(ms) {
  const end = now + ms;
  for (;;) {
    timers.sort((a, b) => a.at - b.at);
    const t = timers[0];
    if (!t || t.at > end) break;
    timers.shift(); now = t.at; t.fn();
  }
  now = end;
}

let lastSock = null;
let allSocks = [];
function boot() {
  const events = [];
  allSocks = [];
  timers = [];
  global.CustomEvent = function (t, i) { this.type = t; this.detail = i && i.detail; };
  global.WebSocket = function (url) {
    this.url = url; this.readyState = 0; this.sent = [];
    this.send = (s) => this.sent.push(JSON.parse(s));
    this.close = () => { this.readyState = 3; };
    lastSock = this; allSocks.push(this);
  };
  global.window = {
    API_BASE: "", ORWELL_WS_TRANSPORT: true,
    addEventListener() {}, removeEventListener() {},
    dispatchEvent(e) { events.push(e); return true; },
    location: { protocol: "https:", host: "example.test" },
    sessionModule: { getCurrentSessionId() { return "sess_a"; } },
  };
  global.document = { readyState: "complete", body: { dataset: { gameBuild: "1" } }, addEventListener() {} };
  global.window.document = global.document;
  delete global.window.OrwellWs;
  (0, eval)(src);
  return { WS: global.window.OrwellWs, events };
}
const blocked = (events) => events.filter((e) => e.type === "orwell:ws-blocked");

(async function main() {
  // 1. still connecting: a send that gives up now has nothing to blame on the network
  {
    const { WS } = boot();
    const v = WS.lastFallback();
    assert(v && v.kind === "not-ready", "a first connect still under way is not-ready, got " + JSON.stringify(v));
  }
  // 2. the socket never opens within the first-answer budget: the network blocks it
  {
    const { WS, events } = boot();
    advance(3100);
    assert(WS.mode() === "negotiating" && WS.isConnecting(), "ORW-721: a socket still connecting at 3 s is a slow server, not a blocked network, got " + WS.mode());
    assert(blocked(events).length === 0, "ORW-721: no blocked announcement while the connect is only slow");
    advance(17000);
    assert(WS.mode() === "fallback", "a socket that never opened falls back at 20 s, got " + WS.mode());
    assert(WS.lastFallback().kind === "blocked", "never opened => blocked, got " + JSON.stringify(WS.lastFallback()));
    assert(blocked(events).length === 1 && blocked(events)[0].detail.opened === false, "the banner is told the socket never opened");
  }
  // 2b. ORW-721: after the verdict the page keeps trying in the background (about 2 s, then 5 s, ...), silently: no second blocked notice, and a hidden or offline page does not try
  {
    const { WS, events } = boot();
    advance(20100);
    assert(WS.mode() === "fallback" && allSocks.length === 1 && blocked(events).length === 1, "the verdict is in, one socket so far");
    advance(1500);
    assert(allSocks.length === 1, "no retry before about 2 s (with jitter, 1.6 s at the earliest), got " + allSocks.length);
    advance(1000);
    assert(allSocks.length === 2, "the first background retry comes at about 2 s, got " + allSocks.length + " sockets");
    // ORW-1710: that retry has not opened at the 3 s budget: like a first connect it waits out the open (a server that is only slow is recovered), quietly
    const slow = (evs) => evs.filter((e) => e.type === "orwell:ws-slow").length;
    advance(3500);
    assert(WS.mode() === "negotiating" && blocked(events).length === 1 && slow(events) === 1, "ORW-1710: a retry still connecting at 3 s keeps waiting, quietly, got " + WS.mode() + " / " + blocked(events).length + " notices / " + slow(events) + " slow");
    assert(allSocks.length === 2, "one retry at a time, got " + allSocks.length + " sockets");
    advance(17000);   // it never opens within the 20 s grace: back to fallback, quietly
    assert(WS.mode() === "fallback" && blocked(events).length === 1 && slow(events) === 1, "a failed retry is silent, got " + WS.mode() + " / " + blocked(events).length + " notices");
    advance(6200);
    assert(allSocks.length === 3, "the second retry comes at about 5 s, got " + allSocks.length + " sockets");
    // a hidden page does not try; coming back to it does, at once
    advance(3500);
    global.document.visibilityState = "hidden";
    advance(60000);
    assert(allSocks.length === 3, "a hidden page makes no attempt, got " + allSocks.length);
    global.document.visibilityState = "visible";
    WS._wake("visible");
    assert(allSocks.length === 4, "returning to the page tries at once, got " + allSocks.length);
    // the retry gets through: the live path is back (no reload), and the notice is told
    lastSock.readyState = 1; lastSock.onopen();
    const hello = lastSock.sent.find((f) => f.t === "hello");
    lastSock.onmessage({ data: JSON.stringify({ t: "ack", cid: hello.cid, d: { canonicalId: "sess_a", live: true } }) });
    await tick();
    assert(WS.mode() === "ws" && WS.isActive(), "a retry that opens and is answered is the live socket again, got " + WS.mode());
    assert(events.some((e) => e.type === "orwell:ws-active"), "the page is told the live connection is back");
  }
  // 3. the socket opened, the server pings but its hello answer is slow: keep waiting, well past 8 s
  {
    const { WS, events } = boot();
    lastSock.readyState = 1; lastSock.onopen();
    for (let s = 0; s < 6; s++) { advance(20000); lastSock.onmessage({ data: JSON.stringify({ t: "ping" }) }); }
    assert(WS.mode() === "negotiating" && WS.isConnecting(), "an open socket still hearing the server keeps waiting at 120 s, got " + WS.mode());
    assert(WS.lastFallback().kind === "not-ready", "still connecting => not-ready");
    assert(blocked(events).length === 0, "no blocked announcement while the server is only slow");
  }
  // 4. the socket opened and then heard nothing at all for 60 s: the server did not answer
  {
    const { WS, events } = boot();
    lastSock.readyState = 1; lastSock.onopen();
    advance(59000);
    assert(WS.mode() === "negotiating", "under 60 s of silence it still waits, got " + WS.mode());
    advance(2000);
    assert(WS.mode() === "fallback", "60 s of silence gives up, got " + WS.mode());
    const v = WS.lastFallback();
    assert(v.reason === "no-answer" && v.kind === "no-answer" && v.opened === true, "silent open socket => no-answer, got " + JSON.stringify(v));
    assert(blocked(events).length === 1 && blocked(events)[0].detail.opened === true, "the banner is told the socket had opened");
  }
  // 5. the server answered that the game is not live yet, and the one upgrade retry got the same answer: not-ready, never "did not answer"
  {
    const { WS } = boot();
    lastSock.readyState = 1; lastSock.onopen();
    let hello = lastSock.sent.find((f) => f.t === "hello");
    lastSock.onmessage({ data: JSON.stringify({ t: "ack", cid: hello.cid, d: { canonicalId: "sess_a", live: false } }) });
    await tick();
    assert(WS.mode() === "fallback", "a not-live answer falls back, got " + WS.mode());
    const ok = WS.ensure(8000);   // a send asks; the one recoverable upgrade attempt runs
    const retry = lastSock;
    retry.readyState = 1; retry.onopen();
    hello = retry.sent.find((f) => f.t === "hello");
    retry.onmessage({ data: JSON.stringify({ t: "ack", cid: hello.cid, d: { canonicalId: "sess_a", live: false } }) });
    await tick();
    advance(200);
    assert((await ok) === false, "the send cannot go out on a not-live game");
    const v = WS.lastFallback();
    assert(v.reason === "pregame-not-live" && v.opened === true, "the retry opened and was told not-live, got " + JSON.stringify(v));
    assert(v.kind === "not-ready", "a not-live answer is not-ready, not a server that did not answer, got " + JSON.stringify(v));
  }
  console.log("OK");
  process.exit(0);
})();
"""


def test_the_send_gets_an_honest_connection_verdict():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    proc = subprocess.run([node, "-e", _HARNESS, WS_JS], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0 and "OK" in proc.stdout, f"node failed: {proc.stdout}\n{proc.stderr}"


def test_the_refusal_wording_is_keyed_on_the_verdict():
    chat = open(CHAT_JS, encoding="utf-8").read()
    assert "lastFallback()" in chat, "the refusal reads the connection verdict"
    for kind in ("'no-answer'", "'not-ready'"):
        assert f"kind === {kind}" in chat, f"the refusal has wording for {kind}"
    # any spelling: the refusal wording block (from the verdict read to its toast) must not read `.opened` at all (a not-live answer opened too)
    block = re.search(r"lastFallback\(\)(.*?)showToast\(_refusedNote", chat, re.S)
    assert block, "the refusal wording block was not found"
    assert not re.search(r"\.opened\b|\[['\"]opened['\"]\]", block.group(1)), "the wording must not key on an opened socket alone (a not-live answer opened too)"
