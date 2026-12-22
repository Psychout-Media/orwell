"""M0-3 — the owed ADR-0008/0012 mid-generation-join pin (F5 realtime two-window parity).

The residual on the ADR 0008/0012 verification list: a SECOND window opening while a
narration is MID-GENERATION must attach to the in-flight run (the Messenger-mirror seam:
canonical session resolve → `GET /api/chat/events/{id}` subscribe → `deferPeerResume`
while streaming → converge on settle) and end byte-identical to the first window — never
a blank chat, never a duplicate bubble, never a stripped reply (#1086's class).

This is the DETERMINISTIC pin: a real engine (seeded season, logical-clock-free), the
real FE, and a scripted OpenAI-compatible stub whose final narration streams SLOWLY
(~20s) so "mid-generation" is a wide, reliably-hittable window. The run is kicked over
REST (a third device), window A joins from the start of the stream, window B joins
mid-stream; both must show live partial text before settle and identical settled
transcripts after. A live-model run of the same scenario is the ship-gate evidence
(`docs/audits/2026-06-27-ship-gate.md` §F5); this test keeps the seam from regressing.

Roles only — the player name is a generic label; the cast is engine-seeded.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(FRONTEND)

SEED = 30012  # any fixed seed — determinism anchor for the engine walk

# The slow narration the mirror must carry into BOTH windows. Long enough to stream
# visibly; distinctive enough that a partial sample can never false-positive. The window
# must dwarf worst-case page boot (goto + module graph + the 1.5s sessionSync tick +
# converge + resume ≈ 4–8s on a loaded CI runner) TWICE — window B opens only after A
# has sampled a partial.
# Each delta is a complete SENTENCE: the game-build leak scrub buffers the visible
# stream to sentence boundaries before the pre-emission guards run and the delta emits
# (agent_loop's `_split_complete_sentences` seam) — terminator-less prose would buffer
# the WHOLE round and emit as one settle burst, which is exactly the false negative this
# pin must not have (found the hard way: `beat-00 beat-01 …` never streamed).
SLOW_DELTAS = [f"beat-{i:02d}. " for i in range(80)]
SLOW_TEXT = "".join(SLOW_DELTAS).strip()
SLOW_DELAY_S = 0.25  # 80 × 0.25s ≈ 20s of live streaming — a wide mid-gen window


from _ports import boot_server, free_port as _free_port  # ORW-414: one shared free-port helper


# ── the scripted OpenAI-compatible stub ────────────────────────────────────────────────
# One queue of scripted STREAMING replies for the game turns; anything else (background
# extractors, utility calls, probes) gets an instant generic completion so no stray FE
# call-class can wedge the run. The FINAL scripted entry streams slowly (the pin's window).

class _StubState:
    def __init__(self):
        self.lock = threading.Lock()
        self.script: list[dict] = []  # {"text": str, "delay": float}
        self.reading_script: list[dict] = []  # ORW-1290: scripted answers to the reading call: {"proposals": [...]}
        self.forced_script: list[dict] = []  # ORW-1144: scripted answers to a NON-streaming forced tool-call round (act-first): {"tool_calls": [{"name": ..., "args": {...}}]}; empty = no tool call
        self.rewrite_script: list[str] = []  # ORW-1623: scripted texts for the one check's REWRITE call (non-streaming, no tools; its last message is the production note); empty = the generic completion
        self.toast_reader = None  # ORW-1573: a callable(user_message) -> [{name, words}] answering the shown-toast reading; None = no tool call
        self.utility_answer = None  # ORW-1240: a callable(request) -> str | None answering a NON-streaming helper call (e.g. the scene extraction); None or a None answer = the generic completion
        self.requests: list[dict] = []  # B13: every parsed request the stub saw (for pins that read what the narrator was handed)

    def pop(self, req=None):
        """The next scripted narrator entry. ORW-1697: an entry may carry `"match": <text>`; it is then taken only by a request whose messages hold that text, so a stray streaming-with-tools request
        (a background beat, a lifecycle call) can no longer use up a turn's scripted reply and leave the page on the generic "Understood." An entry with no `match` is taken in order, as before."""
        with self.lock:
            if not self.script:
                return None
            if req is None:
                return self.script.pop(0)
            seen = json.dumps(req.get("messages") or [], ensure_ascii=False)
            for i, e in enumerate(self.script):
                m = e.get("match")
                if m is None or m in seen:
                    return self.script.pop(i)
            return None


STUB = _StubState()


class _StubHandler(BaseHTTPRequestHandler):
    # HTTP/1.0 semantics: every response is close-delimited (no content-length juggling on
    # the SSE stream, no chunked framing) — the client reads to EOF. Slow but correct, and
    # this stub serves a handful of requests per test.
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):  # quiet
        pass

    def do_GET(self):  # health / model list probes
        body = json.dumps({"object": "list", "data": [{"id": "stub-narrator"}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            req = {}
        with STUB.lock:
            STUB.requests.append(req)
        stream = bool(req.get("stream"))
        entry = STUB.pop(req) if (stream and req.get("tools")) else None
        if not stream:
            msg = {"role": "assistant", "content": "ok"}
            last = str(((req.get("messages") or [{}])[-1] or {}).get("content") or "")
            if last.startswith("Production note, not for the player.") and STUB.rewrite_script:  # ORW-1623: the one check's rewrite call
                with STUB.lock:
                    msg = {"role": "assistant", "content": STUB.rewrite_script.pop(0)}
            offered = {((t or {}).get("function") or {}).get("name") for t in (req.get("tools") or [])}
            _ua = STUB.utility_answer(req) if (STUB.utility_answer and not offered) else None
            if _ua is not None:  # ORW-1240
                msg = {"role": "assistant", "content": _ua}
            elif "readPlayerMessage" in offered:  # ORW-1290: the reading call (world first): a scripted proposal list, else no tool call (the reading falls back)
                with STUB.lock:
                    rs = STUB.reading_script.pop(0) if STUB.reading_script else None
                if rs:
                    msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "call_read_0", "type": "function", "function": {"name": "readPlayerMessage", "arguments": json.dumps(rs)}}]}
            elif "report_toasts" in offered and STUB.toast_reader:  # ORW-1573
                toasts = STUB.toast_reader((req.get("messages") or [{}])[-1].get("content") or "")
                msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "call_toast_0", "type": "function", "function": {"name": "report_toasts", "arguments": json.dumps({"toasts": toasts})}}]}
            elif "noAction" in offered:  # ORW-1144: the act-first round (closed toolset with noAction); a scripted answer, else no tool call
                with STUB.lock:
                    fs = STUB.forced_script.pop(0) if STUB.forced_script else None
                if fs and fs.get("tool_calls"):
                    msg = {"role": "assistant", "content": None, "tool_calls": [
                        {"id": f"call_af_{i}", "type": "function", "function": {"name": tc["name"], "arguments": json.dumps(tc.get("args") or {})}} for i, tc in enumerate(fs["tool_calls"])]}
            body = json.dumps({
                "id": "stub", "object": "chat.completion", "model": "stub-narrator",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": msg}],
            }).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        # streaming SSE
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.end_headers()

        def emit(delta: dict, finish=None):
            chunk = {"id": "stub", "object": "chat.completion.chunk", "model": "stub-narrator",
                     "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()

        emit({"role": "assistant"})
        if entry is not None and entry.get("tool_calls"):
            # A40: a scripted NATIVE tool call (the fake narrator "decides" to call an engine lever), e.g. {"tool_calls": [{"name": "advanceGame", "args": {}}]}.
            for piece in entry.get("deltas") or []:  # ORW-1573 (slice 2): optional reply text streamed BEFORE the call, in the same round (the narrator writes, then calls)
                emit({"content": piece})
            for i, tc in enumerate(entry["tool_calls"]):
                emit({"tool_calls": [{"index": i, "id": f"call_stub_{i}", "type": "function",
                                      "function": {"name": tc["name"], "arguments": json.dumps(tc.get("args") or {})}}]})
            emit({}, finish="tool_calls")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        if entry is None:
            emit({"content": "Understood."})
        else:
            for piece in entry.get("reasoning") or []:  # A58: optional reasoning-channel deltas (delta.reasoning_content), streamed BEFORE the reply
                emit({"reasoning_content": piece})
            for piece in entry["deltas"]:
                emit({"content": piece})
                if entry["delay"]:
                    time.sleep(entry["delay"])
            # A58 (ORW-229 flake): an optional GATE (a threading.Event) holds the stream open after the last delta, before it finishes, until the test
            # has seen what it needs while the bubble is still streaming. That removes the race between the stub's speed and settle; the timeout only
            # keeps a broken test from hanging the stub forever.
            if entry.get("gate") is not None:
                entry["gate"].wait(timeout=60)
            if entry.get("drop"):  # A57b: the upstream connection silently DROPS - no finish_reason, no [DONE]
                self.wfile.flush()
                self.close_connection = True
                return
        emit({}, finish="stop")
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


# ── boot: engine + FE + stub, one seeded started game ─────────────────────────────────

def _wait_http(url: str, proc, what: str, budget=120):
    for _ in range(budget * 5):  # ORW-414: poll every 0.2 s, same budget in seconds
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"{what} exited early")
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError(f"{what} never became ready")


