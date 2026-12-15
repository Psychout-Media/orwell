"""ORW-1475 acceptance 8: scripted turns are played without a break ACROSS an in-place update of the real stack.

The two units' programs run exactly as on a box (deploy/orwell_slot.py: the BUILT engine and the real front end; the narrator is the scripted stub), and the update is the real switch
(deploy/orwell_switch.py). Across it: one turn is in flight when the update starts, a cast is being written (the marker the updater reads is kept fresh), a socket stream is open, player
turns keep being sent, page requests and engine writes never stop.

Asserts: no failed request, no cut and no repeated turn, every engine write accepted, the switch waited for the turn and the cast, the old processes are gone, and a switch that fails
half way (after the engine moved) leaves the old pair serving, and so does a new front end that answers every health route but cannot play a turn. Prints the longest wait any request saw.
NOT covered here: systemd itself (the units, RuntimeDirectory, capabilities, the sandbox) and the root-run updater on a host. Roles only."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from _ports import free_port
from _ws_turn_driver import WsTurnError, ws_turn
from test_m0_3_midgen_join import FRONTEND, REPO, SEED, STUB, _boot_stack, _post_form, _StubHandler

pytestmark = pytest.mark.browser   # the real-stack lane: it is the one that builds dist/main.js

DEPLOY = os.path.join(REPO, "deploy")
CAST_ACTIVE_S = 2.0
PLAYER, ADMIN = "orw1475-player-secret", "orw1475-admin-secret"


def _get(url, timeout=20, headers=None):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=timeout) as r:
        return r.status, r.read()


def _engine(base, name, args=None):
    """An engine call the way the front end makes it: "restarting, retry" is waited out, anything else is a failure."""
    end = time.time() + 20
    while True:
        req = urllib.request.Request(base + "/player/call", data=json.dumps({"name": name, "args": args or {}}).encode(), method="POST",
                                     headers={"content-type": "application/json", "authorization": f"Bearer {PLAYER}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())["result"]
        except urllib.error.HTTPError as e:
            if e.code != 503 or time.time() > end:
                raise
        time.sleep(0.15)


def _wait(what, fn, secs=180):
    end = time.time() + secs
    last = None
    while time.time() < end:
        try:
            got = fn()
            if got:
                return got
        except Exception as exc:  # noqa: BLE001 - reported on timeout
            last = exc
        time.sleep(0.2)
    raise AssertionError(f"{what} never happened ({last})")


# The front end under test, started through a wrapper so one test step can ship a build that LOOKS healthy and is not: while the marker exists, a new front end answers
# every route but its chat pipeline raises on the first turn.
_WRAPPER = """import os, sys
sys.path.insert(0, os.getcwd())
if os.environ.get("ORWELL_FE_STANDBY") == "1" and os.path.exists(os.environ["ORW1475_BROKEN_BUILD"]):
    import app, routes.chat_routes as chat
    async def broken(*a, **k):
        raise RuntimeError("this build cannot play a turn")
    chat.build_chat_context = broken
