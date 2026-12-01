"""ORW-1235 (hold until checked): a window that joins, reloads or reconnects while a game reply is being written gets no delta until the whole checked reply lands,
so it needs an explicit in-flight signal. The chat subscribe ack carries `running` (the run is still being written; a finished-but-buffered run is not), orwellWs
turns it into the `orwell:ws-run-inflight` window event, and the chat splice mounts the observer's waiting spinner on it. The browser path is pinned by
`test_m0_3_midgen_join.py::test_a_joiner_during_a_held_reply_waits_then_converges`. Roles only, no names."""
import asyncio
import importlib
import os
import shutil
import subprocess

import pytest

from tests.support import ws_harness as H

ws_routes = importlib.import_module("routes.ws_routes")
ogs = importlib.import_module("src.orwell_game_session")
agent_runs = importlib.import_module("src.agent_runs")
session_events = importlib.import_module("src.session_events")

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(FRONTEND, "static", "js")


@pytest.fixture(autouse=True)
def _ws_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setattr(ogs, "GAME_SESSION_PATH", tmp_path / "orwell_game_session.json")

    async def _state(user):
        return {"started": True, "beatSeq": 7}

    monkeypatch.setattr(ws_routes, "_engine_state", _state)
    monkeypatch.setattr(ws_routes, "_is_live", lambda sid: True)
    H.reset_runs()
    session_events._RING.clear()
    yield
    H.reset_runs()
    session_events._RING.clear()


def test_the_chat_subscribe_ack_says_whether_a_reply_is_still_being_written(run):
    async def main():
        canon = H.seed_live_game(None, "live-canon")
        ws = H.new_ws(); t = H.spawn(ws)
        await H.hello(ws, canon)

        gate = asyncio.Event()
        H.push_run(canon, [H.sse_delta("x"), H.sse_done()], gate=gate, release_after=0)  # held open before its first event: the reply is being written
        ws.client_send({"t": "subscribe", "ch": "chat", "cid": "c_c1", "d": {"fromSeq": 0}})
        ack1 = await ws.recv_where(lambda f: f.get("t") == "ack" and f.get("ch") == "chat")
        assert ack1["d"]["hasRun"] is True and ack1["d"]["running"] is True

        gate.set()
        for _ in range(400):
            if agent_runs.get_status(canon) != "running":
                break
            await asyncio.sleep(0.005)
        ws2 = H.new_ws(); t2 = H.spawn(ws2)  # a window that opens after the run finished (still buffered)
        await H.hello(ws2, canon, cid="c_h2")
        ws2.client_send({"t": "subscribe", "ch": "chat", "cid": "c_c2", "d": {"fromSeq": 0}})
        ack2 = await ws2.recv_where(lambda f: f.get("t") == "ack" and f.get("ch") == "chat")
        assert ack2["d"]["hasRun"] is True and ack2["d"]["running"] is False, "a finished run replays straight to its reply: no waiting state"

        await H.stop(ws2, t2)
        await H.stop(ws, t)
        await H.aclose_runs()

    run(main())