def _post_json(base: str, path: str, body: dict, timeout=60, headers=None) -> dict:
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def _post_form(base: str, path: str, form: dict, timeout=30, headers=None) -> dict:
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(base + path, data=data, method="POST",
                                 headers={"content-type": "application/x-www-form-urlencoded", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


import urllib.parse  # noqa: E402  (used by _post_form)


@pytest.fixture(scope="module")
def _stack():
    yield from _boot_stack()


def _boot_stack(engine_data_dir=None, create_game=True, engine_env_extra=None, auth_user=None):
    """The shared real-stack boot (engine + FE + scripted stub). Defaults are the long-standing `_stack`: a fresh engine data dir and a seeded started game. ORW-298 passes a PRE-STAGED engine
    data dir (`engine_data_dir`, a save the engine resumes at boot) with `create_game=False`, plus extra engine env (`engine_env_extra`).
    ORW-1144: `auth_user` boots the FE with real auth (AUTH_ENABLED=true, no loopback bypass), creates that admin, logs in, and yields the session `cookie` header dict as `auth` (an anonymous stack has no
    owner, so the per-turn sync ledger records nothing); the engine-direct seed game is skipped (the user plays through the FE's own new-game door)."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception:
        pytest.skip("playwright not installed")
    dist = os.path.join(REPO, "dist", "main.js")
    if not os.path.isfile(dist):
        pytest.skip("engine bundle missing — run `npm run build` at the repo root")

    # The canonical-binding store (orwell_game_session.json, first-writer-wins) lives in the FE data dir. ORW-414: this stack gets its OWN empty data dir
    # (ORWELL_DATA_DIR_FE below), so no stale binding from an earlier boot can exist and no other test stack shares it (the old shared frontend/data
    # state forced the browser tests to run one at a time).
    fe_data = tempfile.mkdtemp(prefix="orwell-m03-data-")

    stub = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)  # ORW-1606: bind port 0 and read the real port back (no probe window)
    stub_port = stub.server_address[1]
    threading.Thread(target=stub.serve_forever, daemon=True).start()

    # ORW-1606: each server takes its port per start attempt and is started again on a lost port race (see `_ports.boot_server`).
    engine_data = engine_data_dir or tempfile.mkdtemp(prefix="orwell-m03-engine-")  # ORW-414: one dir for the whole stack, so a snapshot helper can stop/restore/restart the engine on it

    def _spawn_engine(port):
        env = dict(os.environ, ORWELL_DATA_DIR=engine_data, ORWELL_ENGINE_PORT=str(port), **(engine_env_extra or {}))
        log = f"/tmp/m03-engine-{port}.log"
        return subprocess.Popen(["node", dist], cwd=REPO, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    def _close_stub():
        try:
            stub.shutdown()
            stub.server_close()
        except Exception:
            pass

    try:
        engine, ebase = boot_server(_spawn_engine, ready_path="/player/tools", budget_s=60)
    except RuntimeError as exc:
        _close_stub()
        raise AssertionError(f"engine never came up: {exc}")
    fe_db = os.path.join(tempfile.mkdtemp(prefix="orwell-m03-fe-"), "app.db")  # ORW-1054: exposed as the stack's `fe_db`, so a tool reads THIS run's database, never a glob of /tmp
    fe_env = dict(
        os.environ,
        ORWELL_GAME_BUILD="1", AUTH_ENABLED=("true" if auth_user else "false"), LOCALHOST_BYPASS=("false" if auth_user else "true"),
        ORWELL_ENGINE_MCP_URL=ebase,
        PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
        DATABASE_URL="sqlite:///" + fe_db,
        ORWELL_DATA_DIR_FE=fe_data,
    )
    fe_logs = []

    def _spawn_fe(port):
        log = f"/tmp/m03-fe-{port}.log"
        fe_logs.append(log)
        return subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
                                cwd=FRONTEND, env=fe_env, stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    try:
        fe, fbase = boot_server(_spawn_fe, ready_path="/openapi.json", budget_s=120)
    except RuntimeError as exc:
        engine.terminate()
        try:
            engine.wait(timeout=10)
        except Exception:
            engine.kill()
        _close_stub()
        raise AssertionError(f"front-end never came up: {exc}")
    fe_log = fe_logs[-1]
    engine_ref = [engine]  # ORW-414: the CURRENT engine process (a walk-snapshot restart swaps it); teardown stops whatever is in here
    try:
        auth = {}
        if auth_user:
            _post_json(fbase, "/api/auth/setup", {"username": auth_user, "password": "orw1144-pass-word"})
            lr = urllib.request.Request(fbase + "/api/auth/login", data=json.dumps({"username": auth_user, "password": "orw1144-pass-word"}).encode(), method="POST",
                                        headers={"content-type": "application/json"})
            with urllib.request.urlopen(lr, timeout=30) as resp:
                cookie = next((v.split(";", 1)[0] for k, v in resp.getheaders() if k.lower() == "set-cookie" and v.startswith("orwell_session=")), "")
            assert cookie, "login set no session cookie"
            auth = {"Cookie": cookie}

        # Point the FE's model resolution at the stub (skip_probe: the stub is not a real
        # provider fleet; endpoint kind auto-detects OpenAI-compatible).
        # endpoint_kind is EXPLICIT: "auto" infers the kind from recognizable hosts
        # (openrouter.ai etc.) and resolves NOTHING for a loopback stub — the stream path
        # then builds an empty request URL and every narration round reads blank.
        ep = _post_form(fbase, "/api/model-endpoints", {
            "name": "m03-stub", "base_url": f"http://127.0.0.1:{stub_port}/v1",
            "api_key": "stub-key", "skip_probe": "true", "endpoint_kind": "openai",
        }, headers=auth)
        import importlib
        sys.path.insert(0, FRONTEND)
        settings_mod = importlib.import_module("src.settings")
        sfile = os.path.join(fe_data, "settings.json")
        cur = {}
        if os.path.exists(sfile):
            with open(sfile, encoding="utf-8") as fh:
                cur = json.load(fh)
        prior_settings = dict(cur)  # restored on teardown — the file is SHARED checkout state
        cur.update({"default_model": "stub-narrator", "default_endpoint_id": ep["id"]})
        tmp = sfile + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cur, fh, indent=2)
        os.replace(tmp, sfile)
        # The settings file rides a ~2s TTL cache in the FE — a turn kicked inside the
        # window resolves the PRIOR (dead) endpoint and 503s "No model endpoint
        # configured" (the golden driver's configure-race lesson). Verify-poll until the
        # stub actually resolves before any turn runs.
        deadline = time.time() + 15
        resolved = {}
        while time.time() < deadline:
            try:
                resolved = json.loads(urllib.request.urlopen(
                    urllib.request.Request(fbase + "/api/default-chat", headers=auth), timeout=5).read() or b"{}")
            except Exception:
                resolved = {}
            if resolved.get("model") == "stub-narrator":
                break
            time.sleep(1.0)
        if resolved.get("model") != "stub-narrator":
            raise RuntimeError(f"default-chat never resolved the stub model: {resolved}")

        # A seeded, STARTED game — engine-direct (the chat casting walk is the golden
        # driver's job, not this pin's; convergence only requires started !== false).
        if create_game and not auth_user:
            r = _post_json(ebase, "/player/call",
                           {"name": "createCharacter", "args": {"playerName": "P", "seed": SEED}})
            if "result" not in r:
                raise RuntimeError(f"createCharacter failed: {r}")

        yield {"fe": fbase, "engine": ebase, "settings": sfile, "prior": prior_settings,
               "endpoint_id": ep["id"], "fe_data": fe_data, "fe_db": fe_db, "fe_log": fe_log, "auth": auth,
               "engine_data": engine_data, "engine_ref": engine_ref, "engine_spawn": _spawn_engine}
    finally:
        # Restore the shared settings file — the stub endpoint/model must not leak into
        # later tests or dirty the checkout (the golden driver's shared-frontend/data lesson).
        try:
            tmp2 = sfile + ".tmp"
            with open(tmp2, "w", encoding="utf-8") as fh:
                json.dump(prior_settings, fh, indent=2)
            os.replace(tmp2, sfile)
        except Exception:
            pass
        for p in (fe, engine_ref[0]):
            p.terminate()
            try:
                p.wait(timeout=10)
            except Exception:
                p.kill()
        stub.shutdown()


def _kick_turn_async(fbase: str, text: str, session: str):
    """Kick a turn over the socket in a daemon thread (the 'third device' starting the run) and drain it to completion so the server never blocks on
    backpressure. ORW-44 S4b3: the game build is WebSocket-only, so the old plain-HTTP chat_stream POST is gone."""
    from _ws_turn_driver import ws_turn

    def run():
        try:
            ws_turn(fbase, session, text, timeout=180)
        except Exception as e:  # diagnosis must never be silent — the joiner asserts on it
            print(f"[m03] ws turn kick failed: {type(e).__name__}: {e}", flush=True)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def _canon(stack) -> str:
    """ORW-1392 root cause: the held-reply tests read the canonical game-session id that the FIRST test's warm turn bound, so any earlier failure, a rerun of one test or a
    re-ordered shard left them with `None` (or a stale scripted reply) and they failed one after another. Every test now gets the id from here: the bound one when there is one,
    else it binds it with its own warm turn (a real FE chat row, one scripted reply)."""
    fbase = stack["fe"]

    def bound() -> str:
        return json.loads(urllib.request.urlopen(fbase + "/api/orwell/game-session", timeout=10).read()).get("sessionId") or ""
    got = bound()
    if got:
        return got
    _set_hold(stack, False)
    try:
        sess = _post_form(fbase, "/api/session", {"name": "m03-canon", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack["endpoint_id"]}).get("id")
        assert sess, "could not create the FE chat session that binds the canonical game session"
        STUB.script.append({"deltas": ["The house settles."], "delay": 0})
        _kick_turn_async(fbase, "Take stock of the house.", sess).join(timeout=120)
        deadline = time.time() + 15
        while time.time() < deadline and not got:
            got = bound()
            if not got:
                time.sleep(0.5)
    finally:
        _set_hold(stack, True)
    assert got, "no canonical game session bound after the warm turn"
    return got


@pytest.fixture(autouse=True)
def _fresh_stub_script():
    """ORW-1392 root cause (second half): the scripted-reply queues are module-wide, so an entry a failed or skipped test never consumed (often a gated one) was taken by the next
    test's turn and never released. Each test starts with empty queues."""
    for q in (STUB.script, STUB.reading_script, STUB.forced_script, STUB.rewrite_script):
        q.clear()
    yield


_SAMPLE_JS = """
() => {
  const box = document.getElementById('chat-history');
  if (!box) return { ready: false };
  const ai = Array.from(box.querySelectorAll('.msg.msg-ai'))
    .filter(el => !(el.style && el.style.display === 'none'));
  return {
    ready: true,
    count: ai.length,
    bodies: ai.map(el => (el.textContent || '').trim()),
  };
}
"""


_SETTLED_JS = """
() => {
  const box = document.getElementById('chat-history');
  if (!box) return false;
  const els = Array.from(box.querySelectorAll('.msg.msg-ai')).filter(el => (el.textContent || '').includes('beat-79'));
  if (els.length !== 1) return false;
  const el = els[0];
  const cm = window.chatModule;
  const live = !!(cm && cm.hasActiveStream && cm.hasActiveStream(window.sessionModule && window.sessionModule.getCurrentSessionId && window.sessionModule.getCurrentSessionId()));
  return !!(el.dataset && el.dataset.dbId) && !el.classList.contains('streaming') && !live;
}
"""


def _set_one_check(stack, on: bool) -> None:
    """ORW-1623: the owner's `game_one_check` setting (the one check before display, with a rewrite) for the NEXT turn of this stack; it only runs with the hold on (the default). Read per turn through the ~2s settings cache."""
    sfile = stack["settings"]
    cur = {}
    if os.path.exists(sfile):
        with open(sfile, encoding="utf-8") as fh:
            cur = json.load(fh)
    unchanged = bool(cur.get("game_one_check", True)) == bool(on)  # ORW-414: absent means the default (ON)
    cur["game_one_check"] = bool(on)
    tmp = sfile + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cur, fh, indent=2)
    os.replace(tmp, sfile)
    if unchanged:
        return  # ORW-414: the value the cache can hold is already the one wanted, so there is nothing to wait out
    time.sleep(3.0)  # past the settings cache TTL


def _set_hold(stack, on: bool) -> None:
    """ORW-1235: the owner's "hold until checked" setting (`game_hold_until_checked`, default ON) for the NEXT turn of this stack. It is read per turn through the FE's ~2s settings cache."""
    sfile = stack["settings"]
    cur = {}
    if os.path.exists(sfile):
        with open(sfile, encoding="utf-8") as fh:
            cur = json.load(fh)
    unchanged = bool(cur.get("game_hold_until_checked", True)) == bool(on)  # ORW-414: absent means the default (ON)
    cur["game_hold_until_checked"] = bool(on)
    tmp = sfile + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cur, fh, indent=2)
    os.replace(tmp, sfile)
    if unchanged:
        return  # ORW-414: the value the cache can hold is already the one wanted, so there is nothing to wait out
    time.sleep(3.0)  # past the settings cache TTL