from src import fe_serve
sys.exit(fe_serve.main(sys.argv[1:]))
"""


class Box:
    def __init__(self, tmp):
        dist = os.path.join(REPO, "dist", "main.js")
        if not os.path.isfile(dist) or not shutil.which("node"):
            pytest.skip("engine bundle missing — run `npm run build` at the repo root")
        self.short = tempfile.mkdtemp(prefix="sw-", dir="/tmp")   # unix socket paths have a short limit
        self.run = os.path.join(str(tmp), "run")
        self.fe_data = os.path.join(str(tmp), "fe-data")
        for d in (self.run, self.fe_data):
            os.makedirs(d)
        self.engine_port, self.fe_port = free_port(), free_port()
        self.ebase, self.fbase = f"http://127.0.0.1:{self.engine_port}", f"http://127.0.0.1:{self.fe_port}"
        self.logs = {n: os.path.join(str(tmp), f"{n}.log") for n in ("engine", "frontend")}
        base = {k: v for k, v in os.environ.items() if not k.startswith(("ORWELL_ENGINE", "ORWELL_FE", "BBAI_"))}
        base.update(ORWELL_ENGINE_TOKEN=PLAYER, ORWELL_ENGINE_ADMIN_TOKEN=ADMIN, ORWELL_RUN_DIR=self.run)
        self.broken = os.path.join(str(tmp), "broken-build")
        wrapper = os.path.join(str(tmp), "fe_wrapper.py")
        with open(wrapper, "w") as fh:
            fh.write(_WRAPPER)
        eng = dict(base, ORWELL_ENGINE_PORT=str(self.engine_port), ORWELL_DATA_DIR=os.path.join(str(tmp), "engine-data"),
                   ORWELL_SLOT_DIR=os.path.join(self.short, "e"))
        fe = dict(base, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true", ORWELL_ENGINE_MCP_URL=self.ebase,
                  DATABASE_URL="sqlite:///" + os.path.join(str(tmp), "app.db"), ORWELL_DATA_DIR_FE=self.fe_data, ORWELL_INFLIGHT_DIR=self.fe_data,
                  ORWELL_PORT=str(self.fe_port), ORWELL_BIND_HOST="127.0.0.1", ORWELL_SLOT_DIR=os.path.join(self.short, "f"), ORW1475_BROKEN_BUILD=self.broken)
        self.engine_sock = os.path.join(self.short, "e", "control.sock")
        self.fe_sock = os.path.join(self.short, "f", "control.sock")
        self.engine = subprocess.Popen([sys.executable, os.path.join(DEPLOY, "orwell_slot.py"), "engine", "--", shutil.which("node"), dist],
                                       cwd=REPO, env=eng, stdout=open(self.logs["engine"], "w"), stderr=subprocess.STDOUT)
        self.fe = subprocess.Popen([sys.executable, os.path.join(DEPLOY, "orwell_slot.py"), "frontend", "--", sys.executable, wrapper, "app:app",
                                    "--timeout-graceful-shutdown", "10"], cwd=FRONTEND, env=fe, stdout=open(self.logs["frontend"], "w"), stderr=subprocess.STDOUT)

    def drive(self, *args, run_dir=None):
        return [sys.executable, os.path.join(DEPLOY, "orwell_switch.py"), *args, "--engine-sock", self.engine_sock, "--fe-sock", self.fe_sock,
                "--run-dir", run_dir or self.run, "--cast-active", str(CAST_ACTIVE_S), "--spare-mb", "64"]

    def units(self):
        r = subprocess.run(self.drive("check"), capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        return json.loads(r.stdout)

    def tail(self):
        return "\n".join(f"--- {n}\n" + open(p, errors="replace").read()[-4000:] for n, p in self.logs.items())

    def close(self):
        for p in (self.fe, self.engine):
            p.terminate()
        codes = []
        for p in (self.fe, self.engine):
            try:
                codes.append(p.wait(60))
            except subprocess.TimeoutExpired:
                p.kill()
                codes.append(None)
        shutil.rmtree(self.short, ignore_errors=True)
        return codes


def _alive(pid):
    try:
        with open(f"/proc/{pid}/status") as fh:
            return "State:\tZ" not in fh.read()
    except FileNotFoundError:
        return False


def _turn(box, sid, text, cid, refused):
    """One player turn, as the page sends it: held for an update, it waits the asked time and re-sends the SAME turn."""
    end = time.time() + 120
    while True:
        try:
            return ws_turn(box.fbase, sid, text, timeout=120, client_msg_id=cid)
        except WsTurnError as exc:
            if "update-holding" not in str(exc) or time.time() > end:
                raise
            refused.append(cid)
            time.sleep(0.5)


def test_play_continues_across_an_update(tmp_path):
    stub = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)  # ORW-1605: bind port 0, read the real port back
    stub_port = stub.server_address[1]
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    box = Box(tmp_path)
    stop = threading.Event()
    try:
        _wait("the engine", lambda: _get(box.ebase + "/health", 5)[0] == 200)
        _wait("the front end", lambda: _get(box.fbase + "/api/version", 5)[0] == 200)
        ep = _post_form(box.fbase, "/api/model-endpoints", {"name": "orw1475-stub", "base_url": f"http://127.0.0.1:{stub_port}/v1",
                                                             "api_key": "stub-key", "skip_probe": "true", "endpoint_kind": "openai"})
        sfile = os.path.join(box.fe_data, "settings.json")
        cur = json.load(open(sfile)) if os.path.exists(sfile) else {}
        cur.update({"default_model": "stub-narrator", "default_endpoint_id": ep["id"]})
        with open(sfile, "w") as fh:
            json.dump(cur, fh)
        _wait("the stub model", lambda: json.loads(_get(box.fbase + "/api/default-chat", 5)[1]).get("model") == "stub-narrator", 30)
        _engine(box.ebase, "createCharacter", {"playerName": "P", "seed": SEED})
        sid = _post_form(box.fbase, "/api/session", {"name": "orw1475", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": ep["id"]})["id"]
        sent, refused = [], []

        def turn(text, cid):
            out = _turn(box, sid, text, cid, refused)
            sent.append(text)
            assert out["done"] and len(out["saved"]) >= 1, out["body"][-1500:]
            return out

        turn("Hello house, first line.", "t-warm")

        # ── 1. a switch that fails AFTER the engine moved (the new front end never sees its promote flag) leaves the old pair serving ──
        before = box.units()
        other = os.path.join(str(tmp_path), "other-run")
        os.makedirs(other)
        failed = subprocess.run(box.drive("switch", "--takeover-timeout", "4", run_dir=other), capture_output=True, text=True, timeout=400)
        assert failed.returncode == 1 and "did not start its work in time" in failed.stdout, failed.stdout + failed.stderr + box.tail()
        after = box.units()
        assert (after["engine"]["active"]["pid"], after["frontend"]["active"]["pid"]) == (before["engine"]["active"]["pid"], before["frontend"]["active"]["pid"])
        turn("Still here after a failed update.", "t-after-failure")

        # ── 1b. a new build that answers its health routes but cannot play: the check by use catches it and hands back by itself ──
        with open(box.broken, "w"):
            pass
        t0 = time.monotonic()
        failed = subprocess.run(box.drive("switch"), capture_output=True, text=True, timeout=400)
        os.unlink(box.broken)
        assert failed.returncode == 1 and "failed its health turn" in failed.stdout and "this build cannot play a turn" in failed.stdout, failed.stdout + failed.stderr + box.tail()
        assert time.monotonic() - t0 < 90
        after = box.units()
        assert (after["engine"]["active"]["pid"], after["frontend"]["active"]["pid"]) == (before["engine"]["active"]["pid"], before["frontend"]["active"]["pid"])
        turn("Still here after a build that could not play.", "t-after-broken")

        # ── 2. the real thing, with everything going on ──
        failures, waits, writes = [], [], []

        def pages():
            while not stop.is_set():
                t0 = time.monotonic()
                try:
                    code, body = _get(box.fbase + "/api/orwell/state", 20)
                    if code != 200 or not json.loads(body).get("started"):
                        failures.append(("page", code, body[:200]))
                except Exception as exc:  # noqa: BLE001
                    failures.append(("page", repr(exc)))
                waits.append(time.monotonic() - t0)
                time.sleep(0.02)

        def engine_writes():
            i = 0
            while not stop.is_set():
                t0 = time.monotonic()
                try:
                    _engine(box.ebase, "noteMessage", {"messageId": f"orw1475-{i}"})
                    writes.append(i)
                except Exception as exc:  # noqa: BLE001
                    failures.append(("engine write", repr(exc)))
                waits.append(time.monotonic() - t0)
                i += 1
                time.sleep(0.3)

        marker = os.path.join(box.fe_data, "cast-activity")
        cast_until = [0.0]

        def cast():   # background cast work keeps its marker fresh while it runs
            while not stop.is_set() and time.time() < cast_until[0]:
                with open(marker, "a"):
                    os.utime(marker, None)
                time.sleep(0.2)

        threads = [threading.Thread(target=f, daemon=True) for f in (pages, engine_writes)]
        for t in threads:
            t.start()

        gate = threading.Event()
        STUB.script.append({"deltas": ["The long answer begins. "], "delay": 0, "gate": gate})
        flight = {}
        long_turn = threading.Thread(target=lambda: flight.update(out=turn("A turn that is in flight when the update starts.", "t-flight")), daemon=True)
        long_turn.start()
        _wait("the long turn to be streaming", lambda: json.loads(_get(f"{box.fbase}/api/admin/fe-state", 5)[1])["turnsInFlight"] > 0, 60)

        cast_until[0] = time.time() + 600
        caster = threading.Thread(target=cast, daemon=True)
        caster.start()
        before = box.units()
        sw = subprocess.Popen(box.drive("switch"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(8)
        assert sw.poll() is None, "the update did not wait for the turn in flight: " + sw.communicate()[0]
        gate.set()                      # the turn finishes
        long_turn.join(60)
        time.sleep(3)
        assert sw.poll() is None, "the update did not wait for the cast being written: " + sw.communicate()[0]
        cast_until[0] = 0.0             # the cast finishes

        # turns keep being sent right through the switch
        n = 0
        while sw.poll() is None or n < 2:
            turn(f"Line {n} sent while the update goes in.", f"t-during-{n}")
            n += 1
            time.sleep(0.2)
        out, err = sw.communicate(timeout=300)
        assert sw.returncode == 0, out + err + box.tail()
        report = json.loads(out)
        turn("And the first line on the new build.", "t-new")

        time.sleep(1.0)
        stop.set()
        for t in threads:
            t.join(30)
        assert flight.get("out") and "The long answer begins." in flight["out"]["text"], "the turn in flight was cut"
        assert not failures, failures[:5]
        assert len(writes) > 10 and len(waits) > 100
        after = box.units()
        for unit in ("engine", "frontend"):
            assert after[unit]["active"]["pid"] != before[unit]["active"]["pid"], f"the {unit} was not replaced"
            _wait(f"the old {unit} to exit", lambda u=unit: not _alive(before[u]["active"]["pid"]), 60)

        # every turn the player sent is in the history of the NEW front end exactly once, each with one reply (the health turns used their own, deleted, chat)
        history = json.loads(_get(f"{box.fbase}/api/history/{sid}", 30)[1])
        rows = history.get("history") or history.get("messages") or []
        said = [r["content"] for r in rows if r.get("role") == "user" and r.get("content") in sent]
        assert sorted(said) == sorted(sent), (len(said), len(sent), said)
        roles = [r.get("role") for r in rows if r.get("role") in ("user", "assistant")]
        assert not any(a == b == "assistant" for a, b in zip(roles, roles[1:])), f"a reply was given twice: {roles}"
        longest = max(waits)
        print(f"\nORW-1475 switch: {len(sent)} turns, {len(waits)} requests, {len(refused)} turn(s) held and re-sent, 0 failed, longest wait {longest * 1000:.0f} ms, "
              f"gap wait {report['gapWaitMs']} ms, health check {report['checkMs']} ms, freeze {report['freezeMs']} ms")
        assert longest < 10.0, longest      # a loaded CI box; the printed number is the measurement
        assert report["freezeMs"] < 15000, report

        # ── 3. and again: the pair that took over can be replaced the same way ──
        before = box.units()
        again = subprocess.run(box.drive("switch"), capture_output=True, text=True, timeout=400)
        assert again.returncode == 0, again.stdout + again.stderr + box.tail()
        turn("After the second update.", "t-second")
        assert box.units()["engine"]["active"]["pid"] != before["engine"]["active"]["pid"]
        assert box.close() == [0, 0], "a unit stop must end cleanly: " + box.tail()
    finally:
        stop.set()
        box.close()
        stub.shutdown()


def test_the_health_turn_plays_on_a_login_protected_front_end_without_a_model_call_and_leaves_nothing():
    """The check the update runs, against a front end with real accounts (as on a box): it plays, no model request is made, and its chat is gone afterwards."""
    stack = _boot_stack(auth_user="orw1475-admin")
    box = next(stack)
    try:
        seen = len(STUB.requests)

        def endpoints():
            with urllib.request.urlopen(urllib.request.Request(box["fe"] + "/api/model-endpoints", headers=box["auth"]), timeout=30) as r:
                return json.loads(r.read())
        before = endpoints()
        req = urllib.request.Request(box["fe"] + "/api/admin/update-health-turn", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            assert json.loads(r.read()) == {"ok": True}
        assert len(STUB.requests) == seen, "the health turn reached a model"
        assert endpoints() == before, "the health turn changed the model endpoints"
        log = open(box["fe_log"], errors="replace").read()
        assert "[health-turn] could not delete" not in log
        with urllib.request.urlopen(urllib.request.Request(box["fe"] + "/api/sessions", headers=box["auth"]), timeout=30) as r:
            assert "update health check" not in r.read().decode()
    finally:
        stack.close()
