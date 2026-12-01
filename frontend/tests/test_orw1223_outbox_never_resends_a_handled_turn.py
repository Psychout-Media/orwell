"""ORW-1223 (client half): the browser outbox never re-sends a turn the server already took.

Prod 12-01: a turn ran (and was answered) in another chat than the window showed; its durable in-flight record (sessionStorage) was only
released when a row with its clientMsgId showed up in the chat the WINDOW renders, so it never was. It sat 30 minutes, a reload restored it,
the dedupe checked only the window's chat ("clean"), and it went up again. Now:
  * the server's accepted `turn` ack releases the durable record (`_outboxServerAccepted`, called by chat.js on every accepted ack);
  * a restored IN-FLIGHT record older than 10 minutes is never auto-sent: it repaints 'failed' with its Retry (never-dispatched
    'queued' items keep draining);
  * a `duplicate` + `finished` ack (the server already handled that clientMsgId) stands the round down instead of waiting for a run.

Drives the REAL chatOutbox.js + chatState.js as ES modules in Node, with stub renderer / ui / sessions modules, sessionStorage and a
dispatch spy (the `_setOutboxDispatch` seam). Roles only."""
import os
import re
import shutil
import subprocess
import tempfile

import pytest

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "js")

_STUBS = {
    "chatRenderer.js": r"""
export default { addMessage(role, text) { return globalThis.__mkEl(text); } };
""",
    "ui.js": r"""
export default { el() { return null; }, setAutoScroll() {}, scrollHistory() {} };
""",
    "sessions.js": r"""
export default { getCurrentSessionId() { return globalThis.__currentSid; } };
""",
}

_HARNESS = r"""
function assert(c, m) { if (!c) { throw new Error("ASSERT: " + m); } }
process.on("unhandledRejection", (e) => { console.error(e); process.exit(1); });
const store = new Map();
globalThis.sessionStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
function mkEl(text) {
  const classes = new Set(), kids = [];
  const el = { text, dataset: {}, style: {}, children: kids,
    classList: { add: (...c) => c.forEach((x) => classes.add(x)), remove: (...c) => c.forEach((x) => classes.delete(x)), contains: (c) => classes.has(c), toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)) },
    querySelector() { return null; }, querySelectorAll() { return []; }, appendChild(k) { kids.push(k); return k; }, setAttribute() {}, addEventListener() {}, remove() {} };
  return el;
}
globalThis.__mkEl = mkEl;
globalThis.__currentSid = "chat-shown";
globalThis.document = { body: { dataset: { user: "player" } }, getElementById: () => ({}), querySelectorAll: () => [], createElement: () => mkEl("") };
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
globalThis.removeEventListener = () => {};
const timers = [];
globalThis.setTimeout = (fn, ms) => { timers.push(fn); return timers.length; };
globalThis.clearTimeout = () => {};
const KEY = "orwell-send-outbox:player";
const MIN = 60 * 1000;

const O = await import(process.argv[2] + "/chatOutbox.js");
const { chatState } = await import(process.argv[2] + "/chatState.js");
const dispatched = [];
O._setOutboxDispatch((...a) => { dispatched.push(a); return Promise.resolve(); });
globalThis.fetch = async () => ({ status: 200, ok: true, json: async () => ({ history: [] }) });   // the window's chat never shows the row (prod)
function reset() { store.clear(); chatState._sendOutbox.length = 0; chatState._outboxAwaitingConfirm.length = 0; chatState._outboxFailed.length = 0; chatState._outboxRestoreDone = false; chatState._flushingOutbox = false; dispatched.length = 0; timers.length = 0; }
async function drainTimers() { for (let i = 0; i < 20 && timers.length; i++) { const t = timers.splice(0); for (const fn of t) { try { await fn(); } catch (_) {} } for (let j = 0; j < 10; j++) await new Promise((r) => setImmediate(r)); } }

// A: the prod record - dispatched 30 minutes ago, never released - is restored after a reload. It must not go up again.
reset();
store.set(KEY, JSON.stringify({ v: 1, items: [{ clientMsgId: "c-1796086807964-x", text: "a line", sessionId: "chat-shown", ts: Date.now() - 30 * MIN, retries: 0, state: "inflight" }] }));
O._restoreOutboxFromStorage();
await drainTimers();
assert(dispatched.length === 0, "a 30-minute-old in-flight record is never re-sent by itself: dispatched " + JSON.stringify(dispatched.map((d) => d[0])));
assert(chatState._outboxFailed.length === 1 && chatState._sendOutbox.length === 0, "it waits in the failed bucket for an explicit Retry");
assert(chatState._outboxFailed[0].bubbleEl && chatState._outboxFailed[0].bubbleEl.dataset.deliveryState === "failed", "its bubble reads 'failed' (Not delivered + Retry)");

// B (control): a recent in-flight record still restores for the at-most-once drain, and a never-dispatched queued item of any age still drains.
reset();
store.set(KEY, JSON.stringify({ v: 1, items: [
  { clientMsgId: "c-recent", text: "just now", sessionId: "chat-shown", ts: Date.now() - 30 * 1000, retries: 0, state: "inflight" },
  { clientMsgId: "c-offline", text: "typed offline", sessionId: "chat-shown", ts: Date.now() - 60 * MIN, retries: 0, state: "queued" }] }));
O._restoreOutboxFromStorage();
assert(chatState._sendOutbox.map((i) => i.clientMsgId).join() === "c-recent,c-offline", "recent in-flight and queued items restore into the drain: " + chatState._sendOutbox.map((i) => i.clientMsgId).join());
assert(chatState._outboxFailed.length === 0, "nothing recent is failed");

assert(typeof O._outboxServerAccepted === "function", "chatOutbox exports _outboxServerAccepted");

// C: the server's accepted ack releases the durable record at once, so a reload has nothing to re-send (the turn may have run in another chat).
reset();
chatState._outboxRestoreDone = true;
O._outboxTrackInflightSend("c-acked", "hello", "chat-shown", mkEl("hello"));
assert(JSON.parse(store.get(KEY)).items.length === 1, "tracked durably while the send is in flight");
assert(O._outboxServerAccepted("c-acked") === true, "the ack releases it");
assert(!store.has(KEY) && chatState._outboxAwaitingConfirm.length === 0, "nothing left in storage after the ack");
chatState._outboxRestoreDone = false;
assert(O._restoreOutboxFromStorage() === 0, "a reload restores nothing");
await drainTimers();
assert(dispatched.length === 0, "and sends nothing");
assert(O._outboxServerAccepted("c-unknown") === false, "an unknown id is a no-op");
console.log("OK");
process.exit(0);
"""