# ORW-293c: no automatic rerun. Every framed turn lands in the module stack's ONE canonical session, and this test asserts "exactly one" of fixed texts, so a rerun
# after a failed first attempt sees attempt 1's rows and fails for an unrelated reason (the CI "shown 2 times" artifact), hiding the real first failure.
@pytest.mark.flaky(reruns=0)
def test_second_window_joins_mid_generation_and_converges(_stack):
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    # ORW-1235: progressive text in a game turn only exists with the hold OFF (owner ruling 2026-12-01, hold until checked); this pin keeps the streaming fallback honest.
    # The held mode (the default) is pinned by `test_a_joiner_during_a_held_reply_waits_then_converges` below.
    _set_hold(_stack, False)

    # A REAL FE chat-session row — the mirror stream 404s a non-row id (#1085's lesson),
    # and /api/chat_stream refuses an unknown session outright. The session carries the
    # stub ENDPOINT too: the stream path resolves the session's own endpoint, and a
    # session without one 503s "No model endpoint configured" on every round.
    sess = _post_form(fbase, "/api/session", {
        "name": "m03-midgen", "model": "stub-narrator", "skip_validation": "true",
        "endpoint_id": _stack["endpoint_id"],
    }).get("id")
    assert sess, "could not create the FE chat session"

    # One warm scripted turn binds the canonical game session + proves the plumbing.
    STUB.script.append({"deltas": ["The house settles."], "delay": 0})
    warm = _kick_turn_async(fbase, "Take stock of the house.", sess)
    warm.join(timeout=120)
    # The canonical binding must resolve to a live row before the mirror can subscribe.
    # Poll: the bind can land a beat after the stream closes (post-turn bookkeeping).
    got = {}
    deadline = time.time() + 15
    while time.time() < deadline:
        got = json.loads(urllib.request.urlopen(
            fbase + "/api/orwell/game-session", timeout=10).read())
        if got.get("sessionId"):
            break
        time.sleep(0.5)
    assert got.get("sessionId"), f"no canonical game session bound after the warm turn: {got}"

    # Arm the SLOW turn and kick it from the 'third device'.
    STUB.script.append({"deltas": SLOW_DELTAS, "delay": SLOW_DELAY_S})
    slow = _kick_turn_async(fbase, "Walk the memory wall and take it all in.", sess)

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:
            pytest.skip(f"chromium unavailable: {e}")
        ctx_a = browser.new_context()
        page_a = ctx_a.new_page()
        page_a.goto(fbase + "/", wait_until="load", timeout=30000)

        # Window A must attach to the LIVE stream: partial slow-turn text before settle.
        partial_a = ""
        timeline_a: list[tuple[float, int]] = []  # (t, len) of the slow bubble per poll
        t0 = time.time()
        deadline = time.time() + 30
        while time.time() < deadline:
            s = page_a.evaluate(_SAMPLE_JS)
            bodies = s.get("bodies") or []
            live = [b for b in bodies if "beat-00" in b]
            if live:
                timeline_a.append((round(time.time() - t0, 2), len(live[-1])))
                if not partial_a:
                    partial_a = live[-1]
                if "beat-79" in live[-1]:
                    break
            page_a.wait_for_timeout(250)
        print(f"[m03] window A bubble timeline (t, chars): {timeline_a[:20]}", flush=True)
        if not partial_a:
            diag = page_a.evaluate(
                "() => ({ sid: window.sessionModule && window.sessionModule.getCurrentSessionId"
                " && window.sessionModule.getCurrentSessionId(),"
                " html: (document.getElementById('chat-history') || {innerHTML: '<none>'})"
                ".innerHTML.slice(0, 600) })")
            raise AssertionError(
                f"window A never showed the in-flight narration (mirror attach failed) — {diag}")
        assert SLOW_TEXT not in partial_a, \
            "window A only saw the SETTLED text — the stream finished before the join; widen SLOW_DELTAS"

        # Mid-generation: open window B NOW (a separate context — a second device).
        ctx_b = browser.new_context()
        page_b = ctx_b.new_page()
        page_b.goto(fbase + "/", wait_until="load", timeout=30000)
        partial_b = ""
        deadline = time.time() + 20
        while time.time() < deadline:
            s = page_b.evaluate(_SAMPLE_JS)
            bodies = s.get("bodies") or []
            live = [b for b in bodies if "beat-00" in b]
            if live:
                partial_b = live[-1]
                break
            page_b.wait_for_timeout(250)
        assert partial_b, "window B never attached to the in-flight generation (the mid-gen join)"

        # Settle, then both windows must converge on the identical full narration —
        # exactly one bubble carrying it per window (no dup, no strip — #1086/#873 class).
        slow.join(timeout=120)

        def settled(page):
            # ORW-293: wait for the SETTLE signal, not for the last token. The old check returned as soon as "beat-79" appeared, so a window could be sampled
            # mid-settle (the live holder before its action footer / reconcile) while the other, rendered from history, was already final: a spurious "F5 parity
            # broken" (a trailing retry glyph and a missing space on window A). Settled = the slow bubble carries its persisted id, is no longer streaming,
            # and the page has no stream in flight, held for two consecutive polls. The equality assertion below is unchanged.
            deadline2 = time.time() + 30
            stable = 0
            while time.time() < deadline2:
                st = page.evaluate(_SETTLED_JS)
                stable = stable + 1 if st else 0
                if stable >= 2:
                    return page.evaluate(_SAMPLE_JS)
                page.wait_for_timeout(400)
            return page.evaluate(_SAMPLE_JS)

        sa, sb = settled(page_a), settled(page_b)
        full_a = [b for b in sa["bodies"] if "beat-79" in b]
        full_b = [b for b in sb["bodies"] if "beat-79" in b]
        assert len(full_a) == 1, f"window A must hold exactly one settled slow-turn bubble: {sa}"
        assert len(full_b) == 1, f"window B must hold exactly one settled slow-turn bubble: {sb}"
        for i, piece in enumerate((f"beat-{j:02d}" for j in (0, 26, 52, 79))):
            assert piece in full_a[0] and piece in full_b[0], \
                f"settled narration truncated (missing {piece}) — A={full_a[0][:80]!r} B={full_b[0][:80]!r}"
        assert full_a[0] == full_b[0], (
            "F5 parity broken: the two windows settled on DIFFERENT transcripts —\n"
            f"A: {full_a[0][:120]!r}\nB: {full_b[0][:120]!r}")

        browser.close()


