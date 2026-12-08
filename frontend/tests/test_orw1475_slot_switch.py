"""ORW-1475: the update switch's refusals and fall-backs, and what install/update reconcile on a box. The running hand-over itself is test_orw1475_continuous_play.py.

  * the switch refuses BEFORE touching anything (not ready, changed settings, too little memory, a save format or destructive database change);
  * a failure at any step puts the old pair back; a failure after the new front end holds the public port finishes the switch instead;
  * the updater's gap fallback sees the per-instance turn counts a supervised front end writes;
  * the drop-ins are installed, left alone and taken out by one shared reconcile used by install and update; a foreign ExecStart override is never replaced;
  * a unit that does not come up under the slot process goes back to the plain unit.
Roles only."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "deploy"
LIB = DEPLOY / "orwell-inplace.sh"


@pytest.fixture()
def drv(monkeypatch):
    sys.path.insert(0, str(DEPLOY))
    spec = importlib.util.spec_from_file_location("orwell_switch_under_test", DEPLOY / "orwell_switch.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sys.path.remove(str(DEPLOY))


class Units:
    """Both control sockets and both front ends' state reports, faked."""

    def __init__(self, drv, monkeypatch, tmp_path, *, fail=None, took=False, new_state=None, status=None, free_kb=8_000_000):
        self.calls, self.fail, self.took, self.drv = [], fail, took, drv
        self.status = status or {}
        self.new_state = {"activated": True, "tookPublic": True} if new_state is None else new_state
        monkeypatch.setattr(drv, "ask", self.ask)
        monkeypatch.setattr(drv, "http_json", self.http)
        monkeypatch.setattr(drv, "mem_available_kb", lambda path="": free_kb)
        self.args = drv.parser().parse_args(["switch", "--engine-sock", "engine", "--fe-sock", "frontend", "--run-dir", str(tmp_path),
                                            "--takeover-timeout", "0.3", "--settle", "0", "--poll", "0.01", "--gap-timeout", "0.3"])
        self.run = tmp_path
        self.old_state = {"turnsInFlight": 0, "jobs": 0, "castActivityAgeS": None}

    def ask(self, sock, cmd, timeout=0):
        self.calls.append((sock, cmd))
        if cmd == "status":
            base = {"ok": True, "ready": True, "standby": None, "switched": False, "stale": False, "rssKb": 200_000, "active": {"port": 1}}
            if sock == "engine":
                base["switchable"] = True
            return {**base, **self.status.get(sock, {})}
        if self.fail == (sock, cmd):
            raise self.drv.SwitchError(f"{cmd} failed")
        if cmd == "abort":
            return {"ok": True, "committed": self.took and sock == "frontend"}
        return {"ok": True, "port": 2, "name": "green"}

    def http(self, method, url, **kw):
        return self.old_state if ":1/" in url else self.new_state

    def did(self, sock):
        return [c for s, c in self.calls if s == sock and c != "status"]


def test_a_clean_switch_runs_in_order_and_lifts_the_hold(drv, monkeypatch, tmp_path):
    u = Units(drv, monkeypatch, tmp_path)
    assert drv.perform_switch(u.args)["ok"]
    assert u.calls[2:] == [("engine", "standby"), ("frontend", "standby"), ("engine", "catchup"), ("engine", "switch"), ("engine", "health"), ("frontend", "health"),
                           ("frontend", "commit"), ("engine", "commit")]
    assert os.listdir(tmp_path) == [], "no hold and no promote flag is left behind"


def test_a_front_end_only_change_leaves_the_engine_alone(drv, monkeypatch, tmp_path):
    u = Units(drv, monkeypatch, tmp_path)
    u.args.scope = "frontend"
    assert drv.perform_switch(u.args)["ok"]
    assert u.did("engine") == []


