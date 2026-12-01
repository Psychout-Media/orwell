"""ORW-1342: an open page is told when the game restarts (a deploy), and a returning player hears about it once.

Prod now auto-deploys merged fixes in quiet windows. Before this the socket dropped and reconnected silently (a turn-only "Reconnecting..."),
and nothing said the game had been updated. The hello ack now names the server build; the socket layer announces `orwell:ws-dropped` and
`orwell:ws-updated`; OrwellProgressWire shows it through the shared ORW-1204 status component.

Drives the REAL orwellWs.js + orwellProgress.js + orwellProgressWire.js in Node with a stubbed WebSocket, fake DOM and fake clock. Roles only."""
import os
import shutil
import subprocess

import pytest

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "js")

_HARNESS = r"""
const fs = require("node:fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const srcProgress = fs.readFileSync(process.argv[3], "utf8");
const srcWire = fs.readFileSync(process.argv[4], "utf8");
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

const store = { _m: {}, getItem(k) { return k in this._m ? this._m[k] : null; }, setItem(k, v) { this._m[k] = String(v); } };
let lastSock = null, listeners = {}, current = "sess_old";
function boot(first, keepStore) {
  if (!keepStore) store._m = {};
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
  function El(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.parentNode = null; this._text = ""; this.className = ""; this.id = "";
    this.setAttribute = (k, v) => { this.attrs[k] = v; }; this.getAttribute = (k) => this.attrs[k];
    this.appendChild = (c) => { c.parentNode = this; this.children.push(c); return c; };
    this.removeChild = (c) => { this.children = this.children.filter((x) => x !== c); c.parentNode = null; };
    this.addEventListener = () => {};
    Object.defineProperty(this, "textContent", { get: () => this._text + this.children.map((c) => c.textContent).join(" "),
      set: (v) => { this._text = v; this.children = []; } }); }
  const body = new El("body"); body.dataset = { gameBuild: "1" };
  global.document = { readyState: "complete", visibilityState: "visible", body, head: null, addEventListener() {},
    getElementById() { return null; }, querySelector() { return null; }, createElement: (t) => new El(t) };
  global.location = { reload() {} };
  global.window.localStorage = store;
  global.window.document = global.document;
  delete global.window.OrwellWs;
  (0, eval)(src); (0, eval)(srcProgress); (0, eval)(srcWire);
  return global.window.OrwellWs;
}
function down(f) { lastSock.onmessage({ data: JSON.stringify(f) }); }
async function handshake(canonical, adopted, build) {
  lastSock.readyState = 1; lastSock.onopen(); await tick();
  const hello = lastSock.sent.find((f) => f.t === "hello");
  assert(hello, "hello sent: " + JSON.stringify(lastSock.sent) + " rs=" + lastSock.readyState);
  down({ t: "ack", cid: hello.cid, d: { canonicalId: canonical, adopted: !!adopted, live: true, beatSeq: 3, build } });
  await tick();
  const subs = lastSock.sent.filter((f) => f.t === "subscribe" && f.ch === "chat");
  assert(subs.length, "chat subscribe sent: " + JSON.stringify(kinds()) + " mode");
  down({ t: "ack", ch: "chat", cid: subs[subs.length - 1].cid, d: { fromSeq: 0, headSeq: 0, hasRun: false } });
  await tick();
}
const kinds = () => lastSock.sent.map((f) => f.t + (f.ch ? ":" + f.ch : ""));

const line = () => { const o = global.window.OrwellProgress.get("restart"); return o && o.element() ? o.element().textContent : ""; };
const dropSock = async () => { lastSock.readyState = 3; lastSock.onclose(); await tick(); };

(async function main() {
  // A: the server restarts under an open page: "Updating... reconnecting", then "Updated - you're back" on the new build.
  {
    const ws = boot(); await tick();
    await handshake("sess_old", false, "aaa111");
    assert(line() === "", "nothing shown while connected: " + line());
    await dropSock();
    assert(/Updating/.test(line()) && /reconnecting/i.test(line()), "the drop shows the updating state: " + JSON.stringify(line()));
    await advance(1000);
    await handshake("sess_old", false, "bbb222");
    assert(/Updated/.test(line()) && /back/.test(line()), "the new build says updated, you're back: " + JSON.stringify(line()));
    await advance(10000);
    assert(line() === "", "the line clears by itself: " + JSON.stringify(line()));
  }
  // B: same build after a plain drop: the line just clears, no "updated" claim.
  {
    const ws = boot(); await tick();
    await handshake("sess_old", false, "aaa111");
    await dropSock(); await advance(1000);
    assert(/reconnecting/i.test(line()), "shown during the drop");
    await handshake("sess_old", false, "aaa111");
    assert(line() === "", "same build: cleared, not announced: " + JSON.stringify(line()));
  }
  // C: a player returns later (new page load, the browser last saw another build): one quiet line, once.
  {
    boot(); await tick();
    await handshake("sess_old", false, "aaa111");
    boot("sess_old", true); await tick();
    await handshake("sess_old", false, "bbb222");
    assert(/updated/i.test(line()) && /lost/.test(line()), "one quiet line for the returning player: " + JSON.stringify(line()));
    boot("sess_old", true); await tick();
    await handshake("sess_old", false, "bbb222");
    assert(line() === "", "not shown again on the next load: " + JSON.stringify(line()));
  }
  console.log("OK");
  process.exit(0);
})();
"""


def test_restart_notice_through_the_shared_status_component(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node unavailable")
    h = tmp_path / "h.js"
    h.write_text(_HARNESS)
    p = subprocess.run([node, str(h), os.path.join(STATIC, "orwellWs.js"), os.path.join(STATIC, "orwellProgress.js"),
                        os.path.join(STATIC, "orwellProgressWire.js")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and "OK" in p.stdout, p.stdout + p.stderr