# ── ORW-1235: the same two-window join with the reply HELD until checked (the default) ──────────────────────────────────────────────────────────────
# Deterministic: the stub streams the whole reply at once and then holds its stream open on a GATE the test releases, so the turn is in flight (and the
# reply held) for exactly as long as the test needs; no sleeps, no poll counts. While held, every window must show the waiting state, and a window that
# joins or reloads must have received the server's in-flight signal (the chat subscribe ack's `running`, turned into `orwell:ws-run-inflight`).
HELD_DELTAS = [f"held-{i:02d}. " for i in range(80)]

_HELD_SAMPLE_JS = """
() => {
  const box = document.getElementById('chat-history');
  if (!box) return { ready: false };
  const ai = Array.from(box.querySelectorAll('.msg.msg-ai')).filter(el => !(el.style && el.style.display === 'none'));
  return { ready: true, bodies: ai.map(el => (el.textContent || '').trim()), waiting: ai.some(el => !!el.querySelector('.ai-spinner, [data-held-writing]')),
           inflight: window.__inflight || 0 };
}
"""

_HELD_WAITING_JS = """
() => {
  const box = document.getElementById('chat-history');
  if (!box) return false;
  const ai = Array.from(box.querySelectorAll('.msg.msg-ai')).filter(el => !(el.style && el.style.display === 'none'));
  return ai.some(el => !!el.querySelector('.ai-spinner, [data-held-writing]')) && !ai.some(el => (el.textContent || '').includes('held-00'));
}
"""