def test_the_outbox_never_resends_a_turn_the_server_already_took():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    d = tempfile.mkdtemp(prefix="orw1223-")
    try:
        for name in ("chatOutbox.js", "chatState.js"):
            shutil.copy(os.path.join(STATIC, name), os.path.join(d, name))
        for name, src in _STUBS.items():
            with open(os.path.join(d, name), "w") as f:
                f.write(src)
        with open(os.path.join(d, "package.json"), "w") as f:
            f.write('{"type": "module"}')
        harness = os.path.join(d, "harness.mjs")
        with open(harness, "w") as f:
            f.write(_HARNESS)
        proc = subprocess.run([node, harness, d], capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, f"node failed: {proc.stdout}\n{proc.stderr}"
        assert "OK" in proc.stdout
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_chat_js_releases_on_every_accepted_ack_and_stands_down_on_a_finished_duplicate():
    src = open(os.path.join(STATIC, "chat.js"), encoding="utf-8").read()
    sends = re.findall(r"const (_\w+) = await \(window\.OrwellWs\.sendTurnWhenLive \|\| window\.OrwellWs\.sendTurn\)\(", src)
    assert len(sends) == 2, f"both WS turn sends keep their ack: {sends}"
    for name in sends:
        assert re.search(r"_settleWsTurnAck\(" + name + r", _clientMsgId, streamSessionId", src), f"{name} is settled (released) by _settleWsTurnAck"
    body = src[src.index("function _settleWsTurnAck("):]
    body = body[: body.index("\n  }\n")]
    assert "_outboxServerAccepted(clientMsgId)" in body, "the ack releases the durable record"
    assert "d.duplicate && d.finished" in body and "_wsResetRound()" in body, "a finished duplicate stands the round down (no run is coming)"