@pytest.mark.parametrize("change, why", [
    ({"status": {"engine": {"ready": False}}}, "not ready"),
    ({"status": {"frontend": {"stale": True}}}, "changed since it started"),
    ({"status": {"engine": {"switchable": False}}}, "do not allow two engines"),
    ({"free_kb": 100_000}, "not enough free memory"),
])
def test_it_refuses_before_touching_anything(drv, monkeypatch, tmp_path, change, why):
    u = Units(drv, monkeypatch, tmp_path, **change)
    with pytest.raises(drv.SwitchError, match=why):
        drv.perform_switch(u.args)
    assert u.did("engine") == [] and u.did("frontend") == []


@pytest.mark.parametrize("fail", [("engine", "standby"), ("frontend", "standby"), ("engine", "catchup"), ("engine", "switch"), ("engine", "health"), ("frontend", "health"),
                                  ("frontend", "commit")])
def test_any_failure_puts_the_old_pair_back(drv, monkeypatch, tmp_path, fail):
    u = Units(drv, monkeypatch, tmp_path, fail=fail)
    with pytest.raises(drv.SwitchError):
        drv.perform_switch(u.args)
    assert u.did("engine")[-1] == "abort" and "commit" not in u.did("engine")
    assert os.listdir(tmp_path) == [], "players are not left held"


def test_a_new_front_end_that_never_takes_over_is_put_away(drv, monkeypatch, tmp_path):
    u = Units(drv, monkeypatch, tmp_path, new_state={"activated": True, "tookPublic": False})
    with pytest.raises(drv.SwitchError, match="did not take the public port"):
        drv.perform_switch(u.args)
    assert u.did("frontend")[-1] == "abort" and u.did("engine")[-1] == "abort"


def test_once_the_new_front_end_holds_the_port_the_switch_is_finished_not_undone(drv, monkeypatch, tmp_path):
    u = Units(drv, monkeypatch, tmp_path, fail=("frontend", "commit"), took=True)
    assert drv.perform_switch(u.args)["ok"]
    assert u.did("engine")[-1] == "commit" and "abort" not in u.did("engine")


@pytest.mark.parametrize("busy", [{"turnsInFlight": 1}, {"jobs": 1}, {"castActivityAgeS": 3.0}, {"turnsInFlight": None}])
def test_it_never_switches_over_a_turn_a_job_or_a_cast(drv, monkeypatch, tmp_path, busy):
    u = Units(drv, monkeypatch, tmp_path)
    u.old_state.update(busy)
    with pytest.raises(drv.SwitchError, match="no gap"):
        drv.perform_switch(u.args)
    assert "switch" not in u.did("engine") and "commit" not in u.did("frontend")


def _repo(tmp_path, version, database="x = 1\n"):
    app = tmp_path / "app"
    (app / "src" / "engine").mkdir(parents=True, exist_ok=True)
    (app / "frontend" / "core").mkdir(parents=True, exist_ok=True)
    (app / "src" / "engine" / "sessionSnapshot.ts").write_text(f"export const SNAPSHOT_VERSION = {version};\n")
    (app / "frontend" / "core" / "database.py").write_text(database)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    if not (app / ".git").exists():
        subprocess.run(["git", "init", "-q", str(app)], check=True, env=env)
    subprocess.run(["git", "-C", str(app), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(app), "commit", "-qm", "c", "--allow-empty"], check=True, env=env)
    return str(app), subprocess.run(["git", "-C", str(app), "rev-parse", "HEAD"], capture_output=True, text=True, env=env).stdout.strip()


def test_a_change_that_needs_a_stop_is_named_before_starting(drv, tmp_path):
    app, first = _repo(tmp_path, 3)
    assert drv.needs_stop(app, first) is None
    _repo(tmp_path, 3, "x = 1\nsql = 'ALTER TABLE t ADD COLUMN c'\n")
    assert drv.needs_stop(app, first) is None, "adding a column runs beside the old build"
    _repo(tmp_path, 3, "x = 1\nsql = 'ALTER TABLE t DROP COLUMN c'\n")
    assert "drops or renames" in drv.needs_stop(app, first)
    _repo(tmp_path, 4)
    assert "save format changes" in drv.needs_stop(app, first)
    assert drv.needs_stop(app, "") and drv.needs_stop(app, "0" * 40), "an unknown running commit is a reason too"