_INFLIGHT_PROBE = "window.__inflight = 0; window.addEventListener('orwell:ws-run-inflight', () => { window.__inflight++; });"

_HELD_SETTLED_JS = _SETTLED_JS.replace("beat-79", "held-79")
_HELD_REPLY_JS = "() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).filter(e => (e.textContent || '').includes('held-79')).map(e => ({ db: (e.dataset && e.dataset.dbId) || '', body: ((e.querySelector('.body') || {}).textContent || '').trim() }))"


@pytest.mark.flaky(reruns=0)
def test_a_joiner_during_a_held_reply_waits_then_converges(_stack):
    """With the hold on, no window sees part of the reply: two windows that open while the reply is held, and one of them reloaded mid-hold, all receive
    the in-flight signal and show the waiting state (the "Responding" spinner, never a blank pane); after release both settle on one identical bubble."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    sess = _post_form(fbase, "/api/session", {
        "name": "m03-held", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": _stack["endpoint_id"],
    }).get("id")
    assert sess, "could not create the FE chat session"
    STUB.script.append({"deltas": ["The house settles again."], "delay": 0})
    _kick_turn_async(fbase, "Take stock of the house again.", sess).join(timeout=120)

    release = threading.Event()
    STUB.script.append({"deltas": HELD_DELTAS, "delay": 0, "gate": release})
    slow = _kick_turn_async(fbase, "Walk the hallway and look at every door.", sess)

    def waits(page, label):
        try:
            page.wait_for_function(_HELD_WAITING_JS, timeout=30000)
        except Exception:
            raise AssertionError(f"{label} never showed the waiting state while the reply was held: {page.evaluate(_HELD_SAMPLE_JS)}")
        # ORW-1392: the socket's frames arrive in an order the machine's load decides, so the spinner can be mounted by an earlier frame of the same socket; the in-flight signal is waited for, not sampled at the first spinner
        try:
            page.wait_for_function("() => (window.__inflight || 0) >= 1", timeout=30000)
        except Exception:
            raise AssertionError(f"{label} never received the in-flight signal: {page.evaluate(_HELD_SAMPLE_JS)}")

    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as e:
                pytest.skip(f"chromium unavailable: {e}")
            ctx_a, ctx_b = browser.new_context(), browser.new_context()
            ctx_a.add_init_script(_INFLIGHT_PROBE)
            ctx_b.add_init_script(_INFLIGHT_PROBE)
            page_a = ctx_a.new_page()
            page_a.goto(fbase + "/", wait_until="load", timeout=30000)
            waits(page_a, "window A (joined while held)")
            page_b = ctx_b.new_page()  # a second device joins while the reply is still held
            page_b.goto(fbase + "/", wait_until="load", timeout=30000)
            waits(page_b, "window B (joined while held)")
            page_a.reload(wait_until="load", timeout=30000)  # the single-window reload during the hold: same mechanism
            waits(page_a, "window A after a reload while held")

            release.set()
            slow.join(timeout=120)

            def settled(page):
                page.wait_for_function(_HELD_SETTLED_JS, timeout=60000)
                return page.evaluate(_HELD_SAMPLE_JS)

            settled(page_a), settled(page_b)
            # Compare the REPLY, not the bubble chrome: the role header, the retry glyph and the adaptive-ink styling are decorated asynchronously per window
            # (the ORW-293 artifact class), while the reply body and the saved message id are what the player reads and what was stored.
            ra, rb = page_a.evaluate(_HELD_REPLY_JS), page_b.evaluate(_HELD_REPLY_JS)
            assert len(ra) == 1 and len(rb) == 1, f"each window holds exactly one settled reply bubble: A={ra} B={rb}"
            assert ra[0]["db"] and ra[0]["db"] == rb[0]["db"], f"both windows show the same saved message: A={ra[0]['db']!r} B={rb[0]['db']!r}"
            assert ra[0]["body"] == rb[0]["body"] == "".join(HELD_DELTAS).strip(), (
                f"the delivered reply differs between windows or from the whole reply:\nA: {ra[0]['body'][:160]!r}\nB: {rb[0]['body'][:160]!r}")
            browser.close()
    finally:
        release.set()  # never leave the stub's stream open


# ORW-1306: the waiting state is the spinner, or the "writing" place-holder that replaces it once the reply is held (never both)
_SPINNERS_JS = "() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length"
_LIVE_JS = """() => { const cm = window.chatModule, sm = window.sessionModule; const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId();
  const btn = document.querySelector('.send-btn');
  return { live: !!(cm && cm.hasActiveStream && cm.hasActiveStream(cur)), mode: btn && btn.getAttribute('data-mode'),
           spinners: document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length }; }"""


def _type_send(page, text):
    page.wait_for_function("() => { const m = document.querySelector('#message'); return !!m && !m.disabled; }", timeout=60000)
    page.click("#message", timeout=30000)
    page.fill("#message", text, timeout=30000)
    page.keyboard.press("Enter")


@pytest.mark.flaky(reruns=0)
def test_stop_during_a_held_reply_clears_an_observing_window(_stack):
    """ORW-1235 (REVIEW-U): the player sends (one spinner, never two, while the reply is held), reloads during the hold (the window is now an OBSERVER of its
    own run) and presses Stop: the waiting spinner goes, the window is not left 'live', and it can send again. A stopped run must end for observers too."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    assert canon, "the module stack has a canonical game session (bound by the earlier turns)"
    release = threading.Event()
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as e:
                pytest.skip(f"chromium unavailable: {e}")
            ctx = browser.new_context()
            ctx.add_init_script(_INFLIGHT_PROBE)
            page = ctx.new_page()
            page.goto(fbase + "/", wait_until="load", timeout=30000)
            page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)

            STUB.script.append({"deltas": ["stopme-00. stopme-01."], "delay": 0, "gate": release})
            _type_send(page, "Look out of the window for a while.")
            page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length >= 1", timeout=30000)
            most = 0
            for _ in range(8):  # the sender's own wait: one spinner, never a second one from the in-flight signal
                most = max(most, page.evaluate(_SPINNERS_JS))
                page.wait_for_timeout(250)
            assert most == 1, f"the sending window showed {most} spinners while its reply was held"

            page.reload(wait_until="load", timeout=30000)  # now an observer of its own run
            try:
                page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length === 1", timeout=30000)
            except Exception:
                raise AssertionError("the reloaded window shows no waiting state while its own reply is held: "
                                     f"{page.evaluate(_LIVE_JS)} inflight={page.evaluate('window.__inflight || 0')} "
                                     f"ws={page.evaluate('() => window.OrwellWs ? [window.OrwellWs.mode && window.OrwellWs.mode(), window.OrwellWs.isChatSubscribed && window.OrwellWs.isChatSubscribed()] : null')} "
                                     f"bodies={[b[-60:] for b in page.evaluate(_HELD_SAMPLE_JS)['bodies'][-3:]]}")

            # ORW-1388: and it STAYS one. The reload's own "is a reply still being written?" probe must not draw a second indicator beside the socket's.
            counts = []
            for _ in range(16):
                counts.append(page.evaluate(_SPINNERS_JS))
                page.wait_for_timeout(250)
            assert set(counts) == {1}, f"the reloaded window's waiting indicators while its reply was held: {counts}"

            stopped = _post_json(fbase, f"/api/chat/stop/{canon}", {})
            assert stopped.get("stopped") is True, f"the held run was not stoppable: {stopped}"
            try:
                page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length === 0", timeout=20000)
            except Exception:
                raise AssertionError(f"the observing window kept its waiting spinner after Stop: {page.evaluate(_LIVE_JS)}")
            page.wait_for_function(
                "() => { const cm = window.chatModule, sm = window.sessionModule; const cur = sm && sm.getCurrentSessionId && sm.getCurrentSessionId(); return !(cm && cm.hasActiveStream && cm.hasActiveStream(cur)); }",
                timeout=20000)
            assert "stopme" not in " ".join(page.evaluate(_HELD_SAMPLE_JS)["bodies"]), "a stopped held reply is never shown"

            release.set()
            STUB.script.append({"deltas": ["after-stop reply."], "delay": 0})
            _type_send(page, "Never mind, sit down instead.")
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('after-stop reply'))",
                                   timeout=60000)
            browser.close()
    finally:
        release.set()


