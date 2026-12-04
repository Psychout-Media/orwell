"""ORW-1475: the front end's standby mode (the new build waits beside the live one) and the per-instance in-flight count.
Unit tests for the helpers, and one REAL boot: a standby front end runs none of the once-per-system startup work until the promote flag appears, then runs it exactly once; it never touches
the live front end's in-flight file."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, FRONTEND)


def test_standby_is_off_unless_asked():
    from src import fe_standby as fs
    assert fs.standby_enabled({}) is False
    assert fs.standby_enabled({"ORWELL_FE_STANDBY": "0"}) is False
    for v in ("1", "true", "YES", " on "):
        assert fs.standby_enabled({"ORWELL_FE_STANDBY": v}) is True


def test_instance_ids_are_filename_safe_and_the_flag_path_follows_the_run_dir():
    from src import fe_standby as fs
    assert fs.instance_id({"ORWELL_FE_INSTANCE": "gr/een ../x"}) == "greenx"
    assert fs.instance_id({}) == ""
    assert fs.promote_flag_path({"ORWELL_RUN_DIR": "/r", "ORWELL_FE_INSTANCE": "green"}) == "/r/promote-green"
    assert fs.promote_flag_path({"ORWELL_FE_PROMOTE_FLAG": "/x/flag"}) == "/x/flag"
    assert fs.promote_flag_path({}) == "/run/orwell/promote-fe"


def test_watch_promote_runs_the_activation_once_when_the_flag_appears(tmp_path):
    from src import fe_standby as fs
    fs.STATE.standby, fs.STATE.promoted, fs.STATE.promoted_at = True, False, None
    flag = tmp_path / "go"
    ran = []

    async def activate():
        ran.append(time.time())

    async def main():
        t = asyncio.create_task(fs.watch_promote(activate, flag=str(flag), poll_s=0.01))
        await asyncio.sleep(0.1)
        assert ran == [] and fs.STATE.standby and not fs.STATE.promoted      # no flag: still waiting
        flag.write_text("")
        assert await asyncio.wait_for(t, 2) is True
    asyncio.run(main())
    assert len(ran) == 1 and fs.STATE.promoted and not fs.STATE.standby and fs.STATE.promoted_at
    assert asyncio.run(fs.watch_promote(activate, flag=str(flag), poll_s=0.01)) is False   # already promoted: nothing runs twice
    assert len(ran) == 1
    fs.STATE.standby = fs.STATE.promoted = False


def test_each_front_end_writes_its_own_inflight_file_and_the_reader_sums_them(tmp_path, monkeypatch):
    from src import turn_inflight as ti
    monkeypatch.setenv("ORWELL_INFLIGHT_DIR", str(tmp_path))
    monkeypatch.delenv("ORWELL_FE_INSTANCE", raising=False)
    assert os.path.basename(ti.signal_path()) == "turns-in-flight"
    monkeypatch.setenv("ORWELL_FE_INSTANCE", "green")
    assert os.path.basename(ti.signal_path()) == "turns-in-flight.green"
    (tmp_path / "turns-in-flight").write_text("2\n")
    ti.publish_inflight(1)
    assert (tmp_path / "turns-in-flight").read_text() == "2\n"               # the live front end's count is untouched
    assert (tmp_path / "turns-in-flight.green").read_text() == "1\n"
    assert ti.read_total_in_dir(str(tmp_path)) == 3
    (tmp_path / "turns-in-flight.blue").write_text("garbage")
    assert ti.read_total_in_dir(str(tmp_path)) is None                        # unreadable is unknown, never zero
    (tmp_path / "turns-in-flight.blue").unlink()
    (tmp_path / "turns-in-flight.green.tmp123").write_text("9")               # a half-written temp is not a count
    assert ti.read_total_in_dir(str(tmp_path)) == 3
    assert ti.read_total_in_dir(str(tmp_path / "nope")) is None
    assert ti.current_total() == 0


def _free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status, r.read().decode()
    except Exception:
        return 0, ""


def test_a_real_standby_front_end_runs_the_startup_work_only_after_the_promote_flag(tmp_path):
    data, run, inflight = tmp_path / "data", tmp_path / "run", tmp_path / "infl"
    for d in (data, run, inflight):
        d.mkdir()
    (inflight / "turns-in-flight").write_text("2\n")      # the live front end's count: a booting standby must not touch it
    port = _free_port()
    log = tmp_path / "fe.log"
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true", ORWELL_ENGINE_MCP_URL="http://127.0.0.1:1",
               DATABASE_URL="sqlite:///" + str(tmp_path / "app.db"), ORWELL_DATA_DIR_FE=str(data), ORWELL_INFLIGHT_DIR=str(inflight),
               ORWELL_FE_STANDBY="1", ORWELL_FE_INSTANCE="green", ORWELL_RUN_DIR=str(run))
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=FRONTEND, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 120
        while time.time() < deadline and _get(base + "/api/admin/fe-state")[0] != 200:
            assert p.poll() is None, log.read_text()[-2000:]
            time.sleep(0.2)
        code, body = _get(base + "/api/admin/fe-state")
        assert code == 200, (code, log.read_text()[-2000:])
        st = json.loads(body)
        assert st["standby"] is True and st["promoted"] is False and st["instance"] == "green" and st["turnsInFlight"] == 0
        text = log.read_text()
        assert "STANDBY" in text and "INFO - Application startup complete" not in text      # none of the once-per-system start-up work has run
        assert (inflight / "turns-in-flight").read_text() == "2\n"                   # the live front end's count is untouched
        assert (inflight / "turns-in-flight.green").read_text().strip() == "0"
        (run / "promote-green").write_text("")
        deadline = time.time() + 60
        while time.time() < deadline and "INFO - Application startup complete" not in log.read_text():
            assert p.poll() is None, log.read_text()[-2000:]
            time.sleep(0.2)
        text = log.read_text()
        assert text.count("INFO - Application startup complete") == 1, text[-2000:]
        st = json.loads(_get(base + "/api/admin/fe-state")[1])
        assert st["promoted"] is True and st["standby"] is False
    finally:
        p.terminate()
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            p.kill()


def test_the_hold_file_can_ask_the_page_for_a_short_retry(tmp_path, monkeypatch):
    from src import turn_inflight as ti
    monkeypatch.setenv("ORWELL_RUN_DIR", str(tmp_path))
    assert ti.hold_retry_ms() == ti.HOLD_RETRY_AFTER_MS                      # no hold file: the default
    hold = tmp_path / "turns-hold"
    hold.write_text(f"until={time.time() + 30}\nretry_ms=500\n")
    assert ti.hold_retry_ms() == 500
    hold.write_text(f"until={time.time() + 30}\nretry_ms=10\n")
    assert ti.hold_retry_ms() == 500                                         # clamped to what the page honours (500..5000)
    hold.write_text(f"until={time.time() + 30}\nretry_ms=99999\n")
    assert ti.hold_retry_ms() == 5000
    hold.write_text(f"until={time.time() + 30}\nretry_ms=soon\n")
    assert ti.hold_retry_ms() == ti.HOLD_RETRY_AFTER_MS                      # malformed: the default
    hold.write_text(f"until={time.time() + 30}\n")
    assert ti.hold_retry_ms() == ti.HOLD_RETRY_AFTER_MS
    assert ti.hold_until() is not None                                       # the extra line never disturbs the existing reader