def test_the_gap_fallback_counts_a_supervised_front_ends_turns(tmp_path):
    def busy():
        return subprocess.run(["bash", "-c", f'. "{DEPLOY}/orwell-live-game.sh"; update_turn_in_flight "{tmp_path}/turns-in-flight"']).returncode == 0
    assert not busy()
    (tmp_path / "turns-in-flight.green").write_text("1")
    assert busy()
    (tmp_path / "turns-in-flight.green").write_text("0")
    assert not busy()


# ── install / update reconcile ─────────────────────────────────────────────────────────────────

def _box(tmp_path):
    app, systemd, bin_ = tmp_path / "app", tmp_path / "systemd", tmp_path / "bin"
    for rel in ("deploy/orwell_slot.py", "deploy/orwell_switch.py", "frontend/orwell_serve.py", "frontend/src/fe_serve.py"):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text("")
    for unit in ("orwell-engine", "orwell-frontend"):
        shutil.copytree(DEPLOY / "systemd" / f"{unit}.service.d", app / "deploy" / "systemd" / f"{unit}.service.d")
    (app / "data").mkdir()
    (app / "data" / ".env").write_text("ORWELL_UPDATE_INPLACE=1\n")
    systemd.mkdir()
    bin_.mkdir()
    (bin_ / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/systemctl.log"\n')
    (bin_ / "systemctl").chmod(0o755)

    # the machine's own name, faked: the default for an unset setting depends on it
    (bin_ / "uname").write_text(f'#!/bin/sh\ncat "{tmp_path}/hostname"\n')
    (bin_ / "uname").chmod(0o755)
    (tmp_path / "hostname").write_text("orwell\n")

    def sh(script, **extra):
        env = dict(os.environ, ORWELL_SYSTEMD_DIR=str(systemd), ORWELL_INPLACE_APP_DIR=str(app), PATH=f"{bin_}:{os.environ['PATH']}", **extra)
        env.pop("ORWELL_UPDATE_INPLACE", None) if "ORWELL_UPDATE_INPLACE" not in extra else None
        return subprocess.run(["bash", "-c", f'set -euo pipefail; . "{LIB}"; {script}'], env=env, capture_output=True, text=True, timeout=60)

    def dropins():
        return sorted(str(p.relative_to(systemd)) for p in systemd.rglob("20-inplace.conf"))

    return app, systemd, sh, dropins


BOTH = ["orwell-engine.service.d/20-inplace.conf", "orwell-frontend.service.d/20-inplace.conf"]


def test_reconcile_installs_keeps_and_takes_out_the_drop_ins(tmp_path):
    app, systemd, sh, dropins = _box(tmp_path)
    run = f'orwell_inplace_reconcile "{app}" "{app}/data/.env"'
    assert sh(run + " keep").returncode == 0 and dropins() == [], "--no-restart never adds them"
    assert sh(run).returncode == 0 and dropins() == BOTH
    assert sh(run).returncode == 0 and dropins() == BOTH
    (app / "data" / ".env").write_text("ORWELL_UPDATE_INPLACE=0\n")
    assert sh(run).returncode == 0 and dropins() == []
    (app / "data" / ".env").write_text("ORWELL_UPDATE_INPLACE=1\n")
    sh(run)
    (app / "deploy" / "orwell_slot.py").unlink()   # a rollback to a build from before this
    assert sh(run + " keep").returncode == 0 and dropins() == []


@pytest.mark.parametrize("host, setting, on", [
    ("orwell", "", False),                       # the installer's default name
    ("orwell", "ORWELL_UPDATE_INPLACE=\n", False),
    ("example-box.dev.invalid", "", False),      # only the SHORT name counts
    ("orwell-dev", "", True),
    ("DEVBOX.example.invalid", "", True),
    ("orwell-dev", "ORWELL_UPDATE_INPLACE=0\n", False),
    ("orwell", "ORWELL_UPDATE_INPLACE=1\n", True),
])
def test_unset_is_on_only_for_a_development_machine_and_the_setting_always_wins(tmp_path, host, setting, on):
    app, systemd, sh, dropins = _box(tmp_path)
    (tmp_path / "hostname").write_text(host + "\n")
    (app / "data" / ".env").write_text(setting)
    assert sh(f'orwell_inplace_reconcile "{app}" "{app}/data/.env"').returncode == 0
    assert dropins() == (BOTH if on else []) and (app / "data" / ".env").read_text() == setting
    assert sh(f'orwell_inplace_enabled "{app}/data/.env"', ORWELL_UPDATE_INPLACE="1").returncode == 0, "the environment wins too"
    assert sh(f'orwell_inplace_enabled "{app}/data/.env"', ORWELL_UPDATE_INPLACE="0").returncode == 1


def test_neither_install_nor_update_ever_writes_the_setting():
    for path in DEPLOY.rglob("*.sh"):
        for line in path.read_text().splitlines():
            code = line.split("#", 1)[0]
            assert not re.search(r"ORWELL_UPDATE_INPLACE=[\"']?(1|true|yes|on)\b", code), (path.name, line)


def test_an_operators_own_exec_start_is_never_replaced(tmp_path):
    app, systemd, sh, dropins = _box(tmp_path)
    own = systemd / "orwell-frontend.service.d" / "30-proxy.conf"
    own.parent.mkdir(parents=True)
    own.write_text("[Service]\nExecStart=\nExecStart=/usr/bin/true\n")
    assert sh(f'orwell_inplace_reconcile "{app}" "{app}/data/.env"').returncode == 0
    assert dropins() == [] and own.exists()


def test_units_that_do_not_come_up_go_back_to_the_plain_units(tmp_path):
    app, systemd, sh, dropins = _box(tmp_path)
    sh(f'orwell_inplace_reconcile "{app}" "{app}/data/.env"')
    (app / "deploy" / "orwell_switch.py").write_text("raise SystemExit(1)\n")
    r = sh(f'orwell_inplace_verify_or_remove "{app}"', ORWELL_INPLACE_VERIFY_SECONDS="0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert dropins() == []
    log = (tmp_path / "systemctl.log").read_text()
    assert "daemon-reload" in log and "restart orwell-engine orwell-frontend" in log


def test_the_drop_ins_run_the_base_units_programs_through_the_slot_process():
    for unit, kind in (("orwell-engine", "engine"), ("orwell-frontend", "frontend")):
        base = (DEPLOY / "systemd" / f"{unit}.service").read_text()
        drop = (DEPLOY / "systemd" / f"{unit}.service.d" / "20-inplace.conf").read_text()
        program = next(l for l in base.splitlines() if l.startswith("ExecStart=")).split("=", 1)[1].split()
        run = [l for l in drop.splitlines() if l.startswith("ExecStart=") and len(l) > len("ExecStart=")][0].split("=", 1)[1]
        # the front end is started by its launcher (the same uvicorn flags), which can hand the listening socket over
        start = "/usr/bin/node dist/main.js" if kind == "engine" else program[0].replace("/uvicorn", "/python") + " orwell_serve.py app:app "
        assert run.startswith(f"/usr/bin/python3 /opt/orwell/deploy/orwell_slot.py {kind} -- {start}"), run
        flags = [a for a in program[1:] if a.startswith("--") and a.split("=")[0] not in ("--host", "--port")]
        assert all(f in run for f in flags), (unit, flags)
        assert "--host" not in run and "--port" not in run, "the slot process picks them"


def test_install_and_update_share_the_one_reconcile():
    for name in ("orwell-install.sh", "orwell-update.sh"):
        text = (DEPLOY / name).read_text()
        assert "orwell_inplace_reconcile" in text and "orwell_inplace_verify_or_remove" in text, name
    update = (DEPLOY / "orwell-update.sh").read_text()
    assert "orwell_inplace_switch" in update and "--restart)" in update