_HARNESS = r"""
const fs = require("node:fs");
const src = fs.readFileSync(process.argv[1], "utf8");
function assert(c, m) { if (!c) { throw new Error("ASSERT: " + m); } }
process.on("unhandledRejection", (e) => { console.error(e); process.exit(1); });
const tick = () => new Promise((r) => setImmediate(r));
let lastSock = null;
let inflight = [];
function boot() {
  inflight = [];
  global.CustomEvent = function (t, i) { this.type = t; this.detail = i && i.detail; };
  global.WebSocket = function (url) {
    this.url = url; this.readyState = 0; this.sent = [];
    this.send = (s) => this.sent.push(JSON.parse(s));
    this.close = () => { this.readyState = 3; };
    lastSock = this;
  };
  const listeners = {};
  global.window = {
    API_BASE: "", ORWELL_WS_TRANSPORT: true,
    addEventListener(name, fn) { (listeners[name] = listeners[name] || []).push(fn); },
    removeEventListener() {},
    dispatchEvent(e) { (listeners[e.type] || []).forEach((fn) => { try { fn(e); } catch (_) {} }); return true; },
    location: { protocol: "https:", host: "example.test" },
    sessionModule: { getCurrentSessionId() { return "sess_pertab"; } },
  };
  global.window.addEventListener("orwell:ws-run-inflight", (e) => inflight.push(e.detail || {}));
  global.document = { readyState: "complete", body: { dataset: { gameBuild: "1" } }, addEventListener() {} };
  global.window.document = global.document;
  delete global.window.OrwellWs;
  (0, eval)(src);
  return global.window.OrwellWs;
}
function down(frame) { lastSock.onmessage({ data: JSON.stringify(frame) }); }
async function join(ackD) {
  lastSock.readyState = 1; lastSock.onopen();
  const hello = lastSock.sent.find((f) => f.t === "hello");
  down({ t: "ack", cid: hello.cid, d: { canonicalId: "sess_pertab", live: true, beatSeq: 3 } });
  await tick();
  const subs = lastSock.sent.filter((f) => f.t === "subscribe" && f.ch === "chat");
  down({ t: "ack", ch: "chat", cid: subs[subs.length - 1].cid, d: ackD });
  await tick();
}
(async function main() {
  { boot(); await tick(); await join({ fromSeq: 0, headSeq: 2, hasRun: true, runId: "r1", running: true });
    assert(inflight.length === 1 && inflight[0].runId === "r1", "a join while the reply is being written signals in-flight; got " + JSON.stringify(inflight)); }
  { boot(); await tick(); await join({ fromSeq: 0, headSeq: 9, hasRun: true, runId: "r2", running: false });
    assert(inflight.length === 0, "a finished (buffered) run is not in flight"); }
  { boot(); await tick(); await join({ fromSeq: 0, headSeq: -1, hasRun: false });
    assert(inflight.length === 0, "no run, no in-flight signal"); }
  console.log("OK");
})();
"""


def test_a_joining_window_turns_the_ack_into_the_in_flight_signal():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    proc = subprocess.run([node, "-e", _HARNESS, os.path.join(STATIC, "orwellWs.js")], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0 and "OK" in proc.stdout, f"node failed: {proc.stdout}\n{proc.stderr}"


def test_the_chat_splice_mounts_the_waiting_spinner_for_an_observer_on_the_in_flight_signal():
    with open(os.path.join(STATIC, "chatWsSplice.js"), encoding="utf-8") as f:
        splice = f.read()
    with open(os.path.join(STATIC, "chat.js"), encoding="utf-8") as f:
        chat = f.read()
    body = splice[splice.index("export function _onWsRunInFlight"):]
    body = body[:body.index("\n}\n")]
    assert "chatState._streamSessionId" in body and "_wsEnsureRound()" in body and "_mountThinkingSpinner(round.holder)" in body and "!round.reply" in body
    assert "window.addEventListener('orwell:ws-run-inflight', _onWsRunInFlight)" in chat


def test_a_stopped_or_failed_run_ends_with_the_end_of_run_signal_for_observers(run):
    """REVIEW-U: Stop during a held reply left an observing window's spinner and live lock up (no end-of-run signal). A stopped run, like a failed one, now ends
    with the same `[DONE]` every observer settles on. (A run that ends on the fallback line finishes normally and already ends with it.)"""
    async def main():
        canon = H.seed_live_game(None, "live-canon")
        gate = asyncio.Event()
        H.push_run(canon, [H.sse_delta("x"), H.sse_done()], gate=gate, release_after=0)
        await asyncio.sleep(0)
        assert agent_runs.stop(canon) is True
        for _ in range(400):
            if agent_runs.get_status(canon) != "running":
                break
            await asyncio.sleep(0.005)
        r = agent_runs._RUNS[canon]
        assert r.status == "stopped" and r.buffer and r.buffer[-1].startswith("data: [DONE]"), r.buffer

        async def boom():
            raise RuntimeError("narrator failed")
            yield  # pragma: no cover
        agent_runs.start("live-canon-2", boom())
        for _ in range(400):
            if agent_runs.get_status("live-canon-2") not in (None, "running"):
                break
            await asyncio.sleep(0.005)
        r2 = agent_runs._RUNS["live-canon-2"]
        assert r2.status == "error" and r2.buffer[-1].startswith("data: [DONE]")
        gate.set()
        await H.aclose_runs()

    run(main())