@pytest.mark.flaky(reruns=0)
def test_send_stop_send_keeps_the_second_turns_waiting_state(_stack):
    """ORW-1235: the player sends, presses Stop while the reply is held, and sends again at once. The stopped run's end-of-run signal must not settle the NEW
    turn: the second turn shows its waiting spinner (never none) until its own reply lands, and that reply is delivered."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    first, second = threading.Event(), threading.Event()
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as e:
                pytest.skip(f"chromium unavailable: {e}")
            page = browser.new_context().new_page()
            page.goto(fbase + "/", wait_until="load", timeout=30000)
            page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)

            first_entry = {"deltas": ["firstrun-00."], "delay": 0, "gate": first}
            STUB.script.append(first_entry)
            _type_send(page, "Count the cups on the shelf.")
            page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length >= 1", timeout=30000)
            # Stop as another window presses it (the stop endpoint, no run id); the sender's own button is covered by the ORW-1379 tests below.
            # Stop only once the run has reached the narrator (the stub took its entry): a run stopped before that leaves the entry queued for the NEXT turn.
            _deadline = time.time() + 60
            while time.time() < _deadline and any(e is first_entry for e in STUB.script):
                time.sleep(0.1)
            assert not any(e is first_entry for e in STUB.script), "the first turn never reached the narrator"
            _stopped = False
            while time.time() < _deadline and not _stopped:
                _stopped = _post_json(fbase, f"/api/chat/stop/{canon}", {}).get("stopped") is True
                if not _stopped:
                    time.sleep(0.2)
            assert _stopped, "the first held run never became stoppable"
            STUB.script.append({"deltas": ["secondrun-00."], "delay": 0, "gate": second})
            _type_send(page, "Forget the cups, sit by the fire.")
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).some(e => (e.textContent || '').includes('sit by the fire'))", timeout=30000)
            page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length >= 1", timeout=30000)
            low = 9
            for _ in range(16):  # the second turn is held (its gate is closed): its spinner must stay up
                low = min(low, page.evaluate(_SPINNERS_JS))
                page.wait_for_timeout(250)
            assert low >= 1, f"the second turn lost its waiting state while its reply was held: {page.evaluate(_LIVE_JS)}"
            second.set()
            try:
                page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('secondrun-00'))", timeout=60000)
            except Exception:
                with open(_stack["fe_log"], encoding="utf-8", errors="replace") as fh:
                    tail = [l for l in fh.read().splitlines() if "agent-run" in l or "secondrun" in l or "held-reply" in l or "ws" in l.lower()][-25:]
                raise AssertionError(f"the second reply never landed: {page.evaluate(_HELD_SAMPLE_JS)['bodies'][-3:]} live={page.evaluate(_LIVE_JS)} stub_left={[e.get('deltas') for e in STUB.script]}\n" + "\n".join(tail))
            assert "firstrun-00" not in " ".join(page.evaluate(_HELD_SAMPLE_JS)["bodies"]), "the stopped reply is never shown"
            browser.close()
    finally:
        first.set()
        second.set()


# The live socket answers late (a phone, a busy box): every inbound frame is held back, in order.
_SLOW_SOCKET = """(() => { const W = window.WebSocket;
  window.WebSocket = function (u, p) { const s = p ? new W(u, p) : new W(u);
    Object.defineProperty(s, 'onmessage', { set(fn) { s.addEventListener('message', (e) => setTimeout(() => fn(e), 900)); } });
    return s; };
  Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 }); window.WebSocket.prototype = W.prototype; })();"""


@pytest.mark.flaky(reruns=0)
def test_a_reload_with_a_slow_socket_shows_one_waiting_indicator(_stack):
    """ORW-1388: reload while the reply is held, with the socket answering after the page has already asked the server over HTTP whether a reply is being
    written. The player sees ONE waiting indicator, never a second one beside it."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    assert canon, "the module stack has a canonical game session (bound by the earlier turns)"
    release = threading.Event()
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as e:
                pytest.skip(f"chromium unavailable: {e}")
            page = browser.new_context().new_page()
            page.goto(fbase + "/", wait_until="load", timeout=30000)
            page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
            STUB.script.append({"deltas": ["onewait-00."], "delay": 0, "gate": release})
            _type_send(page, "Listen at the door for a moment.")
            page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length >= 1", timeout=30000)

            page.add_init_script(_SLOW_SOCKET)
            page.add_init_script(_INFLIGHT_PROBE)
            page.reload(wait_until="load", timeout=30000)
            page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length >= 1", timeout=30000)
            # the waiting state is the socket's own: never an indicator drawn before the socket said a reply is being written (the other face of the same race:
            # test_a_joiner_during_a_held_reply_waits_then_converges saw a waiting state with no in-flight signal behind it)
            page.wait_for_function("() => (window.__inflight || 0) >= 1", timeout=30000)  # ORW-1392: waited for, not sampled: the slow socket's frames land in a load-dependent order
            counts = []
            for _ in range(24):
                counts.append(page.evaluate(_SPINNERS_JS))
                page.wait_for_timeout(250)
            assert set(counts) == {1}, f"the reloaded window's waiting indicators while its reply was held: {counts}"
            release.set()
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('onewait-00'))",
                                   timeout=60000)
            page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length === 0", timeout=20000)
            browser.close()
    finally:
        release.set()


