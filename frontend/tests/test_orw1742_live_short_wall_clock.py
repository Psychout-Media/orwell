"""ORW-1742: the live short run has an OVERALL wall-clock limit. A real-narrator run whose season never started (house entry held,
the front end reading started=false, cast progress at 0) sat 28 minutes in the driver until something outside killed it, with no
report. Now the limit ends the run COULD-NOT-RUN and the report names the stuck state. Proven against local stubs that never start:
no narrator, no engine, no rig, no key. Roles only."""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
LIVE = ROOT / "scripts" / "live-run"
_spec = importlib.util.spec_from_file_location("live_short_1742", LIVE / "live_short.py")
ls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ls)

_PAGE = b"""<!doctype html><html><body><div id="chat-history"></div><textarea id="message"></textarea>
<button class="send-btn" data-mode="send" onclick="document.getElementById('message').value=''">Send</button></body></html>"""


class _Stub(BaseHTTPRequestHandler):
    """A front end and engine that never start the season: getGameState says setup / started=false, cast progress stays at 0."""

    def log_message(self, *a):
        pass

    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(body))); self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/orwell/state"):
            return self._json({"started": False, "phase": "castingHouse"})
        if self.path.startswith("/api/orwell/cast-progress"):
            return self._json({"profiles": {"done": 15, "total": 15}, "photos": {"done": 0, "total": 15}, "ready": False})
        self.send_response(200); self.send_header("content-type", "text/html"); self.send_header("content-length", str(len(_PAGE))); self.end_headers()
        self.wfile.write(_PAGE)

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        self.rfile.read(n)
        return self._json({"result": {"phase": "setup", "started": False, "clockLabel": None}})


@pytest.fixture
def stub():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown(); srv.server_close()


def test_the_limit_reads_the_flag_then_the_environment_then_forty_minutes():
    assert ls.wall_limit_mins(None, env={}) == 40.0
    assert ls.wall_limit_mins(None, env={"LIVE_SHORT_WALL_MINS": "25"}) == 25.0
    assert ls.wall_limit_mins("7.5", env={"LIVE_SHORT_WALL_MINS": "25"}) == 7.5
    for bad in ("0", "-3", "soon", ""):
        assert ls.wall_limit_mins(bad, env={}) == 40.0, bad


def test_the_stuck_state_names_started_and_cast_progress(stub):
    st = ls.stuck_state(ls.Engine(stub, "t"), stub)
    assert st["engine"] == {"phase": "setup", "started": False, "clock": None}
    assert st["fe"] == {"started": False, "phase": "castingHouse"}
    assert st["cast_progress"]["photos"] == {"done": 0, "total": 15}
    line = ls.stuck_line(st)
    assert '"started": false' in line and "cast_progress" in line


def test_the_stuck_state_of_a_dead_rig_still_reads():
    st = ls.stuck_state(ls.Engine("http://127.0.0.1:9", "t"), "http://127.0.0.1:9")
    assert "unreadable" in st["engine"] and "unreadable" in st["fe"] and "unreadable" in st["cast_progress"]


def test_the_alarm_interrupts_a_blocking_wait():
    t0 = time.time()
    with pytest.raises(ls.WallClockExceeded, match="wall-clock limit"):
        ls.arm_wall_clock(0.5 / 60)
        try:
            time.sleep(10)
        finally:
            ls.disarm_wall_clock()
    assert time.time() - t0 < 5


@pytest.mark.browser
def test_a_run_that_never_starts_ends_could_not_run_naming_the_stuck_state(stub, tmp_path):
    """The whole driver against the never-starting stub: a 6-second limit ends it COULD-NOT-RUN (exit 2) with report.json naming the
    stuck state, well before a single turn's own 240-second wait would have."""
    (tmp_path / "spend.json").write_text(json.dumps({"usd_estimate": 0}))
    env = {**os.environ, "LIVE_SHORT_WALL_MINS": "0.1"}
    t0 = time.time()
    r = subprocess.run([sys.executable, str(LIVE / "live_short.py"), "--run-dir", str(tmp_path), "--fe", stub, "--engine", stub, "--max-turns", "60"],
                       capture_output=True, text=True, timeout=180, env=env, cwd=str(LIVE))
    took = time.time() - t0
    assert r.returncode == 2, (r.returncode, r.stdout[-800:], r.stderr[-800:])
    rep = json.loads((tmp_path / "report.json").read_text())
    assert rep["verdict"] == "COULD NOT RUN"
    assert "wall-clock limit of 0.1 min reached" in rep["error"]
    assert '"started": false' in rep["error"] and "cast_progress" in rep["error"]
    assert took < 120, took