_BUTTON_JS = "() => { const b = document.querySelector('.send-btn'); return !!b && b.dataset.mode === 'streaming' && b.title === 'Stop generation'; }"


def _open_game_page(pw, fbase, canon):
    try:
        browser = pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"chromium unavailable: {e}")
    page = browser.new_context().new_page()
    page.goto(fbase + "/", wait_until="load", timeout=30000)
    page.wait_for_function("(id) => window.sessionModule && window.sessionModule.getCurrentSessionId() === id", arg=canon, timeout=30000)
    return browser, page


def _wait_stub_took(entry):
    deadline = time.time() + 60
    while time.time() < deadline and any(e is entry for e in STUB.script):
        time.sleep(0.1)
    assert not any(e is entry for e in STUB.script), "the turn never reached the narrator"


# ORW-1589: "the turn after Stop never landed" was the page, not the test: on a fast machine the next line went out under 300 ms after the Stop click, and the
# Stop click had armed app.js's 300 ms double-send guard, so the line was dropped (nothing sent, still in the box). test_a_line_sent_right_after_stop_is_sent pins it.
@pytest.mark.flaky(reruns=0)
def test_the_sending_window_keeps_stop_and_stops_its_own_run(_stack):
    """ORW-1379: while its reply is held the SENDING window's button stays Stop; a late end-of-run signal of an older run changes nothing; pressing Stop
    stops that very run (the request names it), and the next turn is answered as usual."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    try:
        with sync_playwright() as pw:
            browser, page = _open_game_page(pw, fbase, canon)
            stops = []
            page.on("request", lambda r: stops.append(r.url) if "/api/chat/stop/" in r.url else None)
            entry = {"deltas": ["ownstop-00."], "delay": 0, "gate": gate}
            STUB.script.append(entry)
            _type_send(page, "Watch the garden for a while.")
            _wait_stub_took(entry)
            page.wait_for_timeout(2500)   # well past the hand-off to the socket
            assert page.evaluate(_BUTTON_JS), f"the sending window lost its Stop button while its reply was held: {page.evaluate(_LIVE_JS)}"
            run_id = page.evaluate("() => window.OrwellWs.lastRunId()")
            assert run_id

            # a late end-of-run signal that belongs to an older run
            page.evaluate("() => window.OrwellWs._handleFrame({ t: 'event', ch: 'chat', seq: 0, d: { done: true, runId: 'older-run' } })")
            page.wait_for_timeout(800)
            assert page.evaluate(_SPINNERS_JS) == 1, f"an older run's end-of-run signal cleared this turn's spinner: {page.evaluate(_LIVE_JS)}"
            assert page.evaluate(_BUTTON_JS), "an older run's end-of-run signal took the Stop button away"

            page.click(".send-btn")
            page.wait_for_function("() => document.querySelectorAll('#chat-history .msg.msg-ai .ai-spinner, #chat-history .msg.msg-ai [data-held-writing]').length === 0", timeout=20000)
            page.wait_for_function("() => document.querySelector('.send-btn').dataset.mode !== 'streaming'", timeout=20000)
            deadline = time.time() + 20
            while time.time() < deadline and not stops:
                page.wait_for_timeout(100)
            assert stops and stops[0].endswith(f"/api/chat/stop/{canon}?run_id={run_id}"), f"Stop did not name its own run: {stops} (run {run_id})"
            deadline = time.time() + 20
            status = {}
            while time.time() < deadline:
                status = page.evaluate("async (id) => (await fetch('/api/chat/stream_status/' + id)).json()", canon)
                if status.get("status") != "streaming":
                    break
                page.wait_for_timeout(200)
            assert status.get("status") != "streaming", f"the run was not stopped: {status}"
            gate.set()
            STUB.script.append({"deltas": ["ownstop-next."], "delay": 0})
            diag = []
            page.on("console", lambda m: diag.append("console " + m.type + " " + m.text[:200]))
            page.on("request", lambda r: diag.append("req " + r.method + " " + r.url[-90:]) if "/api/" in r.url else None)
            page.on("response", lambda r: diag.append(f"res {r.status} " + r.url[-90:]) if "/api/chat" in r.url else None)
            page.evaluate("""() => { const o = WebSocket.prototype.send; window.__sent = []; WebSocket.prototype.send = function (d) { window.__sent.push(performance.now().toFixed(0) + ' ' + String(d).slice(0, 220)); return o.call(this, d); };
            }""")
            diag.append("before " + str(page.evaluate(_LIVE_JS)))
            _type_send(page, "Go and make some tea.")
            try:
                page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('ownstop-next'))",
                                       timeout=60000)
            except Exception:  # ORW-1392: this wait failed twice on the CI shard with nothing but "Timeout", so a recurrence names where the turn stopped
                with open(_stack["fe_log"], encoding="utf-8", errors="replace") as fh:
                    tail = [ln[:200] for ln in fh.read().splitlines() if "agent-run" in ln or "ownstop" in ln or "held-reply" in ln][-20:]
                print("DIAG", "\n".join(diag[-60:]))
                print("DIAGSENT", page.evaluate("() => (window.__sent || []).slice(-20)"))
                print("DIAGPAGE", page.evaluate("() => ({composer: document.querySelector('#message').value, store: Object.entries(sessionStorage).filter(([k]) => /out|queue|pend|send/i.test(k)).map(([k, v]) => k + '=' + v.slice(0, 300)), users: Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).slice(-3).map(e => e.className + ' | ' + e.textContent.slice(0, 120)), ws: window.OrwellWs && window.OrwellWs.lastRunId()})"))
                with open(_stack["fe_log"], encoding="utf-8", errors="replace") as fh:
                    print("DIAGLOG", "\n".join([ln[:220] for ln in fh.read().splitlines() if "chat" in ln or "ws" in ln.lower() or "agent" in ln][-60:]))
                raise AssertionError(f"the turn after Stop never landed: {page.evaluate(_HELD_SAMPLE_JS)['bodies'][-3:]} live={page.evaluate(_LIVE_JS)} "
                                     f"stub_left={[e.get('deltas') for e in STUB.script]}\n" + "\n".join(tail))
            page.wait_for_function("() => document.querySelector('.send-btn').dataset.mode !== 'streaming'", timeout=30000)
            assert "ownstop-00" not in " ".join(page.evaluate(_HELD_SAMPLE_JS)["bodies"]), "a stopped held reply is never shown"
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_a_line_sent_right_after_stop_is_sent(_stack):
    """ORW-1589: the player presses Stop on a held reply and sends a line at once (well inside 300 ms). The Stop click armed the composer's 300 ms
    double-send guard, so the line was dropped without a word: nothing went out, it stayed in the box. The line must go out and be answered."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    try:
        with sync_playwright() as pw:
            browser, page = _open_game_page(pw, fbase, canon)
            entry = {"deltas": ["quickstop-00."], "delay": 0, "gate": gate}
            STUB.script.append(entry)
            _type_send(page, "Sweep the porch.")
            _wait_stub_took(entry)
            page.wait_for_function(_BUTTON_JS, timeout=20000)
            page.wait_for_timeout(1000)   # Stop on a HELD reply: a click within 300 ms of sending is the second half of a double send (the test below), not a Stop
            STUB.script.append({"deltas": ["quickstop-next."], "delay": 0})
            # Stop, then the next line, in the same task: the gap is a few milliseconds, as for a player who taps Stop and sends straight away.
            page.evaluate("""() => { const m = document.querySelector('#message');
                document.querySelector('.send-btn').click();
                m.value = 'Sit on the steps instead.'; m.dispatchEvent(new Event('input', { bubbles: true }));
                m.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); }""")
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).some(e => (e.textContent || '').includes('Sit on the steps'))",
                                   timeout=10000)
            assert page.evaluate("() => document.querySelector('#message').value") == "", "the line sent after Stop was left in the message box"
            # the stopped reply stays held (its gate is closed) for the whole test: the stopped run ends without it, and the new line's own reply lands
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('quickstop-next'))",
                                   timeout=60000)
            assert "quickstop-00" not in " ".join(page.evaluate(_HELD_SAMPLE_JS)["bodies"]), "a stopped held reply is never shown"
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_enter_and_a_click_together_send_once_and_do_not_stop_the_reply(_stack):
    """Review of #4331: Enter and a click on the button together. The send empties the box at once, so the click arrives as an EMPTY submit while the
    reply is being written; it must not reach the Stop branch and cancel the reply just sent. One line goes out, it is not stopped, and its reply lands."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    gate = threading.Event()
    try:
        with sync_playwright() as pw:
            browser, page = _open_game_page(pw, fbase, canon)
            stops = []
            page.on("request", lambda r: stops.append(r.url) if "/api/chat/stop/" in r.url else None)
            STUB.script.append({"deltas": ["dblsend-00."], "delay": 0, "gate": gate})
            _type_send(page, "Wave at the camera.")
            page.dispatch_event(".send-btn", "click")   # the click half, at once (no actionability wait): the box is already empty
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).some(e => (e.textContent || '').includes('Wave at the camera'))",
                                   timeout=10000)
            page.wait_for_timeout(1500)
            assert not stops, f"the click half of a double send stopped the reply just sent: {stops}"
            assert page.evaluate(_BUTTON_JS), f"the reply just sent lost its Stop button: {page.evaluate(_LIVE_JS)}"
            users = page.evaluate("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-user')).filter(e => (e.textContent || '').includes('Wave at the camera')).length")
            assert users == 1, f"a double send showed the line {users} times"
            gate.set()
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('dblsend-00'))",
                                   timeout=60000)
            browser.close()
    finally:
        gate.set()


@pytest.mark.flaky(reruns=0)
def test_stop_on_a_streaming_reply_keeps_what_was_shown_and_finishing_frees_the_button(_stack):
    """ORW-1379: an ordinary (streamed, not held) reply. A turn that finishes frees the button by itself; Stop part-way keeps the text already shown."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, False)
    canon = _canon(_stack)
    try:
        with sync_playwright() as pw:
            browser, page = _open_game_page(pw, fbase, canon)
            STUB.script.append({"deltas": ["plainrun-done."], "delay": 0})
            _type_send(page, "Fold the blanket.")
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('plainrun-done'))",
                                   timeout=60000)
            page.wait_for_function("() => document.querySelector('.send-btn').dataset.mode !== 'streaming'", timeout=30000)

            STUB.script.append({"deltas": [f"slowrun-{i:02d}. " for i in range(60)], "delay": 0.5})
            _type_send(page, "Describe the whole kitchen.")
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('slowrun-02'))",
                                   timeout=60000)
            assert page.evaluate(_BUTTON_JS), "no Stop button while the reply streams"
            page.click(".send-btn")
            page.wait_for_function("() => document.querySelector('.send-btn').dataset.mode !== 'streaming'", timeout=20000)
            page.wait_for_timeout(3000)
            text = " ".join(page.evaluate(_HELD_SAMPLE_JS)["bodies"])
            assert "slowrun-02" in text, f"Stop wiped the text already shown: {text[-200:]!r}"
            # ORW-1427: no assertion on the END of the reply here. The stub does not honour a cancel, so after Stop the saved row can be the whole reply or the part shown, and which one the page holds after 3 s depends on when the reconcile lands (this was the intermittent 4/10 red). A real model's run stops at Stop. What is deterministic and kept: the text already shown stays, and the button is freed. The whole-reply ruling is pinned by the held-reply test below.
            browser.close()
    finally:
        _set_hold(_stack, True)


@pytest.mark.flaky(reruns=0)
def test_stop_during_a_held_replys_reveal_shows_the_full_saved_reply(_stack):
    """ORW-1427: (its own word prefix: the streamed test before it leaves "slowrun-" text in the same game session, which let this test see its OWN reply as already shown and press Stop before the reply arrived) a HELD reply (the game default) reaches the page whole and is revealed word by word; Stop shows the REST at once, the full saved reply, never a half-revealed bubble. Either Stop lands mid-reveal (skip paints the rest) or after it (already whole): the end state is the same, so this cannot be racy."""
    from playwright.sync_api import sync_playwright

    fbase = _stack["fe"]
    _set_hold(_stack, True)
    canon = _canon(_stack)
    try:
        with sync_playwright() as pw:
            browser, page = _open_game_page(pw, fbase, canon)
            STUB.script.append({"deltas": ["plainrun-done."], "delay": 0})
            _type_send(page, "Fold the blanket.")
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('plainrun-done'))",
                                   timeout=60000)
            page.wait_for_function("() => document.querySelector('.send-btn').dataset.mode !== 'streaming'", timeout=30000)

            STUB.script.append({"deltas": [f"fullrun-{i:02d}. " for i in range(60)], "delay": 0})
            _type_send(page, "Describe the whole kitchen.")
            page.wait_for_function("() => Array.from(document.querySelectorAll('#chat-history .msg.msg-ai')).some(e => (e.textContent || '').includes('fullrun-02'))",
                                   timeout=60000)
            assert page.evaluate(_BUTTON_JS), "no Stop button while the reply streams"
            page.click(".send-btn")
            page.wait_for_function("() => document.querySelector('.send-btn').dataset.mode !== 'streaming'", timeout=20000)
            page.wait_for_timeout(3000)
            text = " ".join(page.evaluate(_HELD_SAMPLE_JS)["bodies"])
            # the full saved reply (see the docstring)
            # The owner-side ruling: Stop shows the REST AT ONCE, the full saved reply, never a half-revealed bubble that differs from the saved transcript.
            assert "fullrun-59" in text, f"Stop left a half-revealed bubble instead of the full saved reply: {text[-200:]!r}"
            browser.close()
    finally:
        _set_hold(_stack, True)
